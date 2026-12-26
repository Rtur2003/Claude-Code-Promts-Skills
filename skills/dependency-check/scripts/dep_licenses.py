"""What a license name from a registry means for somebody who uses the package. Used by check_deps.py --licenses.

It sorts names, it does not give legal advice: a registry repeats what the author typed. Standard library only.
"""

import re

# A copy or a service that uses the package can owe its users the source code of the whole program.
STRONG = re.compile(r"\b(?:AGPL|SSPL|OSL|EUPL|CECILL(?!-[BC])|(?<!L)GPL)(?:\b|v?\d)|\bGNU (?:Affero )?General Public|\bAffero\b|Server Side Public License|European Union Public Licen[cs]e", re.I)
WEAK = re.compile(r"\bLGPL|\bLesser General Public|\bLibrary or Lesser|(?:with|-)[ \w.-]*exception", re.I)
# Not an open source license: use, resale, or a hosted service is limited, or needs a contract.
LIMITED = re.compile(r"\bUNLICENSED\b|\bproprietary\b|\bcommercial\b|\bBUSL\b|\bBusiness Source|\bElastic[- ]?(?:License|2)|\bCommons Clause|\bPolyForm|\bCC-BY-(?:NC|ND)|\bnon-?commercial|\bAll rights reserved|\bFSL-|\bFunctional Source", re.I)
UNCLEAR = re.compile(r"^(?:see\b.*|custom.*|other.*|license|licen[cs]e\.\w+|file:.*|dual license|.*https?://.*)$", re.I)


def judge_license(names):
    """(rule, message), or None when the names give no reason to look."""
    if not names:
        return "license-missing", "the registry names no license. Look for one in its repository: without a license, nobody has permission to use the code"
    shown = ", ".join(names)[:80]
    # Several entries and OR both mean a choice in npm, Composer, and SPDX. PyPI classifiers and gems do not say which, so any permissive one is enough.
    choices = [part for name in names for part in re.split(r"\s+OR\s+|(?<=\w)\s*/\s*(?=[A-Z])", name.strip("() "))]
    if all(LIMITED.search(part) for part in choices):
        return "license-limited", f"the license is \"{shown}\", which is not an open source license. Read what it allows before you build on it"
    if all(STRONG.search(part) and not WEAK.search(part) for part in choices):
        return "license-copyleft", f"the license is \"{shown}\". If you pass your program on (or, for AGPL and SSPL, offer it over a network), it can require you to publish your source code. Decide whether that fits"
    if all(UNCLEAR.match(part.strip()) for part in choices):
        return "license-unclear", f"the registry says only \"{shown}\". Read the license file in its repository"
    return None
