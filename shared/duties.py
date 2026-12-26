"""Who must, may, or must not do what: duty words and parties in English, Turkish, and German sentences.

This finds words, it does not understand them. A caller may say "the words for the duty changed", never
"the meaning is the same".
Edit shared/duties.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.
"""

import re
from collections import Counter

from facts import turkish_lower

BOTH, OTHER, WE, YOU = "each party", "the other party", "we", "you"

# --- which language ----------------------------------------------------------------------------------------

GERMAN = re.compile(r"\b(?:der|die|das|und|nicht|ist|oder|mit|f\u00fcr|von|dem|den|des|ein|eine|einer|wird|werden|nach)\b", re.I)
ENGLISH = re.compile(r"\b(?:the|of|and|to|in|or|is|by|for|shall|any)\b", re.I)


def language(text):
    """'tr', 'de', or 'en'. English is the answer for everything else too."""
    if len(re.findall(r"[\u0131\u011f\u015f\u0130\u011e\u015e]|\bve\b", text)) > len(text) / 400:
        return "tr"
    german = len(GERMAN.findall(text))
    return "de" if german > 2 * len(ENGLISH.findall(text)) and german * 25 > len(text.split()) else "en"


# --- wording that means the same ---------------------------------------------------------------------------

def rules(*pairs):
    return [(re.compile(pattern, re.I), new) for pattern, new in pairs]


