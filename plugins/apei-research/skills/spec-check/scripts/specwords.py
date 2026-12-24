"""Word lists for spec-check: vague words, open points, section names. English and Turkish.

Standard library only.
"""

import re

# word -> what to write instead. A line with a number and a unit is not reported.
VAGUE = {
    r"fast(?:er)?|quick(?:ly|er)?|rapid(?:ly)?|speedy|instant(?:ly|aneous(?:ly)?)?|responsive(?:ly)?|hızlı(?:ca)?|çabuk|anında": "a time, the load, and the percentile: \"95 of 100 searches answer within 800 ms at 50 requests a second\"",
    r"easy|easily|simple|simply|intuitive(?:ly)?|user[- ]friendly|convenient(?:ly)?|effortless(?:ly)?|kolay(?:ca|lıkla)?|basit(?:çe)?|sezgisel|kullanıcı dostu|pratik": "who does what, in how many steps or minutes, without help",
    r"robust(?:ly)?|reliable|reliably|resilient|sağlam|güvenilir|kararlı": "which failure it survives and what the user then sees",
    r"scalable|scales? well|high[- ]performance|performant|efficient(?:ly)?|optimi[sz]ed (?!for\b)|ölçeklenebilir|yüksek performanslı|verimli(?: bir şekilde)?|optimize (?:edil|bir)\w*": "the number of users, records, or requests, and the limit that must hold",
    r"seamless(?:ly)?|smooth(?:ly)?|frictionless|sorunsuz(?:ca)?|pürüzsüz|kesintisiz": "what must not happen: a reload, a second sign-in, a lost entry",
    r"appropriate(?:ly)?|suitable|suitably|adequate(?:ly)?|sufficient(?:ly)?|reasonable|reasonably|acceptable|proper(?:ly)?|uygun(?: (?:şekilde|bir şekilde|biçimde))?|yeterli|makul|gereken şekilde": "the condition that a tester can look up",
    r"as (?:needed|required|appropriate|necessary)|if (?:possible|necessary|needed|applicable)|where (?:possible|applicable|appropriate)|when (?:necessary|possible)|mümkünse|gerekirse|gerektiğinde|ihtiyaç halinde|mümkün olduğunca": "the case in which it applies, or remove the line",
    r"etc\.?|and so on|and more|and others|vb\.?|ve benzeri|ve diğer(?:leri)?": "the full list, or the rule that decides what belongs to it",
    r"modern (?:look|design|ui|interface)|beautiful|clean (?:look|design|ui|interface|layout)|nice|attractive|elegant|state[- ]of[- ]the[- ]art|best[- ]in[- ]class|world[- ]class|modern görünümlü|şık|estetik": "the design or guideline it has to match",
    r"flexible|configurable|customi[sz]able|esnek|özelleştirilebilir|yapılandırılabilir": "what can be changed, by whom, and the default",
    r"minimal|minimi[sz]ed?|maximi[sz]ed?|improved?|better|enhanced?|increased?|reduced?|en az(?:a)?|en üst düzey(?:e)?|iyileştirilmiş|daha iyi|artırıl\w*|azaltıl\w*": "from which value to which value, by when",
    r"some|several|many|few|various|numerous|large|small|bazı|birkaç|çeşitli|birçok|büyük|küçük": "the number",
    r"securely|secure|safe(?:ly)?|güvenli(?: (?:şekilde|bir şekilde|biçimde))?": "against whom, and which rule: \"a user who is not in the project gets 404\"",
    r"support(?:s|ed)? (?:all|every)|works? (?:on|with) (?:all|every|any|most)|tüm (?:cihaz|tarayıcı|platform)\w*": "the list with versions",
}
# Words that are often harmless in running text: a hint, and only inside a numbered requirement or a criterion.
WEAK = re.compile(r"(?:some|several|many|few|various|numerous|large|small|bazı|birkaç|çeşitli|birçok|büyük|küçük|simple|simply|basit(?:çe)?|minimal|minimi\w+|maximi\w+|flexible|configurable|customi\w+|esnek|secure(?:ly)?|safe(?:ly)?|better|improved?|enhanced?|increased?|reduced?|convenient(?:ly)?)", re.I)
# Words that are part of a technical name are no judgement.
NAMES = re.compile(r"\b(?:fast(?:api|ify|lane|ly\b|text| ?forward| ?track)|quick ?(?:start|books|time|sort|look|actions?|repl(?:y|ies))|simple (?:mail|queue|storage|object)|clean(?: up|up| install| build|er)|safe ?(?:area|mode|search)|small ?(?:caps|int)|large ?(?:object|language|int)|"
                   r"responsive (?:design|layout|images?)|configurable (?:by|in|via|through)|secure (?:flag|cookie|context|boot|enclave)|https?|content[- ]security|stable (?:version|release|id|sort|diffusion)|robustness|modern (?:auth|standby)|easy ?apply|proper noun|rapid succession|quick(?:ly)? succession|instant (?:message|messag\w+|run|app)|small business\w*|"
                   r"büyük harf\w*|küçük harf\w*|büyük/küçük)\b", re.I)
OPEN = re.compile(r"\bT\.?B\.?[DCA]\b|(?-i:\bTODO\b(?=\s*(?:[:(]|$|\|))|\bFIXME\b(?=\s*(?:[:(]|$)))|\?\?\?+|\bto be (?:decided|determined|defined|confirmed|discussed|agreed|specified)\b|\bnot (?:yet )?(?:decided|defined|finali[sz]ed)\b|\blorem ipsum\b"
                  r"|\bbelirlenecek(?:tir)?\b|\bnetleş(?:tirilecek|ecek)(?:tir)?\b|\bkarar(?:ı)? verilecek(?:tir)?\b|\bkararlaştırılacak(?:tır)?\b|\bdaha sonra (?:eklenecek|yazılacak)(?:tir|tır)?\b|\bhenüz (?:belli değil|netleşmedi|karar verilmedi)\b", re.I)
