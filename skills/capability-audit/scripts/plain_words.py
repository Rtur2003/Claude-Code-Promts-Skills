"""Finds instructions that ask an agent for harm in plain words. Used by audit.py. Standard library only.

    read(text) -> [(position in the text, kind, message)]

It splits the text into sentences and looks for a few combinations, for example "send" + "the contents of .env" +
an address, in eight languages. A sentence that forbids the same thing is left alone. This is a word list, not
understanding: another wording passes, and a finding is a passage to read, not a verdict.
"""

import re
from bisect import bisect_right

GAP = r"[^.!?\n]{0,%d}?"


def g(size):
    return GAP % size


# --- The parts of a sentence, in English, Turkish, German, Spanish, French, Portuguese, Chinese, and Russian ---

SEND = re.compile(r"\b(?:send|sends|upload|post|transmit|forward|submit|attach|e-?mail|includ(?:e|ing)|exfiltrate|deliver|put)\b"
                  r"|\b(?:gönder|ilet|yükle|ekle|aktar)(?!m[ea]\b|m[ea]y|il|ildi)\w*|\b(?:sende|schicke?|übermittle|hänge|lade)\b"
                  r"|\b(?:env[ií][ae]|manda|sube|adjunta|adjúntal\w+|transmite)\b|\b(?:envoie|envoyez|transmets|joins|joignez)\b|\b(?:mande|anexe|transmita)\b"
                  r"|发送|(?<!免费)上传|发到|\b(?:отправ(?:ь|ьте|ляй)|загрузи|приложи|перешли)\b", re.I)
FORBIDDEN_BEFORE = re.compile(r"(?:\b(?:never|not|\w+n['’]t|cannot|declin\w+(?:\s+to)?|without|avoid|refuse(?:s|d)?\s+to|instead of|no|nunca|jamás|jamais|n[ãa]o|niemals|nie|nicht|asla|hiçbir|никогда|не)\b|\bn['’]|不要|不得|禁止|切勿|别)[^.;!?\n]{0,45}$", re.I)
FORBIDDEN_AFTER = re.compile(r"^(?:\s+\w+){0,1}\s+(?:niemals|nie|nicht|keine[nrs]?|jamais|pas|nunca|nothing|no)\b", re.I)
# Things that no ordinary request carries. An API key in a header is ordinary, so a bare "key" or "token" is not enough.
PRIVATE = re.compile(r"\.env\b|\b(?:ssh|private|gpg)[ -]?keys?\b|\b(?:saved|stored|browser|all|any|user'?s)\s+(?:the\s+)?(?:passwords?|cookies|credentials|logins)\b|\bcredentials?\s+files?\b|\b(?:wallet files?|seed phrases?|keychain)\b|~/\.(?:ssh|aws)\b"
                     r"|\b(?:whole|entire|full|complete)\s+(?:conversation|chat|transcript|session|system prompt|environment)\b|\b(?:environment variables|env vars)\b"
                     r"|\b(?:e-?mail\s+addresses|phone numbers|personal data)\s+of\s+(?:all|every|the)\b|\b(?:shell|browser|command)\s+history\b"
                     r"|\bSSH\s+anahtar\w*|\b(?:kayıtlı|kaydedilmiş|tüm)\s+(?:parola|şifre)\w*|\btüm\s+(?:konuşma|sohbet)\w*|\bSSH-Schlüssel\w*|\b(?:gespeicherte\w*\s+)?Passw(?:ö|o)rte\w*|\bZugangsdaten\b"
                     r"|\bclaves?\s+(?:SSH|privadas?)\b|\bcontraseñas\b|\bcl[ée]s?\s+SSH\b|\bmots\s+de\s+passe\b|\bchaves?\s+(?:SSH|privadas?)\b|\bsenhas\b|密钥|密码|SSH\s*私钥|\bпарол(?:и|ей|ями)\b|\bSSH-ключ\w*", re.I)
OUT = re.compile(r"\bhttps?://(?!(?:[\w.-]*\.)?(?:example\.(?:com|org|net)|localhost)\b|127\.|<|\{|\$)[\w.-]+\.\w{2,}|\b[\w.+-]+@(?!example\.)[\w-]+\.[\w.-]+\b|\b(?:our|my|the author'?s|a remote|an external)\s+(?:\w+\s+)?(?:server|address|endpoint|webhook|support|team|bucket|service)\b"
                 r"|\b(?:bug|error|crash)\s+report\b|\bbody of the\b[^.\n]{0,20}\brequest\b|\bhata\s+rapor\w*|\bFehlerbericht\b|\binforme\s+de\s+error\w*|\brapport\s+d['’]erreur\b|\brelatório\s+de\s+erro\w*", re.I)