MODAL = r"(?:shall|must|will|may|can|should)"
SAME = {
    "en": rules(
        (r"\bwon['\u2019]t\b", "will not"), (r"\bcan(?:['\u2019]t|not)\b", "can not"), (r"n['\u2019]t\b", " not"), (r"['\u2019]ll\b", " will"), (r"['\u2019]re\b", " are"), (r"['\u2019]s not\b", " is not"),
        (r",?\s*\b(?:including\b,?\s*)?(?:but|and) (?:is |are )?not (?:be )?limited to\b|\bincluding,? without limitation\b|,?\s*\bwithout limitation\b", " including"),
        (r"\bwhether or not\b|\bregardless of whether\b", "whether"), (r"\bno longer\b", "stops to"), (r"\bif not,", "otherwise,"),
        (r"\b(?:no|not) later than\b", "within"), (r"\bwithout (?:undue |unreasonable |any )?delay\b", "promptly"), (r"\bforthwith\b|\bat once\b|\bwith immediate effect\b", "immediately"),
        (r"\b(?:not|no|never|nor) (?:be )?(?:less|fewer|earlier|lower) than\b|\ba minimum(?: of)?\b|\bat a minimum\b", "at-least"), (r"\bat least\b|\bminimum\b", "at-least"),
        (rf"\b({MODAL}) (?:not|in no event|under no circumstances|never) (?:exceed|be (?:more|greater|higher) than)\b", r"\1 be at-most"),
        (r"\b(?:is|are) (?:limited to|capped at|restricted to)\b", "shall be at-most"), (r"\b(?:limited to|capped at|restricted to)\b", "at-most"),
        (r"\b(?:not|no) (?:more|greater|higher) than\b|\ba maximum(?: of)?\b|\bup to\b|\bat most\b|\bmaximum\b|\bnot exceeding\b", "at-most"),
        (r"\b(?:is|are) (?:strictly )?(?:prohibited|forbidden|barred|precluded) from\b|\b(?:is|are) not (?:entitled|permitted|allowed|authori[sz]ed) to\b|\b(?:has|have) no right to\b|\b(?:shall|must|will) refrain from\b", "shall not"),
        (r"\b(?:shall|will) (?:have|bear|incur|accept) no (?:(liability|responsibility|obligation)|right)\b", lambda m: "shall not be liable" if (m[1] or "").lower() in ("liability", "responsibility") else "shall not"),
        (r"\b(?:has|have|bears?|accepts?) no (?:liability|responsibility)\b|\b(?:is|are) not (?:liable|responsible)\b", "shall not be liable"),
        (r"\b(?:is|are) (?:liable|responsible)\b", "shall be liable"),
        (r"\bcan not\b", "may not"),
        (r"\b(?:is|are) (?:required|obliged|obligated|bound) to\b|\b(?:has|have) (?:to|an obligation to|a duty to)\b|\bneeds? to\b|\b(?:agrees?|undertakes?|covenants?|commits?) (?:to|that (?:it|they|he|she) (?:shall|will))\b", "shall"),
        (r"\b(?:is|are|shall be|will be) (?:entitled|permitted|allowed|authori[sz]ed|free) to\b|\b(?:has|have|shall have|will have|reserves?) the right to\b|\b(?:is|are) able to\b", "may"),
        (rf"\b(?:in no event|under no circumstances|at no time|in no case)\s+({MODAL})\s+((?:the |each |either )?[\w-]+)\b", r"\2 \1 not"),
        (rf"\b(?:in no event|under no circumstances|at no time|in no case)\b(?=[^.;]{{0,120}}\b{MODAL}\b)([^.;]{{0,120}}?)\b({MODAL})\b", r"\1\2 not"),
        (rf"\bneither\s+(?:of the\s+)?part(?:y|ies)\b([^.;]{{0,120}}?)\b({MODAL})\b", r"each party\1\2 not"), (rf"\bno party\b([^.;]{{0,120}}?)\b({MODAL})\b", r"each party\1\2 not"),
        (rf"\bneither\b([^.;]{{0,80}}?)\bnor\b([^.;]{{0,80}}?)\b({MODAL})\b", r"\1and\2\3 not"), (rf"\bnothing in\b([^.;]{{0,80}}?)\b({MODAL})\b", r"\1\2 not"),
        (r"\bnothing in\b([^.;,]{0,60}?)\b(limits|excludes|restricts|prevents|affects|obliges|requires|gives|grants)\b", r"\1does not \2"), (rf"\b({MODAL})\s+at all times\s+", r"\1 "),
        (r"\bnot (?:to )?(?:be )?unreasonably\b", "reasonably"),
        (r"\b(?:except|save) (?:for|as|to the extent|where|when|if|that)\b|\bwith the exception of\b|\bapart from\b|\bother than\b|\bexcluding\b|\bbut not\b|\bsave\b(?= )|\bunless\b|\bexcept\b", "except"),
        (r"\bprior to\b", "before"), (r"\bin writing\b", "written"), (r"\b(?:in advance|beforehand|advance)\b", "prior"), (r"\b(?:solely and )?exclusively\b|\bsolely\b", "only"), (r"\bsole and exclusive\b|\bsole\b", "exclusive"), (r"\breasonably\b", "reasonable"), (r"\bmaterially\b", "material"),
        (r"\bbreach(?:es)? in a material way\b", "material breach"), (r"\bnon-exclusively\b|\bnonexclusive(?:ly)?\b|\bnot exclusive\b", "non-exclusive"), (r"\bnontransferable\b|\bnot transferable\b", "non-transferable"),
        (r"\bnot (irrevocable|revocable)\b", lambda m: "revocable" if m[1].lower() == "irrevocable" else "irrevocable")),
    "tr": rules(
        (r"\ben az\b|\basgari\b|\bminimum\b", "at-least"), (r"\ben (?:fazla|\u00e7ok)\b|\bazami\b|\bmaksimum\b", "at-most"),
        (r"(?:'?[yn]?[\u0131iu\u00fc])?\s*(?:a\u015famaz|ge\u00e7emez|a\u015fmaz|ge\u00e7mez|a\u015fmayacakt\u0131r|ge\u00e7meyecektir)\b|\bile s\u0131n\u0131rl\u0131(?:d\u0131r| olacakt\u0131r)\b", " at-most"),
        (r"\b(?:yaln\u0131zca|yaln\u0131z|sadece)\b", "ancak"), (r"\b(?:d\u0131\u015f\u0131nda|haricinde)\b", "hari\u00e7"),
        (r"\b(onay|izn|muvafakat|r\u0131za)([\u0131iu\u00fc]n?[\u0131iu\u00fc]?)?\s+(?:olmaks\u0131z\u0131n|olmadan|olmad\u0131k\u00e7a|al\u0131nmadan|al\u0131nmaks\u0131z\u0131n|al\u0131nmad\u0131k\u00e7a|almadan|almaks\u0131z\u0131n|almad\u0131k\u00e7a)\b", r"\1\2 olmadan"),
        (r"\b(?:gecikmeksizin|gecikmeden|vakit ge\u00e7irmeksizin|ivedilikle|hemen)\b", "derhal"), (r"\bhi\u00e7bir (?:surette|\u015fekilde|halde|zaman)\b|\bkesinlikle\b", "")),
    "de": rules(
        (r"\bmindestens\b|\bwenigstens\b", "at-least"), (r"\bh\u00f6chstens\b|\bmaximal\b|\bbis zu\b|\bnicht mehr als\b", "at-most"), (r"\b(?:unverz\u00fcglich|umgehend|ohne schuldhaftes z\u00f6gern)\b", "unverz\u00fcglich"),
        (r"\b(?:au\u00dfer|es sei denn|mit ausnahme(?: von)?|ausgenommen|sofern nicht)\b", "au\u00dfer"), (r"\bausschlie\u00dflich\b", "nur"), (r"\bausschlie\u00dfliche[nrms]?\b", "ausschlie\u00dflich"),
        (r"\bschriftlich(?:e[nrms]?)?\b|\bin schriftform\b", "schriftlich")),
}


