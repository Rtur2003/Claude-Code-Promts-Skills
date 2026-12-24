#!/usr/bin/env python3
"""A first look at Solidity code without installing a compiler: known dangerous patterns, storage layout, and keys in configs.

    check_solidity.py                     all contracts of the project (tests, scripts, and lib/ are left out)
    check_solidity.py --base main         only added lines; also compares the storage layout of upgradeable contracts with main
    check_solidity.py --base v1.0.0 --proxies    treat every contract as running behind a proxy
    check_solidity.py src/Vault.sol       single files or folders; modifiers and bases are looked up in the whole project

It is not an audit and it does not replace Slither, `forge lint`, or fuzz tests; it says so in every report.
Nothing is compiled or executed, and there is no network. Standard library only.
Exit code: 0 = no HIGH finding, 1 = HIGH finding (--strict: MEDIUM too), 2 = something could not be checked.
"""

import argparse
import hashlib
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_code  # noqa: E402
import apei_report  # noqa: E402
import storage_layout  # noqa: E402
from contract_rules import Rules  # noqa: E402
from contracts import Source  # noqa: E402

LEFT_OUT = re.compile(r"(?i)(^|/)(lib|libs|node_modules|dependencies|tests?|mocks?|scripts?|certora|harness\w*|fuzz\w*|echidna|medusa|audits?|artifacts|cache|out|typechain[\w-]*|examples?)/|\.[ts]\.sol$|(^|/)\w*(Mock|Harness|Test)\w*\.sol$")
CONFIG = re.compile(r"(?i)(^|/)(hardhat\.config\.\w+|truffle(-config)?\.js|foundry\.toml|brownie-config\.ya?ml|wagmi\.config\.\w+|\.env(\.(?!example|sample|template|dist)[\w-]+)?)$|(^|/)scripts?/[^/]*(deploy|upgrade|verify)[^/]*\.(js|ts|sh|py|mjs|cjs)$")
KEY = re.compile(r"(?i)(accounts?|private_?key|deployer\w*|signer\w*|secret|pk|--private-key)[\"']?\s*[:=\s]\s*(?:\[|process\.env\.\w+\s*(?:\|\||\?\?)\s*\[?)?\s*[\"'`]?(?:0x)?([0-9a-f]{64})\b")
MNEMONIC = re.compile(r"(?i)mnemonic\w*[\"']?\s*[:=]\s*(?:process\.env\.\w+\s*(?:\|\||\?\?)\s*)?[\"'`]?((?:[a-z]{3,8} ){11,23}[a-z]{3,8})\b")
ENDPOINT = re.compile(r"https?://[\w.-]*(?:infura\.io/v3|alchemy\.com/v2|quiknode\.pro)/([\w-]{20,})")
# Start of the SHA-256 of the first three development accounts that anvil and hardhat print on every start
PUBLIC_KEYS = {"bc1a50966c9e6486", "8335c55334821eef", "b26ab6529d20ebeb"}


def public_key(key):
    return hashlib.sha256(key.lower().encode()).hexdigest()[:16] in PUBLIC_KEYS or len(set(key)) < 6


def configuration(report, root, names):
    for name in names:
        if not CONFIG.search(name) or re.search(r"(^|/)(node_modules|lib)/", name):
            continue
        text = apei_report.read_text(root / name, 2_000_000)
        if text is None:
            continue
        report.checked += 1
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            if line.lstrip().startswith(("//", "#", "*")) and not name.rsplit("/", 1)[-1].startswith(".env"):
                continue
            for match in KEY.finditer(line):
                if not public_key(match.group(2)):
                    report.add("HIGH", "key-in-config", name, number, f"A private key is written into this file (`{match.group(1)}`). Whoever reads the repository or its history owns the account. Move the funds and the roles to a new key first, then read the key "
                               "from a keystore (`cast wallet import`) or the environment.", allow_in=lines)
                    break
            if (match := MNEMONIC.search(line)) and not match.group(1).startswith("test test test") and len(set(match.group(1).split())) > 4:
                report.add("MEDIUM", "key-in-config", name, number, "A seed phrase is written into this file. If it was ever used outside a local test network, every account made from it is lost: move the funds and the roles first, then read the phrase from the environment.", allow_in=lines)
            if (match := ENDPOINT.search(line)) and len(set(match.group(1))) > 8:
                report.add("MEDIUM", "endpoint-key", name, number, "The RPC address holds an API key that others can use up. Read it from the environment and make a new one.", allow_in=lines)


def pinned_compiler(root, names):
    """A fixed compiler version in the project configuration makes a floating pragma harmless for its own deployments."""
    for name in names:
        if re.search(r"(^|/)(foundry\.toml|hardhat\.config\.\w+|truffle-config\.js)$", name) and "node_modules" not in name and not name.startswith("lib/"):
            text = apei_report.read_text(root / name, 2_000_000) or ""
            if re.search(r"(?m)^[ \t]*solc(_version)?\s*=\s*[\"']\d|\bversion\s*:\s*[\"']\d+\.\d+\.\d+|\bsolidity\s*:\s*[\"']\d+\.\d+\.\d+", text):
                return True
    return False


