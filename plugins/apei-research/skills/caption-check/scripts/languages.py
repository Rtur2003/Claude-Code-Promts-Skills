"""Eight languages as far as caption-check needs them: frequent words to recognize one, and words of negation.

Standard library only.
"""

import re
from collections import Counter

FREQUENT = {
    "en": "the and is of to that you it this we was are with have what for not be your they there from about would but",
    "tr": "bir ve bu için da de çok ne var gibi daha ama değil ben sen biz o şey kadar olarak nasıl olan çünkü yok mi",
    "de": "der die das und ist nicht ich sie es ein eine zu wir mit auf den für auch von aber was dass sich wie",
    "fr": "le la les et est de des un une que qui dans pour pas vous nous je ce il sur avec plus mais ça",
    "es": "el la los y es de que en un una por para no se con lo pero más como esto está muy las del",
    "it": "il la di che è e un una per non sono con si ma questo come più della ho nel anche gli lo del",
    "pt": "o a os e é de que em um uma para não com se por mais como isso você está mas do da eu",
    "nl": "de het een en is van dat ik je niet we op te zijn in die voor met maar er ook dit als wat",
}
FREQUENT = {name: set(words.split()) for name, words in FREQUENT.items()}
NAMES = {"english": "en", "eng": "en", "turkish": "tr", "tur": "tr", "turkce": "tr", "türkçe": "tr", "german": "de", "ger": "de", "deu": "de", "deutsch": "de", "french": "fr", "fre": "fr", "fra": "fr", "spanish": "es", "spa": "es",
         "italian": "it", "ita": "it", "portuguese": "pt", "por": "pt", "dutch": "nl", "nld": "nl", "dut": "nl"}
SHOWN = {"en": "English", "tr": "Turkish", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese", "nl": "Dutch"}
NEGATIVE = {
    "en": r"\b(?:not|no|never|nothing|nobody|none|neither|nor|without|cannot|can't|nowhere)\b|n['\u2019]t\b",
    "tr": r"\b(?:değil\w*|yok\w*|hiç\w*|asla|hayır|ne\b.+\bne|olmadan|kimse\w*)\b|\w{2,}(?:m[ae](?:d[ıi]|m[ıi]ş|m[ae](?:k|l[ıi]|s[ıi])|z\b|zs|z[ıid]|y[ae]c[ae]|y[ae]n|y[ae]l[ıi]m|y[ıi]n|y[ıi]p|d[ae]n\b(?!\s+(?:önce|evvel))|s[ae]|s[ıi]n|l[ıi]|kt[ae]n)|m[ıiuü]yor|s[ıiuü]z)\w*",
    "de": r"\b(?:nicht|kein\w*|nie|niemals|nichts|niemand\w*|weder|ohne|nein)\b",
    "fr": r"\b(?:ne|pas|jamais|rien|personne|aucun\w*|sans|non|ni)\b|\bn['\u2019]",
    "es": r"\b(?:no|nunca|jamás|nada|nadie|ningun\w*|ningún|sin|tampoco|ni)\b",
    "it": r"\b(?:non|mai|niente|nulla|nessun\w*|senza|no|né|neanche|nemmeno)\b",
    "pt": r"\b(?:não|nunca|jamais|nada|ninguém|nenhum\w*|sem|nem)\b",
    "nl": r"\b(?:niet\w*|geen|nooit|niemand|zonder|nee|noch)\b",
}
NEGATIVE = {name: re.compile(pattern, re.I) for name, pattern in NEGATIVE.items()}


def named(path):
    """The language that a file name or its folder states: talk.tr.srt, talk_tr.vtt, turkish/talk.srt."""
    parts = path.parts[-2:]
    stem = re.split(r"[.\s_()\[\]-]+", path.stem.lower())
    for word in [*reversed(stem[1:]), *([parts[0].lower()] if len(parts) > 1 else []), *stem[:1]]:
        if word in FREQUENT and (len(stem) > 1 or path.stem.lower() == word):
            return word
        if word in NAMES:
            return NAMES[word]
    return ""


def spoken(words):
    """(language, its share of frequent words, the shares of all) or ("", 0, {}) when there is too little text or no clear answer."""
    counted = Counter(w.lower().replace("\u2019", "'") for w in words)
    total = sum(counted.values())
    if total < 40:
        return "", 0, {}
    shares = {name: sum(counted[w] for w in known) / total for name, known in FREQUENT.items()}
    (best, first), (_, second) = sorted(shares.items(), key=lambda p: -p[1])[:2]
    return (best, first, shares) if first >= 0.12 and first >= 1.5 * second else ("", 0, shares)