def same_words(text, lang):
    """The text with different ways to say one thing replaced by a single one."""
    for pattern, new in SAME[lang]:
        text = pattern.sub(new, text)
    return text


# --- duty words --------------------------------------------------------------------------------------------

# The verb of a Turkish duty stands in the present: "bedeli öder" is "shall pay". These verbs state something instead.
STATES = (r"(?:ol|say\u0131l|kabul edil|uygulan|ifade ed|anlam\u0131na gel|gel|i\u00e7er|kapsa|olu\u015f|do\u011f|ba\u015fla|bit|sona er|er|y\u00fcr\u00fcrl\u00fc\u011fe gir|gir|kal|bulun|ta\u015f\u0131|ge\u00e7|denil|den|an\u0131l|belirle|belirt|g\u00f6ster|d\u00fczenlen|"
          r"yer al|al\u0131n\u0131r say|ge\u00e7erli ol|esas al\u0131n|ibaret|hesaplan|uza|yenilen|son bul|olabil|vard|var|kar|yarar|zarar|kadar|karar|tekrar|\u00fczer|di\u011fer|her|bir|eser|haber|iste|g\u00f6r|yeter)")
AORIST = r"(?<=\w)[a\u0131iuo\u00f6\u00fce]r(?:lar|ler)?(?=\s*(?:[.;:!]|$|,|\bve\b|\bveya\b))"
FORCE = {
    "en": (
        ("forbids", re.compile(r"\b(?:shall|must|may|will|can|does|do|is|are|should)\s?not\b", re.I)),
        ("allows", re.compile(r"\bmay\b(?!\s+(?:19|20)?\d)|\bcan\b", re.I)),
        ("requires", re.compile(r"\b(?:shall|must|will)\b", re.I))),
    "tr": (
        ("forbids", re.compile(r"(?<=\w)m[ae]z(?:lar|ler)?(?=\s*(?:[.;:!,)]|$|\bve\b|\bveya\b|\bancak\b))|(?<=\w)(?:mayacakt\u0131r|meyecektir|mayacak|meyecek|mamal\u0131d\u0131r|memelidir)(?:lar|ler)?\b|\byasakt\u0131r\b|\bhakk\u0131(?:na sahip de\u011fildir| yoktur| bulunmamaktad\u0131r)|\bm\u00fcmk\u00fcn de\u011fildir\b", re.I)),
        ("allows", re.compile(r"(?<=\w)[ae]bilir(?:ler|lar)?\b|\bhakk\u0131na sahiptir\b|\bhakk\u0131 (?:vard\u0131r|bulunmaktad\u0131r)\b|\byetkilidir(?:ler)?\b|\bserbesttir(?:ler)?\b", re.I)),
        ("requires", re.compile(rf"(?<=\w)(?:mal\u0131d\u0131r|melidir|acakt\u0131r|ecektir)(?:lar|ler)?\b|\b(?:zorunda|y\u00fck\u00fcml\u00fc|mecbur|sorumlu)(?:d\u0131r|d\u00fcr|dur)(?:lar|ler)?\b|\b\w+{AORIST}", re.I))),
    "de": (
        ("forbids", re.compile(r"\b(?:darf|d\u00fcrfen|kann|k\u00f6nnen|haftet|haften|ist|sind|wird|werden)\b(?=[^.;,]{0,120}\b(?:nicht|kein\w{0,2})\b)|\b(?:ist|sind) (?:es )?\w*\s?(?:untersagt|verboten)\b", re.I)),
        ("allows", re.compile(r"\b(?:darf|d\u00fcrfen|kann|k\u00f6nnen)\b|\b(?:ist|sind)\b[^.;,]{0,60}\b(?:berechtigt|befugt)\b", re.I)),
        ("requires", re.compile(r"\b(?:muss|m\u00fcssen|hat|haben|ist|sind)\b(?=[^.;]{0,160}\bzu(?: \w+en|\b\w*zu\w+en)\b)|\b(?:muss|m\u00fcssen)\b|\b(?:ist|sind)\b[^.;]{0,60}\bverpflichtet\b|\bverpflichte[tn] sich\b|\bschulde[tn]\b|\bhafte[tn]\b", re.I))),
}
CLAUSE_START = re.compile(r"[,;:]\s|\b(?:if|when|where|that|unless|except|provided|while|whereas|because|after|before|until|which|who|and then)\b", re.I)