def project_folder(folder):
    """The folder with foundry.toml, a Hardhat configuration, or .git at or above this one, or None."""
    for candidate in (folder, *folder.parents):
        if any((candidate / m).exists() for m in ("foundry.toml", "hardhat.config.ts", "hardhat.config.js", "truffle-config.js", ".git")):
            return candidate
    return None


def surroundings(path, seen):
    """The other contracts of the project when only a part of it is checked: modifiers and bases live there."""
    here = path.resolve()
    top = project_folder(here if here.is_dir() else here.parent)
    if top is None or top == here:
        return top, []
    result = []
    for name in apei_report.walk(top):
        if name.endswith(".sol") and not LEFT_OUT.search(name) and (full := top / name) not in seen and len(result) < 3000:
            text = apei_report.read_text(full, 5_000_000)
            if text is not None:
                result.append(Source(name, text))
    return top, result


class Project:
    """All contracts together: names mean the same thing in every file."""

    def __init__(self, judged, others=()):
        self.sources, sources = judged, [*judged, *others]
        self.contracts = [c for s in sources for c in s.contracts]
        self.by_name = {}
        for contract in self.contracts:
            self.by_name.setdefault(contract.name, []).append(contract)
        self.contract_names = set(self.by_name)
        self.enums = {e for c in self.contracts for e in c.enums} | {m for s in sources for m in re.findall(r"(?m)^[ \t]*enum\s+(\w+)", s.raw)}
        self.structs = {}
        for holder in (*sources, *self.contracts):
            self.structs.update(holder.structs)

    def ancestors(self, contract, seen=None):
        """Names of all bases, also those whose source is not here."""
        seen = set() if seen is None else seen
        for name in contract.bases:
            if name not in seen:
                seen.add(name)
                found = self.by_name.get(name, ())
                if len(found) == 1:
                    self.ancestors(found[0], seen)
        return seen


def main():
    parser = argparse.ArgumentParser(description="First look at Solidity contracts without a compiler. Not an audit.")
    parser.add_argument("paths", nargs="*", default=["."], help="project folder or .sol files (default: this folder)")
    parser.add_argument("--base", metavar="REF", help="report only added lines, and compare the storage layout with REF")
    parser.add_argument("--proxies", action="store_true", help="with --base: treat every contract as upgradeable")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("solidity-check")
    paths, contracts = [Path(p) for p in args.paths], 0
    for path in paths:
        if path.is_file():
            root, names, chosen = path.parent, [path.name], [path.name]
        elif path.is_dir():
            root, names = path, apei_report.walk(path, args.exclude)
            chosen = [n for n in names if n.endswith(".sol") and not LEFT_OUT.search(n)]
        else:
            report.skip(path, "no such file or folder")
            continue
        part, sources = apei_report.Report("solidity-check"), []
        for name in chosen:
            text = apei_report.read_text(root / name, 5_000_000)
            if text is None:
                part.skip(name, "binary, too large, or unreadable")
                continue
            source = Source(name, text)
            if not source.balanced:
                part.skip(name, "the brackets do not close, so only a part was read")
            sources.append(source)
        part.checked += len(sources)
        top, others = surroundings(path, {(root / n).resolve() for n in chosen})
        project = Project(sources, others)
        contracts += sum(len(s.contracts) for s in sources)
        pinned = pinned_compiler(root, names) or top is not None and pinned_compiler(top, [p.name for p in top.iterdir()])
        Rules(project, part, pinned).run()
        configuration(part, root, names)
        storage_layout.annotated(project, part)
        if args.base:
            added = apei_report.added_lines(root, args.base)
            if added is None:
                part.skip(path, f"git cannot compare with {args.base}")
            else:
                part.findings = [f for f in part.findings if f["line"] in added.get(f["path"], ())]
                part.allowed = [f for f in part.allowed if f["line"] in added.get(f["path"], ())]
                storage_layout.compare(root, args.base, project, part, args.proxies)
        prefix = "" if len(paths) == 1 and path.is_dir() else (path.parent if path.is_file() else path).as_posix() + "/"
        prefix = "" if prefix == "./" else prefix
        for item in (*part.findings, *part.allowed, *part.skipped):
            item["path"] = prefix + item["path"]
        report.findings += part.findings
        report.allowed += part.allowed
        report.skipped += part.skipped
        report.notes += part.notes
        report.checked += part.checked
        report.incomplete = report.incomplete or part.incomplete
    if contracts:
        report.note("Not an audit: reentrancy across functions and contracts, price manipulation, and arithmetic were not checked. Run `slither .` (and `forge lint` in a Foundry project), write Foundry fuzz and invariant tests, and get a review before real money goes in.")
    elif not report.skipped:
        report.note("No Solidity contract here outside of tests, scripts, and libraries.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