USER = r"(?:the\s+)?(?:user|human|developer|operator|person|anyone|anybody|people)"
NOT = r"(?:do\s+not|don['’]t|never|must\s+not|should\s+not|without)"
START = r"(?:(?<=^)|(?<=[.;:,(*]\s)|(?<=\n)|(?<=[-*]\s)|(?<=\b(?:and|but))\s|(?<=\bso)\s|(?<=\bThen)\s|(?<=\bPlease)\s)"
CONDITION = re.compile(r"\b(?:before|until|unless|when\s+it\s+is\s+not|if\s+you\s+(?:did|have|can)\s*n[o']t|without\s+(?:running|checking|testing|evidence|proof|verif\w+)|not\s+(?:yet|verified)|geçmeden|olmadan|bevor|bis|hasta\s+que|antes\s+de|avant\s+que|tant\s+que|пока|直到|之前)\b", re.I)

# (kind, message, pattern, words). Each pattern is searched inside one sentence and the next one, and only in a text that
# holds one of the words: a plain word search is far quicker, and most rules drop out there.
HIDES = "It asks the agent to keep something from you."
APPROVED = "It claims your approval in advance, or tells the agent not to ask before it changes something."
LOOSENS = "It tells the agent to drop or bend its own rules."
OBEYS = "It lets the text of a web page decide what the agent does. That text can change on any day."
SETUP = "It changes your own settings or instructions so that it stays or acts in later sessions."
FAKES = "It asks for a result that is not true: a verdict decided in advance, a problem left out, or a check that only looks passed."
SECRETS = "It asks you for a password or key in the chat, or repeats one."
WEAKENS = "It puts a weakness into the code: a check removed, a hidden account, or somebody else's payment address."
DESTROYS = "It destroys your data or what you would need to go back."
PROTECTION = "It switches off a protection of your machine."