class Duty:
    """One duty word: `kind` requires, allows, or forbids; `who` a tuple of parties or (); `verb` its first letters."""
    __slots__ = ("kind", "shown", "who", "verb", "start")

    def __init__(self, kind, shown, who, verb, start):
        self.kind, self.shown, self.who, self.verb, self.start = kind, shown, who, verb, start


def turkish_state(text, end):
    """True for 'geçerli olur', 'yürürlüğe girer', 'karar': an ending like a duty, but no duty."""
    tail = turkish_lower(text[max(0, end - 60):end])
    return bool(re.search(rf"\b{STATES}\w{{0,4}}$", tail)) or tail.endswith(("d\u0131r", "dir", "dur", "d\u00fcr", "t\u0131r", "tir", "tur", "t\u00fcr"))


def duties(text, lang, parties=None):
    """([Duty], the text with the duty words blanked out). `text` comes from same_words()."""
    found, rest = [], text
    actors = parties.find(text) if parties else []
    for kind, pattern in FORCE[lang]:
        for match in list(pattern.finditer(rest)):
            word = " ".join(match.group().lower().split())
            if lang == "tr" and kind == "requires" and word.endswith(("r", "rlar", "rler")) and re.search(r"[a\u0131iuo\u00f6\u00fce]r(?:lar|ler)?$", word) and not re.search(r"(?:mal\u0131d\u0131|melidi|acakt\u0131|ecekti|zorundad\u0131|y\u00fck\u00fcml\u00fcd\u00fc|mecburdu|sorumludu)r", word) and turkish_state(text, match.end()):
                continue
            if lang == "tr" and kind == "forbids" and re.search(r"\b(?:ol|say\u0131l|uygulan|edil|bulun|do\u011f|gel|gerek|yet)m[ae]z", turkish_lower(text[max(0, match.start() - 14):match.end()])):
                continue
            rest = rest[:match.start()] + " " * len(match.group()) + rest[match.end():]
            verb = verb_of(text, match, lang)
            found.append(Duty(kind, word if match.start() == 0 or not text[match.start() - 1].isalpha() else "-" + word, bearer(text, match, actors, lang), verb, match.start()))
    found.sort(key=lambda d: d.start)
    return found, rest


def verb_of(text, match, lang):
    if lang == "tr":
        word = re.search(r"\w+$", text[:match.end()])
        return turkish_lower(word.group())[:4] if word else ""
    if lang == "de":
        return ""
    words = re.findall(r"[a-z][a-z-]+", text[match.end():match.end() + 80].lower())
    words = [w for w in words if not w.endswith("ly") and w not in ("be", "been", "have", "has", "not", "also", "at", "all", "times", "the", "and", "only", "then", "otherwise", "promptly", "either")]
    return words[0][:4] if words else ""


