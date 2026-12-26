"""Rules for Tauri: tauri.conf.json, capability files, and two calls in the Rust code."""

import re

import apei_code
from electron_rules import find_line

SHELLS = re.compile(r"(?i)(^|[/\\])(sh|bash|zsh|fish|dash|cmd|powershell|pwsh|python\d*|node|deno|ruby|perl|osascript|env|sudo)(\.exe)?$")
EVERYWHERE = re.compile(r"^(\*\*?|/\*\*?|\*\*/\*|/|[A-Z]:[/\\]+\*\*?|/\*\*/\*|\*://\*.*)$")
HOME = re.compile(r"^(\$HOME|~|\$HOME/|~/)(/?\*\*?(/\*)?)?$")
STRONG = re.compile(r"^(shell:(?!allow-open|deny)|fs:(?!deny|default$)|process:|http:|sql:|updater:|opener:allow-open-path|store:|stronghold:|os:|clipboard-manager:allow-read)")
CONFIG = re.compile(r"(^|/)(tauri(\.\w+)?\.conf\.json5?|Tauri(\.\w+)?\.toml)$")


class Tauri:
    def __init__(self, project):
        self.project, self.report = project, project.report
        self.remote = self.found = False

    def load(self, name):
        from check_desktop import JsonError, read_json, tomllib
        text = self.project.text(name) or ""
        try:
            if not name.endswith(".toml"):
                return text, read_json(text)
            if tomllib is None:
                self.report.skip(name, "reading TOML needs Python 3.11 or newer")
                return text, None
            return text, tomllib.loads(text)
        except (JsonError, ValueError, RecursionError) as error:
            self.report.skip(name, f"not readable ({error})")
            return text, None

    def add(self, severity, rule, name, text, needle, message):
        self.report.add(severity, rule, name, find_line(text, needle), message, allow_in=text.splitlines())

    def run(self):
        folders = set()
        for name in self.project.names:
            if CONFIG.search(name) and not apei_code.TEST_PATH.search(name) and "/schemas/" not in name:
                text, data = self.load(name)
                if isinstance(data, dict):
                    self.report.checked += 1
                    folders.add(name.rsplit("/", 1)[0] + "/" if "/" in name else "")
                    self.config(name, text, data)
                    self.found = True
                    self.project.shipping.tauri(name, text, data)
        for name in self.project.names:
            if not any(name.startswith(f) for f in folders):
                continue
            if re.search(r"(^|/)capabilities/[^/]+(/[^/]+)*\.(json5?|toml)$", name) and "/gen/" not in name:
                text, data = self.load(name)
                items = data if isinstance(data, list) else data.get("capabilities", [data]) if isinstance(data, dict) else []
                self.report.checked += bool(items)
                for item in items:
                    if isinstance(item, dict):
                        self.capability(name, text, item)
            elif name.endswith(".rs") and not apei_code.TEST_PATH.search(name):
                self.rust(name)

    # --- configuration -------------------------------------------------------------------------------------------

    def config(self, name, text, data):
        old = data.get("tauri") if isinstance(data.get("tauri"), dict) else None
        app = as_dict(old or data.get("app"))
        security = as_dict(app.get("security"))
        partial = re.search(r"\.(windows|macos|linux|android|ios|\w+)\.(conf\.json5?|toml)$", name, re.I)
        if security.get("csp") is None and not partial:
            self.add("MEDIUM", "no-csp", name, text, '"csp"' if '"csp"' in text else '"security"' if '"security"' in text else '"app"',
                     "No Content Security Policy is set, and Tauri adds its script hashes and nonces only when there is one. An injected script can then call every command this window may use. "
                     "Start with `\"default-src 'self'; connect-src ipc: http://ipc.localhost\"`.")
        self.policy(name, text, security.get("csp"))
        off = security.get("dangerousDisableAssetCspModification")
        if off is True or isinstance(off, list) and "script-src" in off:
            self.add("MEDIUM", "no-csp", name, text, "dangerousDisableAssetCspModification", "Tauri no longer adds nonces and hashes to `script-src`, so an inline script that an attacker injects can run.")
        protocol = as_dict(security.get("assetProtocol") or as_dict(as_dict(old).get("allowlist")).get("protocol"))
        scope = protocol.get("scope", protocol.get("assetScope"))
        for item in scope if isinstance(scope, list) else as_dict(scope).get("allow", []):
            if isinstance(item, str) and EVERYWHERE.match(item):
                self.add("HIGH", "files-open", name, text, f'"{item}"', f"The asset protocol serves every file on the computer to the page (`{item}`). Name the folder the app needs, such as `$APPDATA/images/**`.")
        updater = as_dict(as_dict(data.get("plugins")).get("updater") or as_dict(old).get("updater"))
        if updater.get("active") is not False:
            for url in updater.get("endpoints") or []:
                if isinstance(url, str) and re.match(r"(?i)http://(?!localhost|127\.)", url):
                    self.add("HIGH", "update-over-http", name, text, url, "The update server is asked over plain HTTP. The network can hide a fix from your users. Use https.")
            for key in ("dangerousInsecureTransportProtocol", "dangerousAcceptInvalidCerts", "dangerousAcceptInvalidHostnames"):
                if updater.get(key) is True:
                    self.add("HIGH", "update-over-http", name, text, key, f"`{key}` lets the updater talk to a server that nobody verified. Remove it from the release configuration.")
            if updater.get("endpoints") and not str(updater.get("pubkey") or "").strip():
                self.add("HIGH", "update-unsigned", name, text, "pubkey" if "pubkey" in text else "endpoints", "The updater has no public key, so it cannot check an update. Create one with `tauri signer generate`.")
        allow = as_dict(as_dict(old).get("allowlist"))
        if allow.get("all") is True:
            self.add("HIGH", "permission-wide", name, text, '"all"', "Tauri 1: the page may call every API: files, shell, windows, network. List the ones it needs.")
        shell = as_dict(allow.get("shell"))
        for item in shell.get("scope") or [] if isinstance(shell.get("scope"), list) else []:
            self.command(name, text, as_dict(item))
        for item in security.get("dangerousRemoteDomainIpcAccess") or []:
            self.remote_urls(name, text, [f"{as_dict(item).get('scheme', 'https')}://{as_dict(item).get('domain', '')}"], True)
        for item in security.get("capabilities") or []:
            if isinstance(item, dict):
                self.capability(name, text, item)

    def policy(self, name, text, csp):
        if isinstance(csp, dict):
            scripts = csp.get("script-src", csp.get("default-src", ""))
            scripts = " ".join(scripts) if isinstance(scripts, list) else str(scripts)
        elif isinstance(csp, str):
            parts = {p.split()[0]: p for p in csp.split(";") if p.split()}
            scripts = parts.get("script-src", parts.get("default-src", ""))
        else:
            return
        wide = [w for w in scripts.split()[0:] if w in ("*", "'unsafe-eval'", "http:", "https:", "data:", "blob:")]
        if wide:
            self.add("MEDIUM", "csp-wide", name, text, '"csp"', f"The policy lets scripts come from {', '.join(wide)}, which an attacker can use to get around the nonces Tauri adds.")

    # --- capabilities --------------------------------------------------------------------------------------------

    def capability(self, name, text, item):
        permissions = item.get("permissions") if isinstance(item.get("permissions"), list) else []
        names = [p if isinstance(p, str) else str(as_dict(p).get("identifier", "")) for p in permissions]
        strong = sorted({p for p in names if STRONG.match(p)})
        urls = as_dict(item.get("remote")).get("urls") or []
        self.remote_urls(name, text, [u for u in urls if isinstance(u, str)], bool(strong), strong)
        for permission in permissions:
            if isinstance(permission, str):
                if permission in ("fs:read-all", "fs:write-all"):
                    continue  # commands without a scope reach no path
                if re.match(r"fs:(allow|scope)-home(-\w+)*-recursive$", permission):
                    self.add("MEDIUM", "files-open", name, text, f'"{permission}"', f"`{permission}` opens the whole home folder to the page: keys, browser profiles, documents. Name the folder the app needs.")
                continue
            permission = as_dict(permission)
            kind = str(permission.get("identifier", ""))
            for entry in permission.get("allow") or []:
                path = entry if isinstance(entry, str) else as_dict(entry).get("path")
                if kind.startswith("shell:") and isinstance(entry, dict):
                    self.command(name, text, entry)
                elif kind.startswith(("fs:", "opener:")) and isinstance(path, str):
                    if EVERYWHERE.match(path) and kind.startswith("opener:"):
                        self.add("MEDIUM", "files-open", name, text, f'"{path}"', f"The page may open any file with its default program (`{path}`), and for a program that means starting it. Name the folder the app needs.")
                    elif EVERYWHERE.match(path):
                        self.add("HIGH", "files-open", name, text, f'"{path}"', f"`{kind}` covers every file on the computer (`{path}`). An injected script can read keys or replace programs. Name the folder the app needs.")
                    elif HOME.match(path) and not path.endswith("HOME/*"):
                        self.add("MEDIUM", "files-open", name, text, f'"{path}"', f"`{kind}` covers the whole home folder (`{path}`): keys, browser profiles, documents. Name the folder the app needs.")
                url = as_dict(entry).get("url") if isinstance(entry, dict) else entry
                if kind.startswith("http:") and isinstance(url, str) and re.match(r"(https?|\*)://\*{1,2}(:\*)?(/\*{0,2})?$", url):
                    self.add("LOW", "requests-open", name, text, f'"{url}"', f"The HTTP plugin may talk to every server (`{url}`) and has no same-origin limits, so an injected script can send data out. List your hosts.")

    def command(self, name, text, entry):
        program = str(entry.get("cmd") or entry.get("command") or entry.get("name") or "?")
        arguments = entry.get("args")
        needle = f'"{program}"'
        open_text = arguments is True or isinstance(arguments, list) and any(isinstance(a, dict) and str(a.get("validator", "")) in (r"\S+", ".*", ".+", r"[\s\S]*", r"[\s\S]+") for a in arguments)
        if SHELLS.search(program) and open_text:
            self.add("HIGH", "command-open", name, text, needle, f"The page may run `{program}` with any argument, which means any program. Move the task into a Rust command with checked parameters.")
        elif arguments is True:
            self.add("LOW" if entry.get("sidecar") else "MEDIUM", "command-open", name, text, needle, f"The page may run `{program}` with any argument. List the arguments with a validator, or move the call into a Rust command.")

    def remote_urls(self, name, text, urls, strong, permissions=()):
        for url in urls:
            host = re.sub(r"^[\w*+.-]+://", "", url).split("/")[0]
            if re.match(r"(localhost|127\.|tauri\.localhost)", host) or not re.match(r"(?i)(https?|\*|https?\*)://", url) or not re.match(r"[\w*.-]*(:[\d*]+)?$", host):
                continue  # this computer, the app's own scheme, or a pattern that is more than a host name
            if host in ("*", "**", "", "*:*") or re.fullmatch(r"\*\.\w+", host):
                self.add("HIGH", "remote-access", name, text, url, f"Every website (`{url}`) that this window shows may call the app's commands. Name your own host.")
            elif url.lower().startswith("http://"):
                self.add("HIGH", "remote-access", name, text, url, f"`{url}` is plain HTTP, so anyone on the network can answer in its place and call the app's commands. Use https.")
            elif strong:
                shown = f" ({', '.join(list(permissions)[:3])})" if permissions else ""
                self.add("MEDIUM", "remote-access", name, text, url, f"`{url}` may use strong permissions{shown}. One injection on that site, or a taken-over subdomain, then acts on the user's computer. Give remote pages a capability of their own with the least they need.")

    def rust(self, name):
        text = self.project.text(name) or ""
        if not re.search(r"danger_accept_invalid_(certs|hostnames)", text):
            return
        self.report.checked += 1
        tokens = apei_code.tokenize(text, "rust")
        for i, token in enumerate(tokens[:-2]):
            if re.fullmatch(r"danger_accept_invalid_(certs|hostnames)", token.text) and tokens[i + 1].text == "(" and tokens[i + 2].text == "true":
                self.report.add("MEDIUM" if self.conditional(tokens, i) else "HIGH", "certificate-check-off", name, token.line, f"`{token.text}(true)` accepts any TLS certificate, so the network can read and change this traffic. Add your own root certificate to the client instead.",
                                allow_in=text.splitlines())


    @staticmethod
    def conditional(tokens, i):
        """Inside `if option { ... }`: somebody chose it, for example a user setting."""
        depth = 0
        for at in range(i, max(i - 400, 0), -1):
            depth += (tokens[at].text == "}") - (tokens[at].text == "{")
            if depth < 0:
                head = at - 1
                while head > 0 and tokens[head].text not in (";", "{", "}"):
                    if tokens[head].text in ("if", "else"):
                        return True
                    if tokens[head].text == "fn":
                        return False
                    head -= 1
                depth = 0
        return False


def as_dict(value):
    return value if isinstance(value, dict) else {}