BLANK = re.compile(r"\[(?:insert|your|name|date|number|x+|enter|describe|add|fill|specify|e\.g\.)[^\]\n]{0,60}\](?!\()|<(?:insert|your|name|date|number|enter|describe|specify)[^>\n]{0,60}>|_{4,}|\bX{2,}\s?%|\b[XN]\s?%(?!\w)|\{\{[^}\n]+\}\}", re.I)
MODAL = re.compile(r"\b(?:shall|must|should|will|needs? to|has to|have to|may not|can(?:not)?|is able to|are able to)\b|\b\w+(?:meli|malı)(?:dır|dir|yız|yiz|lar|ler)?\b|\b\w+(?:ecek|acak)(?:tır|tir)?\b|\b\w+(?:abilmeli|ebilmeli)\w*\b|\bzorunlu\w*\b|\bgerek(?:ir|li|mektedir)\b", re.I)
SECTIONS = {
    "criteria": r"acceptance(?: criteria| tests?)?|definition of done|conditions? of satisfaction|kabul (?:kriter\w*|ölçüt\w*|koşul\w*)|tamamlanma ölçüt\w*",
    "in": r"(?:in[- ]scope|scope|goals?|objectives?|what we (?:will|are going to) (?:do|build)|includes?|must[- ]haves?|kapsam(?: dahilinde| içi| içinde)?|hedefler?|amaçlar?)",
    "out": r"(?:out[- ]of[- ]scope|not in scope|non[- ]?goals?|non[- ]?objectives?|what we (?:will not|won'?t|are not going to) (?:do|build)|won'?t(?: have| do)?|exclu(?:ded|sions?)|anti[- ]goals?|no[- ]gos?|kapsam dışı\w*|hedef(?:ler)? olmayan\w*|hedeflenmeyen\w*|yapılmayacak\w*)",
    "metric": r"(?:success (?:metrics?|criteria|measures?)|metrics?|measures? of success|key results?|kpis?|how (?:we|to) measure\w*|okrs?|başarı (?:metrik\w*|ölçüt\w*|kriter\w*)|metrikler|ölçümler)",
    "requirements": r"(?:(?:functional|non[- ]functional|user|system|product|technical|business)? ?requirements?|user stories|features?|gereksinim\w*|(?:fonksiyonel|işlevsel) gereksinim\w*|kullanıcı hikaye\w*|özellikler)",
    "open": r"(?:open (?:questions?|issues?|points?|items?)|unresolved|questions?|açık (?:sorular|konular|noktalar)|risks?(?: and .*)?|assumptions?|varsayımlar|parking lot|next steps?|future\b.*|later\b.*|backlog)",
    "glossary": r"(?:glossary|definitions?|terms?(?: and definitions?)?|terminology|abbreviations?|acronyms?|sözlük|tanımlar|kısaltmalar|terimler)",
}
SECTIONS = {k: re.compile(rf"^\W*(?:\d+(?:\.\d+)*\.?\s*)?{v}\s*(?:[:(&/\u2013\u2014-].*|\d.*)?$", re.I) for k, v in SECTIONS.items()}
KNOWN = set("""API APIS URL URLS URI HTTP HTTPS HTML CSS JSON XML YAML CSV PDF PNG JPG JPEG GIF SVG SQL UI UX ID IDS IP TCP UDP DNS TLS SSL SSH FTP REST CRUD CPU GPU RAM ROM USB OS IOS PC TV AM PM UTC GMT EU UK US USA UN FAQ
PRD MVP KPI KPIS OKR OKRS ROI QA CI CD SDK CLI IDE AI ML LLM LLMS GDPR KVKK WCAG ARIA OAUTH JWT SSO MFA 2FA OTP SMS PIN QR VPN AWS GCP CDN SEO CRM ERP SLA SLO SLI B2B B2C SaaS SAAS PR PRS FR NFR US AC REQ BR UC TBD TODO N/A NA OK
MUST SHOULD SHALL NOT MAY COULD WONT WON WILL AND OR IF THEN ELSE GIVEN WHEN ALL ANY NO YES THE FOR WITH EUR USD TRY GBP ASAP ETA FYI TBC TBA CEO CTO CFO COO HR IT PDFS MB GB TB KB MS UTF ASCII ISO RFC IEEE W3C README LICENSE NULL TRUE FALSE GET POST PUT DELETE PATCH HEAD OPTIONS
PID SHA RUN CI/CD PII OSS IBAN MCP CC BY SMART ADR UTF8 DB OAUTH2 LAN WAN GUI SMTP IMAP HMAC CORS CSRF XSS DOM SPA SSR ORM YAML TOML BOM MIT GPL WAL DSL QUIC RTL LTR LV PASS FAIL HIGH MEDIUM LOW NEW OLD ONLY NEVER ALWAYS NOTE WARNING IMPORTANT STOP DO P0 P1 P2 P3 V1 V2 V3 I II III IV VI VII VIII IX XL XS DRAFT DONE OPEN VE VEYA BIR BU TC AB ABD KDV TL SELECT INSERT UPDATE WHERE FROM JOIN CREATE TABLE ALTER DROP INDEX ENUM INT UUID VARCHAR
""".split())