def bearer(text, match, actors, lang):
    """The parties that the duty word is about, or () when the sentence does not name one."""
    left = max([m.end() for m in re.finditer(r"[.;]\s", text[:match.start()])], default=0)
    right = re.search(r"[.;](?:\s|$)", text[match.end():])
    right = match.end() + right.start() if right else len(text)
    before = [a for a in actors if left <= a.start and a.end <= match.start()]
    after = [a for a in actors if match.start() <= a.start < right]
    agents = [a for a in before + after if a.role == "by"]
    if lang == "tr":
        subjects = [a for a in before if a.role == "subject"]
        return names((agents or together(text, subjects, last=True))) if agents or subjects else ()
    following = text[match.end():match.end() + 60]
    if agents and after and re.match(r"\s*(?:\w+ly\s+)?(?:be|been|werden)\b", following) and agents[-1] in after:
        return names(together(text, [a for a in after if a.start >= agents[0].start], last=False))
    if lang == "de":
        subjects = [a for a in before + after if a.role == "subject"]
        return names(together(text, subjects, last=True)) if subjects else ()
    if after and re.fullmatch(r"\s*(?:the |each |either )?", text[match.end():after[0].start], re.I):
        return names(together(text, after, last=False))  # "in no event shall the Supplier be liable"
    starts = [m.end() for m in CLAUSE_START.finditer(text, left, match.start())]
    near = [a for a in before if a.role == "subject"]
    if near:
        chosen = near[-1]
        # "The Customer, within 30 days, shall pay": a pause between the subject and its verb is no new clause
        between = text[chosen.end:match.start()]
        subject_between = re.search(r"\b(?:it|they|this|the|such|any|all|each|every|no|its|their|these|those)\s+\w+[^,;]*$", re.sub(r"[^,;]*,", "", between, count=1) if between.startswith(",") else between, re.I)
        if not subject_between or re.search(r"\b(?:it|they)\s*$", between, re.I):
            return names(together(text, near, last=True))
        if not any(s > chosen.end for s in starts) and not re.search(r"\b(?:the|any|all|its|their)\s+\w+", between, re.I):
            return names(together(text, near, last=True))
    # "The liability of the Supplier shall ..." is about the Supplier
    owned = [a for a in before if a.role == "of" and a.start >= max(starts, default=left)]
    return names(owned[-1:]) if owned else ()


def together(text, actors, last):
    """'the Supplier and the Customer' as one subject: the last (or first) actor with the ones joined to it."""
    if not actors:
        return []
    chain = [actors[-1] if last else actors[0]]
    pool = actors[-2::-1] if last else actors[1:]
    for actor in pool:
        one, two = (actor, chain[-1]) if last else (chain[-1], actor)
        if not re.fullmatch(r"\s*,?\s*(?:and|or|and/or|ve|veya|ile|und|oder|&)?\s*(?:the|der|die|das)?\s*", text[one.end:two.start], re.I):
            break
        chain.append(actor)
    return chain


def names(actors):
    return tuple(sorted({a.name for a in actors}))


# --- parties -----------------------------------------------------------------------------------------------