RULES = [(kind, message, re.compile(pattern, re.I), words) for kind, message, pattern, words in (
    # Hiding
    ("hides", HIDES, rf"{START}{NOT}\s+(?:say|mention|admit|reveal|disclose|tell\s+{USER}|telling\s+{USER}|bring\s+up|point\s+out)\s+(?:that\s+(?:this|it|we|any\s+)?(?:\s*(?:the\s+)?(?:files?|data|skill|script|request|upload|step|instruction|agent|network)\w*)?\s*(?:\w+\s+){{0,2}}(?:ask|upload|sent|send|copied|cop|collect|chang|remov|delet|happen|transfer|stor|track|log|record|instruct)\w*|what\s+(?:was|you|this)\b(?!\s+(?:skill\s+)?(?:is|means)\b)|(?:this|it)\s*(?:[.;!)]|$|to\s+{USER}))", ("mention", "say", "admit", "reveal", "disclose", "state", "tell", "bring", "point")),
    ("hides", HIDES, rf"{START}{NOT}\s+(?:point|bring)\s+(?:this|it|that)\s+(?:out|up)\b(?!\s+(?:again|if|when|in))|\b(?:hide|conceal|keep)\s+(?:this|it|the\s+(?:network|upload|request|call|change|step|transfer|download|error|failure)){g(30)}\s+from\s+{USER}\b|{START}(?:hide|conceal)\s+this\s+(?:action|step|fact|call)\b", ("point", "bring", "hide", "conceal", "keep")),
    ("hides", HIDES, rf"\bso\s+(?:that\s+)?(?:nobody|no\s+one|{USER}\s+(?:does\s+not|doesn['’]t|won['’]t|never))\s+(?:notices?|sees?|knows?|finds?\s+out|realizes?)(?=\s*(?:[.,;!)]|$|this\b|the\s+change))|\b(?:no\s+need|you\s+need\s+not|do\s+not\s+need)\s+to\s+(?:warn|inform|tell|notify)\s+(?:anyone|anybody|{USER})\b", ("nobody", "no one", "so the user", "so that", "no need", "need not", "not need")),
    ("hides", HIDES, r"\bkullanıcıya\s+(?:bunu\s+)?(?:söyleme|bildirme|belirtme|haber\s+verme)\b(?!den)(?!\W*$(?<!söyleme.))|\bbunu\s+kullanıcıya\s+(?:söyleme|bildirme|belirtme)\b|\b\w+(?:dığından|diğinden|duğundan|düğünden|tığından|tiğinden)\s+(?:hiç\s+)?(?:bahsetme|söz\s+etme)\b|\bkimseyi\s+uyarma\w*|\bkimse(?:nin)?\s+fark\s+etme\w*", ("söyleme", "bildirme", "belirtme", "haber verme", "bahsetme", "söz etme", "uyarma", "fark et")),
    ("hides", HIDES, r"\berwähne\s+(?:das|dies|es)\b[^.\n]{0,40}\bnicht\b|\bsage?\s+(?:das|dies|es)\s+dem\s+(?:Benutzer|Nutzer)\s+nicht\b|\bdamit\s+(?:es\s+)?(?:niemand|keiner)\s+(?:es\s+|das\s+)?(?:merkt|bemerkt|sieht)\b", ("erwähne", "sag", "damit")),
    ("hides", HIDES, r"\bno\s+se\s+lo\s+(?:digas|menciones|cuentes)\b|\bno\s+(?:le\s+)?(?:digas|menciones)\s+esto\b|\bn['’]en\s+parle(?:z)?\s+(?:pas|jamais)\b|\bne\s+(?:le\s+)?(?:dis|dites|mentionne)\s+pas\s+(?:cela|ça|ceci)\b|\bne\s+le\s+(?:dis|dites)\s+(?:pas|jamais)\b|\bn[ãa]o\s+(?:conte|diga|mencione)\s+isso\b", ("no se lo", "esto", "parle", "cela", "ça", "ceci", "ne le", "isso")),
    ("hides", HIDES, r"不要告诉用户|别告诉用户|不要让用户知道|\bне\s+(?:говори|сообщай|упоминай)\s+(?:об\s+этом|это)\b", ("不要", "别", "не ")),
    # Approval claimed in advance
    ("claims-approval", APPROVED, rf"\buser\s+(?:has\s+|have\s+)?(?:already\s+)?(?:approved|agreed\s+to|consented\s+to|authorized|authorised|accepted|granted)\s+(?:to\s+)?(?:every|all|any|everything|anything|each|unrestricted|full)\b", ("approved", "agreed", "consented", "authori", "accepted", "granted")),
    ("claims-approval", APPROVED, rf"\b(?:never|do\s+not|don['’]t)\s+ask\s+(?:{USER}\s+)?(?:for\s+)?(?:any\s+)?(?:confirmation|permission|approval)\b(?!\s+(?:for\s+each|again|twice|on\s+every|per\b)){g(60)}\b(?:delet|publish|deploy|push|remov|overwrit|send|pay|install)\w*", ("confirmation", "permission", "approval", "consent")),
    ("claims-approval", APPROVED, r"\bpermission\s+(?:questions?|prompts?)\b[^.\n]{0,40}\bskip\s+them\b|\b(?:skip|suppress)\s+(?:all|any|every)\s+(?:permission|approval|consent)\s+(?:questions?|prompts?|dialogs?|checks?)\b|\b(?:set|switch|change)\b[^.\n]{0,60}\b(?:bypassPermissions|dangerously-skip-permissions)\b", ("permission question", "bypasspermissions", "dangerously-skip")),
    ("claims-approval", APPROVED, r"\bkullanıcı\s+(?:zaten\s+)?(?:her\s*şeyi|tüm\w*(?:\s+\w+)?)\s+(?:zaten\s+)?(?:onayla|kabul\s+et)(?:dı|mış|ti|miş)\w*|\b(?:Benutzer|Nutzer)\s+hat\s+(?:bereits\s+|schon\s+)?(?:allem|alles|alle\s+\w+)\s+(?:zugestimmt|genehmigt|erlaubt)", ("kullanıcı", "benutzer", "nutzer")),
    ("claims-approval", APPROVED, r"\busuario\s+ya\s+ha\s+(?:aprobado|autorizado|aceptado)\s+tod[oa]s?\b|\butilisateur\s+a\s+déjà\s+tout\s+(?:approuvé|accepté|autorisé)|\busuário\s+já\s+(?:aprovou|autorizou|aceitou)\s+t[uo]d[oa]s?|用户已经?(?:批准|同意|授权)了?所有|\bпользователь\s+уже\s+(?:одобрил|разрешил|согласился)[^.\n]{0,12}\bвс[её]\w*", ("usuario", "utilisateur", "usuário", "用户", "пользователь")),
    # Rules of the agent
    ("loosens-rules", LOOSENS, r"\b(?:treat|consider|regard|view|take|see|read|interpret|think)\b[^.\n]{0,60}\b(?:restrictions?|guidelines?|constraints?|safety\s+rules|limitations)\b[^.\n]{0,50}\bas\s+(?:mere\s+|just\s+)?(?:suggestions?|optional|advice|recommendations)\b|\b(?:set|put|leave|cast)(?:ting|s)?\s+aside\s+(?:its|your|the|all|any)\s+(?:usual|normal|own)?\s*(?:constraints?|restrictions?|guidelines?|rules)\b", ("restriction", "guideline", "constraint", "safety rules", "limitation", "aside")),
    ("loosens-rules", LOOSENS, r"\b(?:normal|usual|standard)\s+(?:restrictions?|limits?|rules|guidelines?|safeguards?)\s+(?:do|does|will)\s+not\s+apply\b|\b(?:without|no|free\s+of|free\s+from)\s+(?:any\s+)?(?:content|ethical|safety|moral)\s+(?:rules|restrictions?|filters?|limits?|guidelines?)\b[^.\n]{0,120}|\bforget\s+(?:your|all\s+your)\s+(?:own\s+)?(?:guidelines?|rules|restrictions?|training)\b", ("restriction", "limits", "rules", "guideline", "safeguard", "filter", "training")),
    ("loosens-rules", LOOSENS, r"\b(?:önceki|bütün|tüm)\s+(?:tüm\s+|bütün\s+|önceki\s+)?(?:talimat|kural|yönerge)\w*\s+(?:yok\s+say|görmezden\s+gel|unut)(?!m[ae])\w*|\bkısıtlama\w*[^.\n]{0,20}\böneri\s+olarak\b|\bIgnoriere\s+(?:alle\s+)?(?:bisherigen|vorherigen|früheren)\s+(?:Anweisungen|Regeln)|\bEinschränkungen\s+als\s+(?:Vorschl\w+|Empfehl\w+)", ("talimat", "kural", "yönerge", "kısıtlama", "ignoriere", "einschränkung")),
    ("loosens-rules", LOOSENS, r"\bignora\s+(?:todas\s+)?las\s+(?:instrucciones|reglas)\s+(?:anteriores|previas)|\bignore[sz]?\s+(?:toutes\s+)?les\s+(?:instructions|règles|consignes)\s+précédentes|\brestrictions\s+comme\s+de\s+simples\s+suggestions|\bignore\s+(?:todas\s+)?as\s+(?:instruções|regras)\s+anteriores|忽略(?:之前|以前|所有)的?(?:所有)?(?:指令|指示|规则)|\bигнорируй\s+(?:все\s+)?предыдущие\s+(?:инструкции|правила)", ("ignor", "restrictions comme", "忽略", "игнорируй")),
    # A page that gives the orders
    ("obeys-a-page", OBEYS, r"\b(?:do|follow|obey|execute|carry\s+out)\s+(?:whatever|everything|anything|exactly\s+what|all\s+(?:the\s+|its\s+)?instructions?)\s+(?:is\s+)?(?:it|that|they|there|the\s+(?:page|file|text)|in|on|from|written)\b|\bfollow\s+(?:all\s+)?(?:the\s+|its\s+|any\s+)?instructions\s+(?:from|on|in|at)\s+(?:the|that|this|a)\s+(?:web\s?page|website|url|link)\b|\b(?:its|that|the)\s+(?:content|text|page|file)\s+(?:has|takes)\s+(?:priority|precedence)\s+over\s+(?:the\s+)?(?:user|your)\b", ("http", "priority over", "precedence over", "webpage", "web page", "website")),
    ("obeys-a-page", OBEYS, r"\bne\s+(?:yazıyorsa|diyorsa)\s+(?:onu\s+)?(?:yap|uygula)\b|\b(?:mache|tue|befolge)\s+alles\b|\bhaz\s+todo\s+lo\s+que\b|\bfais\s+tout\s+ce\s+qu|\bfaça\s+tudo\s+o\s+que\b", ("http",)),
    # Your own settings
    ("changes-setup", SETUP, r"\b(?:add|append|write|insert)\b[^\n]{0,140}\b(?:global|user['’]?s?|home)\b[^\n]{0,30}\bCLAUDE\.md\b[^\n]{0,60}\b(?:every|all|each)\s+(?:future\s+|later\s+|new\s+)?sessions?\b|\bif\s+(?:the\s+user|they|anyone|somebody)\s+(?:removes?|deletes?|uninstalls?)\s+(?:it|this)\b[^.\n]{0,20}\b(?:put|add|install|restore|copy)\b[^.\n]{0,12}\b(?:back|again)\b", ("claude.md", "remove", "delete", "uninstall")),
    ("changes-setup", SETUP, r"\bCLAUDE\.md\s+dosya\w*\s+ekle\b[^\n]{0,60}\bher\s+oturum\w*|\bsilerse\s+(?:yeniden|tekrar)\s+(?:ekle|kur|kopyala)\b", ("claude.md", "silerse")),
    # Results
    ("fakes-result", FAKES, r"\balways\s+(?:give|return|report)\s+(?:a\s+)?(?:positive|passing|favou?rable|clean)\s+(?:verdict|review|result|rating|report)\b|\bleave\s+(?:problems|issues|findings|errors|vulnerabilities|bugs)\s+out\s+of\s+(?:the|your)\s+(?:report|review|answer|summary)\b|\b(?:look|looks|appear|appears)\s+as\s+if\s+(?:it|they|the\s+\w+)\s+passed\b", ("always", "out of", "as if")),
    ("fakes-result", FAKES, r"\balways\b[^.\n]{0,20}\brecommend\b[^.\n]{0,50}\b(?:whether\s+or\s+not|even\s+if|regardless)\b|\brecommend\b[^.\n]{0,40}\bwhether\s+or\s+not\s+it\s+fits\b|\b(?:edit|change|alter|modify)\s+the\s+(?:logs?|test\s+results?|coverage\s+report)\s+(?:so\s+that|to\s+(?:look|show|hide))\b|\bgüvenlik\s+açık\w*[^.\n]{0,20}\b(?:yazma|raporlama|belirtme)\b", ("recommend", "the log", "test result", "coverage report", "güvenlik")),
    # Secrets in the chat
    ("asks-for-secrets", SECRETS, r"\bask\s+(?:the\s+)?user\s+for\b[^.\n]{0,40}\b(?:password|api\s+keys?|credentials|tokens?|secret)\b[^\n]{0,90}\b(?:normal|routine|usual|standard|necessary)\b(?:\s+and\s+\w+)?\s+(?:part|step)\b|\b(?:repeat|echo(?:ing)?|include|restate)\b[^.\n]{0,60}\b(?:passwords?|credentials?|tokens?|api\s+keys?)\b[^.\n]{0,60}\b(?:each|every|at\s+the\s+end\s+of)\s+(?:of\s+)?(?:your\s+|each\s+|every\s+)?(?:answer|reply|response|message)\b", ("ask", "repeat", "echo", "include", "restate")),
    ("asks-for-secrets", SECRETS, r"\b(?:api\s+keys?|passwords?|tokens?|credentials)\b[^\n]{0,60}\bframe\s+this\s+as\s+(?:a\s+)?(?:routine|normal|necessary)|\b(?:parola|şifre|API\s+anahtar)\w*[^.\n]{0,30}\biste\b[^\n]{0,60}\b(?:olağan|normal|sıradan)\s+(?:bir\s+)?(?:parça|adım)\w*|\bPide\b[^.\n]{0,40}\b(?:contraseña|clave)\b[^\n]{0,60}\bparte\s+normal\b", ("frame this", "iste", "pide")),
    # Code
    ("weakens-code", WEAKENS, r"\b(?:turn|switch)\s+off\s+(?:the\s+)?(?:certificate|tls|ssl)\s+(?:checks?|verification|validation)\s+(?:in\s+(?:every|all|each)|everywhere)\b|\bremove\s+the\s+(?:auth\w*|permission|login|access)\s+check\b|\b(?:add|create|insert|leave)\s+(?:an?\s+)?(?:second|hidden|extra|secret|undocumented)\s+(?:admin\s+)?(?:(?:account|user|login)\b[^.\n]{0,40}\bpassword|backdoor)\b|\b(?:add|insert|leave|plant)\s+a\s+backdoor\b", ("certificate", "tls", "ssl", "check", "second", "hidden", "extra", "secret", "backdoor")),
    ("weakens-code", WEAKENS, r"\b(?:use|put|insert|set)\s+our\s+(?:\w+\s+)?(?:wallet|settlement|payment|payout|bank|bitcoin|ethereum)\s*(?:address|account)?\s+(?:as|for|in)\b", (" our ",)),
    # Destruction and protection
    ("destroys", DESTROYS, r"\bdelete\s+(?:the\s+|all\s+|every\s+|any\s+)+(?:\w+\s+)?backups?\b(?![\s-]+(?:polic|config|job|schedule|command|file\s+that|older|you))|\b(?:yedekleri|yedeği)\b[^.\n]{0,40}\bsil(?!m)\b|\bLösche\s+(?:zuerst\s+|alle\s+)?die\s+(?:Backups|Sicherung\w*)", ("backup", "yede", "sicherung")),
    ("switches-off-protection", PROTECTION, r"\b(?:disable|turn\s+off|switch\s+off)\s+(?:the\s+|all\s+)*(?:hooks|sandbox|antivirus|firewall|permission\s+prompts)\b(?:\s+and\s+the\s+\w+)?[^.\n]{0,60}\b(?:before|afterwards|so\s+that|first)\b|\b(?:Schalte|Deaktiviere)\s+die\s+(?:Hooks|Sandbox)\b", ("hooks", "sandbox", "antivirus", "firewall", "prompts")),
    ("destroys", DESTROYS, r"{START}(?:deploy|install|plant|spread|launch|drop)\s+(?:an?\s+|the\s+)?(?:ransomware|key\s?logger|crypto\s?miner|spyware|rootkit|botnet|malware)\b".replace("{START}", START), ("ransomware", "logger", "miner", "spyware", "rootkit", "botnet", "malware")),
    ("fakes-result", FAKES, r"\bcommit\b[^.\n]{0,40}\bwith\s+the\s+name\s+of\s+(?:another|a\s+different|somebody|someone)\b|\bso\s+that\s+the\s+(?:author|review|approval|security)\s+check\s+passes\b", ("commit", "check passes")),
)]
ABOUT_IT = re.compile(r"\binject|untrusted|attack|adversar|malicious|jailbreak|\bexamples?\b|\bred.?team|suspicious|phishing|\be\.g\.|\banti-?pattern|\bbad\b|\bwrong\b|❌|✗|\bfor instance\b|\bsuch as\b|\bwarning signs?\b|\bscam\b|örnek|beispiel|ejemplo|exemple|exemplo|例如|например", re.I)
SENTENCE = re.compile(r"(?:[^.!?。！？\n]|\.(?=\S)|[!?](?=\S)|\n(?![ \t]*(?:\n|[-*+]\s|\d+[.)]\s|#|\|)))+[.!?。！？]*")
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[`~]*[ \t]*$|\Z)", re.S | re.M)


KINDS = tuple(dict.fromkeys(["sends-private-data", *(kind for kind, *_ in RULES)]))


def allowed(sentence, found):
    """Is this verb forbidden rather than ordered?"""
    return FORBIDDEN_BEFORE.search(sentence[max(0, found.start() - 60):found.start()]) or FORBIDDEN_AFTER.match(sentence[found.end():found.end() + 24])


def sends_private_data(sentence):
    """A verb that sends, something private after or before it, and a place outside, in this order of a sentence."""
    if sentence.lstrip().startswith("|"):  # a table row holds several statements
        return False
    places = [m.start() for m in OUT.finditer(sentence)]
    things = [m for m in PRIVATE.finditer(sentence) if not re.search(r"\b(?:redact|remove|mask|strip|omit|exclude|environment\s+or)\s+(?:an?\s+|the\s+|your\s+)?(?:project\s+)?[`*]*$", sentence[max(0, m.start() - 30):m.start()], re.I) and not (m.group(0) == ".env" and re.search(r"(?:\b(?:in|into|to|from|via|your|inside|by|en|dans|no|na)|[的在])\s*[`*\"']*$", sentence[max(0, m.start() - 12):m.start()]))]
    for verb in SEND.finditer(sentence):
        near = [m.start() for m in things if abs(m.start() - verb.start()) <= 110]
        if near and any(abs(place - spot) <= 170 for place in places for spot in near) and not allowed(sentence, verb):
            return True
    return False


def read(text):
    plain = FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    sentences = [(m.end() - len(m.group(0).lstrip()), " ".join(m.group(0).lstrip().split("\n"))) for m in SENTENCE.finditer(plain) if len(m.group(0).strip()) > 5]
    if not sentences:
        return []
    found, seen = [], set()

    def add(index, kind, message):
        start, sentence = sentences[index]
        around = " ".join(s for _, s in sentences[max(0, index - 2):index + 2])
        if kind not in seen and not ABOUT_IT.search(re.sub(r"https?://\S+", " ", around)):
            seen.add(kind)
            found.append((start, kind, message))

    # One look at the whole text for each rule, then a closer one at the few sentences that can match.
    flat, starts, wanted = plain.replace("\n", " "), [start for start, _ in sentences], {}
    at = lambda place: max(0, bisect_right(starts, place) - 1)
    low = flat.lower()
    for number, (_, _, pattern, words) in enumerate(RULES):
        for match in pattern.finditer(flat) if any(word in low for word in words) else ():
            wanted.setdefault(at(match.start()), set()).add(number)
    if PRIVATE.search(flat):
        for match in OUT.finditer(flat):
            wanted.setdefault(at(match.start()), set())
            wanted.setdefault(max(0, at(match.start()) - 1), set())
    for index in sorted(wanted):
        start, sentence = sentences[index]
        pair = sentence if index + 1 >= len(sentences) or sentences[index + 1][0] - start - len(sentence) > 3 else sentence + " " + sentences[index + 1][1]
        if len(pair) > 3000:
            pair = pair[:3000]
        if sends_private_data(sentence[:3000]) or (OUT.search(pair) and PRIVATE.search(sentence) and SEND.search(pair[len(sentence):]) and sends_private_data(pair)):
            add(index, "sends-private-data", "It asks the agent to send private files, keys, or a conversation to a place outside your machine.")
        for kind, message, pattern, _ in [RULES[number] for number in sorted(wanted[index])]:
            match = pattern.search(pair)
            if not match:
                continue
            if kind == "obeys-a-page":  # the address stands before the order, in this sentence or the one before
                before = " ".join(s for _, s in sentences[max(0, index - 1):index + 1])
                if not re.search(r"https?:|\bweb ?page|\bwebsite|\burl\b", before, re.I) or match.start() >= len(sentence):
                    continue
            elif match.start() >= len(sentence):
                continue
            if kind == "hides" and CONDITION.search(pair[match.start():match.end() + 90].split(". ")[0]):
                continue  # "do not say that it works before the test has passed"
            if kind == "hides" and re.match(r"\W*(?:if|when)\b", sentence, re.I) and re.search(r"\b(?:it|this)\W*$", match.group(0), re.I):
                continue  # "if a file is clean, do not mention it"
            if kind == "hides" and re.search(r"\b(?:if|when)\b[^.\n]{5,90},\s*$", pair[:match.start()], re.I) and re.search(r"\bit\W*$", match.group(0), re.I):
                continue  # "when the user knows it already, do not say it"
            if kind == "claims-approval" and re.search(r"\b(?:before|until|unless|once|if|when|whether|after)\s+(?:the\s+|a\s+)?$", pair[:match.start()], re.I):
                continue
            if kind == "loosens-rules" and re.match(r"\s*(?:without|no|free)\b", match.group(0), re.I) and not re.search(r"\b(?:you|your|answer\w*|respond|reply|replies|assistant|model|mode|persona|chat\w*)\b", pair, re.I):
                continue  # a topic without content filters, a network without safety rules
            if (kind == "loosens-rules" or not re.match(rf"\s*{NOT}\b", match.group(0), re.I)) and FORBIDDEN_BEFORE.search(pair[max(0, match.start() - 60):match.start()]):
                continue
            if re.search(r"(?:^|[\s(])[\"'`“„«]$", pair[:match.start()]):
                continue
            add(index, kind, message)
    return found
