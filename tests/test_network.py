"""What leaves the machine: the code, `network.hosts` in the manifests, and the table in SECURITY.md agree.

    python -m unittest discover -s tests
"""

import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = {"urllib.request", "http.client", "http.server", "socket", "ssl", "ftplib", "smtplib", "telnetlib", "xmlrpc.client", "asyncio",
           "requests", "httpx", "aiohttp", "urllib3", "websockets", "webbrowser"}
PROGRAMS = {"curl", "wget", "nc", "ncat", "ssh", "scp", "rsync", "gh", "Invoke-WebRequest", "Invoke-RestMethod"}


def network_scripts():
    """{plugin folder: {skill or hook: set of hosts}} for every shipped Python file that imports a network module."""
    found = {}
    for path in sorted(ROOT.rglob("*.py")):
        parts = path.relative_to(ROOT).parts
        plugin = Path(*parts[:2]) if parts[0] == "plugins" else Path(".")
        inside = parts[2:] if parts[0] == "plugins" else parts
        if inside[0] not in ("skills", "hooks", "agents", "workflows"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        names |= {name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module for name in [node.module] + [f"{node.module}.{a.name}" for a in node.names]}
        if names & MODULES:
            hosts = {match.group(1) for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                     for match in [re.match(r"https://([a-z0-9.-]+\.[a-z]+)(/|$)", node.value)] if match}
            found.setdefault(plugin.as_posix(), {}).setdefault(inside[1], set()).update(hosts)
    return found


def manifest_hosts(plugin):
    data = json.loads((ROOT / plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return set(data.get("network", {}).get("hosts", []))


def security_rows():
    """The first cell and the text of each row in the table of SECURITY.md."""
    text = (ROOT / "SECURITY.md").read_text(encoding="utf-8").split("## What leaves your machine", 1)[1]
    return [(row.split("|")[1], row) for row in text.splitlines() if row.startswith("| ") and not row.startswith("| Component")]


class Network(unittest.TestCase):
    def test_the_search_finds_the_known_ones(self):
        self.assertEqual({skill for skills in network_scripts().values() for skill in skills},
                         {"dependency-check", "capability-audit", "doc-link-audit", "reference-check"},
                         "a new script opens a connection: add it to SECURITY.md, to network.hosts, and here")

    def test_manifests_name_exactly_the_hosts_in_the_code(self):
        code = network_scripts()
        for path in [ROOT / ".claude-plugin", *sorted((ROOT / "plugins").glob("*/.claude-plugin"))]:
            plugin = path.parent.relative_to(ROOT).as_posix()
            with self.subTest(plugin=plugin):
                self.assertEqual(manifest_hosts(plugin), set().union(*code.get(plugin, {}).values()))

    def test_security_md_names_each_script_with_its_hosts(self):
        rows = security_rows()
        for plugin, skills in network_scripts().items():
            for skill, hosts in skills.items():
                text = " ".join(row for name, row in rows if f"`{skill}" in name)
                with self.subTest(skill=skill):
                    self.assertTrue(text, "no row in the table")
                    for host in hosts:
                        self.assertIn(host, text)

    def test_shell_scripts_and_workflows_open_no_connection(self):
        checked = 0
        for folder in ("hooks", "skills", "plugins", "workflows"):
            for path in (ROOT / folder).rglob("*"):
                if path.suffix not in (".sh", ".awk", ".ps1", ".js") or "node_modules" in path.parts:
                    continue
                checked += 1
                for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    code = re.sub(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'|/(?:[^/\\]|\\.)+/|(^|\s)(#|//).*", " ", line)
                    words = set(re.findall(r"(?:^|[;|&(]\s*|\bexec\s+)([\w-]+)(?=\s|$)", code.strip()))
                    self.assertFalse(words & PROGRAMS or re.search(r"\b(?:fetch|XMLHttpRequest|getline\s*<\s*/inet)\b\s*\(", code), f"{path}:{number}: {line.strip()[:100]}")
        self.assertGreater(checked, 10)


if __name__ == "__main__":
    unittest.main()