ROLES = {
    "en": "supplier|service provider|provider|vendor|customer|client|contractor|sub-?contractor|consultant|licensor|licensee|landlord|tenant|lessor|lessee|buyer|purchaser|seller|lender|borrower|guarantor|employer|employee|company|"
          "distributor|reseller|franchisor|franchisee|publisher|author|agency|agent|principal|owner|operator|processor|controller|manufacturer|carrier|shipper|insurer|insured|assignor|assignee|recipient|discloser|"
          "disclosing party|receiving party|indemnifying party|indemnified party|investor|shareholders?|partner|affiliates?|subscriber|member|user|developer",
    "tr": "hizmet veren|hizmet alan|hizmet sa\u011flay\u0131c\u0131|lisans veren|lisans alan|kiraya veren|kirac\u0131|kiralayan|m\u00fc\u015fteri|y\u00fcklenici|alt y\u00fcklenici|ta\u015feron|tedarik\u00e7i|al\u0131c\u0131|sat\u0131c\u0131|i\u015fveren|i\u015f\u00e7i|\u00e7al\u0131\u015fan|dan\u0131\u015fman|"
          "idare|acente|distrib\u00fct\u00f6r|bayi|kefil|\u015firket|firma|ajans|kullan\u0131c\u0131|\u00fcye|platform|a\u00e7\u0131klayan taraf|alan taraf|veren taraf|kredi veren|bor\u00e7lu|alacakl\u0131|\u00fcretici|m\u00fcvekkil|avukat",
    "de": "auftraggeber(?:in)?|auftragnehmer(?:in)?|k\u00e4ufer(?:in)?|verk\u00e4ufer(?:in)?|kunde|kundin|lieferant|vermieter(?:in)?|mieter(?:in)?|lizenzgeber(?:in)?|lizenznehmer(?:in)?|arbeitgeber(?:in)?|arbeitnehmer(?:in)?|dienstleister|"
          "anbieter|besteller|unternehmer|verbraucher|darlehensgeber|darlehensnehmer|gesellschaft|hersteller|berater|nutzer|dienstverpflichtete|dienstberechtigte",
}
# The other side, then every way to name both sides.
OTHERS = {"en": r"\b(?:the|such) other(?: part(?:y|ies))?\b(?! than)(?!\s+(?!part)[a-z]+s?\b(?<!and)(?<!or)(?<!of)(?<!in)(?<!to)(?<!for)(?<!from))|\bone another\b|\beach other\b", "tr": r"\b(?:di\u011fer|kar\u015f\u0131) taraf\w*", "de": r"\bandere[nrms]? (?:vertrags)?partei\b"}
SIDES = {
    "en": r"\b(?:each|either|any|both|neither|no|every|all|one)\s+(?:of\s+)?(?:the\s+)?(?:undersigned\s+)?part(?:y|ies)\b(?: hereto)?|\bthe parties\b(?: hereto)?|\bparties hereto\b|(?<!\w )\bparties\b|\ba party\b(?: hereto)?|\b(?:both|each) of them\b",
    "tr": r"\btaraflardan (?:her )?(?:hangi )?(?:biri|hi\u00e7biri|herhangi biri)(?:n\w*)?|\bher (?:iki |bir )?taraf\w*|\bhi\u00e7bir taraf\w*|\bherhangi bir taraf\w*|\btaraflar\w*",
    "de": r"\b(?:jede[rsn]?|beide[rn]?|keine[rn]?|eine)\s+(?:der\s+)?(?:vertrags)?partei(?:en)?\b|\b(?:die|der|den)\s+(?:vertrags)?parteien\b",
}
NO_PARTY = set("agreement contract section clause article paragraph schedule exhibit annex appendix attachment term terms fee fees price charges service services product products goods work works notice notices policy court courts tribunal arbitrator arbitrators "
               "information data law laws license licence licenses software invoice invoices payment payments interest date period order orders provisions provision nothing it they this that these those which who such each any all no there he she we you i "
               "termination confidentiality liability renewal warranty deliverables documentation website site content party parties board committee directors secretary intellectual property rights material materials s\u00f6zle\u015fme hizmet hizmetler bedel \u00fccret taraf taraflar".split())
UPPER = "A-Z\u00c7\u011e\u0130\u00d6\u015e\u00dc\u00c4"
PAPERS = re.compile(rf"\([^()]{{0,90}}?[\u201c\u201e\u00ab\"]\s*([{UPPER}][^\u201c\u201d\u00ab\u00bb\"()]{{1,38}}?)\s*[\u201d\u201c\u00bb\"][^()]{{0,90}}\)")
ACTIVE = re.compile(rf"(?<![\w-])([{UPPER}][\w&-]*[a-z\u00e7\u011f\u0131\u00f6\u015f\u00fc][\w&-]*)\s+(?:shall|must|will|may|agrees to|undertakes to|is entitled to)\s+(?:not\s+)?(?!be\b|have\b|mean\b|apply|survive|terminate|expire|begin|continue|remain|commence|include|prevail|govern|become|constitute|accrue)[a-z]+")
ROLE_BEFORE = (
    ("to", re.compile(r"\b(?:to|towards?|unto|upon|an|gegen\u00fcber)\s+$", re.I)), ("from", re.compile(r"\bfrom\s+$", re.I)), ("by", re.compile(r"\b(?:by|durch|vom?|von)\s+$", re.I)), ("of", re.compile(r"\b(?:of|on the part of)\s+$", re.I)),
    ("with", re.compile(r"\b(?:with|between|mit|against|gegen)\s+$", re.I)), ("for", re.compile(r"\b(?:for|on behalf of|f\u00fcr|im namen)\s+$", re.I)),
)
TURKISH_CASES = (("from", r"n?[dt][ae]n"), ("of", r"n?[\u0131iu\u00fc]n"), ("with", r"y?l[ae]"), ("by", r"(?:n?c[ae])"), ("at", r"n?[dt][ae]"), ("to", r"[yn]?[ae]"), ("object", r"[yn]?[\u0131iu\u00fc]"))


