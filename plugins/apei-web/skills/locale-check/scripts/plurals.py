"""Which plural forms each language needs, from Unicode CLDR 49 (October 2026), cardinal numbers.
Source: https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/plurals.json

Each row: forms that whole numbers below a million need | forms used only for fractions or exact millions |
what `one` covers | languages. `one` is "-" when it means exactly 1, "zero" when it also means 0, and "wide"
when it means other numbers too (21, 31 ... in Russian), so that a text for it must show the number.
Vietnamese got `one` (0 and 1) only in CLDR 49. Runtimes with older data never ask for it, and `other` is used
where it is missing, so `one` stands in the second column: it may be absent, but its text must fit 0 as well.
"""

_ROWS = """
one other | - | - | af an asa ast az bal bem bez bg brx ce cgg chr ckb da de dv ee el en eo et eu fi fo fur fy gsw ha
    haw hu ia ie io jgo jmc ka kaj kcg kk kkj kl ks ksb ku ky lb lg lij mas mgo ml mn mr nah nb nd ne nl nn nnh no nr
    ny nyn om or os pap ps rm rof rwk saq sc sd sdh seh sn so sq ss ssy st sv sw syr ta te teo tig tk tn tr ts ug ur
    uz ve vo vun wae xh xog yi
one other | - | zero | ak am as bho bn csw doi fa ff gu guw hi hy kab kn kok kok-Latn ln mg nso pa pcm si tg ti wa zu
zero one two few many other | - | - | ar ars cy kw
one few many | other | wide | be ru uk
zero one other | - | - | blo cv ksh lag
other | - | - | bm bo dz hnj id ig ii ja jbo jv jw kde kea km ko lkt lo ms my nqo osa sah ses sg su th to tpi und wo
    yo yue zh
one two few other | many | wide | br gv sgs
one few other | - | wide | bs hr sh sr
one other | many | - | ca es gl it lld pt-PT scn vec
one other | - | wide | ceb fil is mk tl tzm
one few other | many | - | cs sk
one two few other | - | wide | dsb gd hsb sl
one other | many | zero | fr pt
one two few many other | - | - | ga mt
one two other | - | - | he iu naq sat se sma smi smj smn sms
one few other | many | wide | lt
zero one other | - | wide | lv prg
one few other | - | - | mo ro
one few many | other | - | pl
one few other | - | zero | shi
other | one | zero | vi
"""
FORMS = ("zero", "one", "two", "few", "many", "other")
RULES = {}
for _row in _ROWS.replace("\n    ", " ").strip().splitlines():
    _need, _rare, _one, _languages = (part.strip() for part in _row.split("|"))
    for _language in _languages.split():
        RULES[_language] = (tuple(_need.split()), tuple(_rare.replace("-", "").split()), _one)
# Retired codes that Android still uses, and country codes that people write by mistake.
OLD_CODES = {"iw": "he", "in": "id", "ji": "yi", "cn": "zh", "jp": "ja", "ua": "uk", "cz": "cs", "dk": "da", "gr": "el", "kr": "ko"}
# Codes without plural rules that still are languages, so that ab.json next to en.json is recognised.
OTHER_LANGUAGES = set("""aa ab ae an ang arn arz ast av ay ba ban bar bh bi bik bjn bcl bxr ch cho chy ckb co cr crh cu cy cv dag diq dty
dv enm eo ext frp frr gag gan gn gor gcr got gsw hak haz hif ho hyw hz ik ilo inh io iu jam jv kaa kbd kbp kg ki kj koi kr krc kv kw la lad lb lbe
lez lfn li lij lmo ln lrc ltg lzh mai map mdf mh mhr min mnw mrj mwl my myv mzn na nap nds new ng nov nrm nv ny oc oj olo pag pam
pap pcd pdc pfl pi pih pms pnb pnt qu rn rue rup rw sa sah sat scn sco sg sm sma smn sn srn stq su szl szy tay tcy tet tg ti tlh tok tum tw
ty tyv udm vec vep vls vo wa war wo wuu xal xmf yi za zea zgh""".split())


def language(code):
    """The language part of a locale code: `pt_BR` gives `pt`, Android's `iw` gives `he`."""
    first = code.replace("_", "-").split("-")[0].lower()
    return first if first in RULES else OLD_CODES.get(first, first)


def forms(code):
    """(needed, rare, meaning of one) or None when the language is not in the table."""
    whole = code.replace("_", "-")
    return RULES.get(whole) or RULES.get(language(code))