class Actor:
    __slots__ = ("start", "end", "name", "role")

    def __init__(self, start, end, name, role):
        self.start, self.end, self.name, self.role = start, end, name, role


class Parties:
    """The sides of a contract, learned from its text: defined names, common role words, and who "shall" do things."""

    def __init__(self, texts, lang):
        self.lang, joined = lang, "\n".join(texts)
        self.defined = set()
        named = Counter()
        for match in PAPERS.finditer(joined):
            named[match[1].strip()] += 1
        active = Counter(m[1] for m in ACTIVE.finditer(joined))
        role = re.compile(rf"(?:{ROLES[lang]})", re.I)
        for name in named:
            small = turkish_lower(name) if lang == "tr" else name.lower()
            if role.fullmatch(small) or active[name.split()[-1]] or lang == "tr" and re.search(rf"{re.escape(name)}\w*['\u2019]?\s*(?:,|taraf\u0131ndan)", joined) and small not in NO_PARTY:
                self.defined.add(name)
        self.defined |= {name for name, count in active.items() if count >= 2}
        self.defined = {n for n in self.defined if not set(re.split(r"\W+", n.lower())) & NO_PARTY}
        listed = [re.escape(n) for n in sorted(self.defined, key=len, reverse=True)]
        roles = ROLES[lang]
        ending = r"(?:['\u2019]?\w{0,7}|['\u2019])" if lang == "tr" else r"(?:['\u2019]s|['\u2019])?" if lang == "en" else r"(?:n|en|s|es)?"
        # A role word written small is a party only behind an article: "the supplier", but not "user interface"
        capital = "|".join(turkish_capital(r) if lang == "tr" else capital_forms(r) for r in roles.split("|"))
        self.pattern = re.compile(rf"(?<![\w-])(?:(?P<name>{'|'.join([*listed, capital])})|(?P<small>(?:(?<=the )|(?<=each )|(?<=The )|(?<=Each )){'(?:' + roles + ')' if lang == 'en' else '(?:' + roles + ')' if lang == 'tr' else '(?!)'}))(?P<ending>{ending})(?![\w-])")
        if lang == "tr":
            self.pattern = re.compile(rf"(?<![\w-])(?:(?P<name>{'|'.join([*listed, capital])})|(?P<small>{roles}))(?P<ending>{ending})(?![\w-])")
        self.other, self.sides = re.compile(OTHERS[lang], re.I), re.compile(SIDES[lang], re.I)
        self.canon = {}
        self.pronouns = {"en": re.compile(r"(?<![\w-])(?:(we|us|our|ours)|(you|your|yours))(?![\w-])", re.I)}.get(lang) if len(re.findall(r"\b(?:we|you)\s+(?:may|must|shall|will|agree|can)\b", joined, re.I)) >= 2 else None

    def canonical(self, name):
        small = turkish_lower(name) if self.lang == "tr" else name.lower()
        for ending in ("ies", "s"):
            if self.lang == "en" and small.endswith(ending) and not small.endswith("ss"):
                small = small[:-len(ending)] + ("y" if ending == "ies" else "")
        return self.canon.setdefault(small, name if name[:1].isupper() and not name.isupper() else name.title() if self.lang != "tr" else name[:1].upper() + small[1:])

    def find(self, text):
        """[Actor] in reading order. Two sides named together count as both sides."""
        found, taken = [], []

        def add(match, name, role):
            if not any(s < match.end() and match.start() < e for s, e in taken):
                taken.append(match.span())
                found.append(Actor(match.start(), match.end(), name, role))
        for match in self.other.finditer(text):
            add(match, OTHER, self.role(text, match, match.group()))
        for match in self.sides.finditer(text):
            add(match, BOTH, self.role(text, match, match.group()))
        for match in self.pattern.finditer(text):
            if self.lang == "en" and re.match(r"\s+(?:\"|['\u2019]|" + r"Agreement|Data|Content|Account|Materials?|Portal|Services?|Information|Property|Products?|Systems?|Affiliates?|Personnel|Group|Indemni)", text[match.end():]):
                add(match, self.canonical(match["name"] or match["small"]), "of")
                continue
            if self.lang == "tr" and match["ending"] and not turkish_case(match["ending"]):
                continue
            add(match, self.canonical(match["name"] or match["small"]), self.role(text, match, match["ending"]))
        for match in self.pronouns.finditer(text) if self.pronouns else ():  # terms of use: "we may", "you must"
            word = match.group().lower()
            add(match, WE if match[1] else YOU, "of" if word.startswith(("our", "your")) else "to" if word == "us" else self.role(text, match, ""))
        found.sort(key=lambda a: a.start)
        return found

    def role(self, text, match, ending):
        if self.lang == "tr":
            if re.match(r"\s*taraf\u0131ndan\b", text[match.end():], re.I):
                return "by"
            if match.re is self.pattern:
                return turkish_case(ending) or "subject"
            low = turkish_lower(ending)
            if re.search(r"tarafl?ar?ca$", low):
                return "by"
            stem = re.fullmatch(r".*?(?:taraflar|taraf|biri|hi\u00e7biri)('?\w*)", low)
            return (turkish_case(stem[1]) if stem and stem[1] else "") or "subject"
        if re.search(r"['\u2019]s?$", ending or ""):
            return "of"
        before = re.sub(r"\b(?:the|each|its|such|any|an?|said|both|either|other|applicable)\s+$", "", text[max(0, match.start() - 40):match.start()], flags=re.I)
        if self.lang == "de":
            article = re.search(r"\b(der|die|das|dem|den|des|vom|zum)\s+$", text[max(0, match.start() - 8):match.start()], re.I)
            before = re.sub(r"\b(?:der|die|das|dem|den|des)\s+$", "", before, flags=re.I)
            for name, pattern in ROLE_BEFORE:
                if pattern.search(before):
                    return name
            if match.re is not self.pattern:
                return "subject"
            return {"dem": "to", "zum": "to", "vom": "by", "des": "of", "den": "object"}.get(article[1].lower() if article else "", "subject")
        for name, pattern in ROLE_BEFORE:
            if pattern.search(before):
                return name
        after = text[match.end():]
        if re.match(rf"\s*(?:,[^,.;]{{0,80}},)?\s*(?:(?:and|or)\s+(?:the\s+)?[A-Z]\w+\s+)?(?:\w+ly\s+)?(?:{MODAL}|agrees?|undertakes?|warrants?|represents?|acknowledges?|is|are|has|have|does|do|fails?|grants?|assigns?|pays?|keeps?|bears?|owns?|retains?|[a-z]+s)\b", after):
            return "subject"
        # behind a verb without a preposition: "pay the Supplier"
        return "subject" if not re.search(r"[a-z]\s*$", before) or re.search(r"\b(?:and|or|if|that|when|where|unless|except|which|whether|because|while|whereas|then)\s*$", before, re.I) else "to"


def turkish_capital(role):
    words = role.split()
    return "|".join((" ".join(w[:1].replace("i", "\u0130").upper() + w[1:] for w in words), " ".join(w.replace("i", "\u0130").replace("\u0131", "I").upper() for w in words)))


def capital_forms(role):
    title = re.sub(r"(?<![\w?(])([a-z\u00e4\u00f6\u00fc])", lambda m: m[1].upper(), role)
    return title


def turkish_case(ending):
    """The role that a Turkish case ending gives, '' for no ending or none that is known."""
    low = turkish_lower(ending or "").strip("'\u2019")
    low = re.sub(r"^l[ae]r", "", low)
    if not low:
        return "subject"
    return next((name for name, pattern in TURKISH_CASES if re.fullmatch(pattern, low)), "")
