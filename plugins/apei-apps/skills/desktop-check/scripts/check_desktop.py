#!/usr/bin/env python3
"""Checks an Electron or Tauri project for settings that turn a web bug into control of the computer.

    check_desktop.py                      the whole project
    check_desktop.py apps/desktop         one folder
    check_desktop.py --base main          only findings on lines this branch added; the mode for CI
    check_desktop.py --electron-latest 46 the newest stable Electron major, when it is newer than the list in this script

It reads files only: no build, no network, nothing of the project is executed. Standard library only.
Exit code: 0 = no HIGH finding, 1 = HIGH finding (--strict: MEDIUM too), 2 = something could not be checked.
"""

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import apei_code  # noqa: E402
import apei_report  # noqa: E402
import apei_yaml  # noqa: E402
from electron_rules import ElectronFile, find_line  # noqa: E402
from shipping_rules import Shipping  # noqa: E402
from tauri_rules import Tauri  # noqa: E402

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

# The three newest stable majors get fixes: https://github.com/electron/electron/blob/main/docs/tutorial/electron-timelines.md
# Newest stable tag on https://github.com/electron/electron/tags on this day: v45.0.0
ELECTRON_LATEST = 45
FACTS_FROM = datetime.date(2026, 12, 24)
RELEASE_DAYS = 56  # one major every eight weeks
SCRIPTS = (".js", ".cjs", ".mjs", ".ts", ".cts", ".mts", ".jsx", ".tsx", ".vue", ".svelte")
SKIP = re.compile(r"(^|/)(node_modules|vendor|third_party|dist|out|build/(static|assets)|\.yarn)/|\.min\.js$|\.d\.ts$")
BUILDER = re.compile(r"(^|/)electron-builder(\.[\w.-]+)?\.(ya?ml|json|json5)$|(^|/)(app-update|dev-app-update)\.yml$")


class JsonError(ValueError):
    pass


def read_json(text):
    """JSON, also with comments and trailing commas, which both ecosystems accept in places."""
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        pass
    parts = re.split(r'("(?:[^"\\\n]|\\.)*")', text.lstrip("\ufeff"))
    for index in range(0, len(parts), 2):
        parts[index] = re.sub(r"//[^\n]*|/\*.*?\*/", " ", parts[index], flags=re.S)
    try:
        return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(parts)))
    except (ValueError, RecursionError) as error:
        raise JsonError(str(error)) from None


class Desktop:
    def __init__(self, root, names, report, latest):
        self.root, self.names, self.report, self.latest = root, names, report, latest
        self.electron, self.files, self.major, self.declared = [], [], None, set()
        self.shipping = Shipping(self)

    def text(self, name):
        return apei_report.read_text(self.root / name, 3_000_000)

    def run(self):
        for name in self.names:
            if name.rsplit("/", 1)[-1] == "package.json":
                self.package(name)
        if self.electron:
            self.scripts()
        for name in self.names:
            if BUILDER.search(name):
                self.builder_file(name)
        tauri = Tauri(self)
        tauri.run()
        self.shipping.project(bool(self.electron), tauri.found)

    # --- package.json and the packager ---------------------------------------------------------------------------

    def package(self, name):
        text = self.text(name) or ""
        if "electron" not in text:
            return
        try:
            data = json.loads(text)
        except (ValueError, RecursionError) as error:
            return self.report.skip(name, f"not readable JSON ({error})")
        if not isinstance(data, dict):
            return
        declared = {}
        for group in ("dependencies", "devDependencies"):
            if isinstance(data.get(group), dict):
                declared.update(data[group])
        folder = name.rsplit("/", 1)[0] if "/" in name else ""
        if "electron" in declared or "electron-updater" in declared:
            self.declared |= set(declared)
        if isinstance(data.get("build"), dict) and {"electron-builder", "electron"} & set(declared):
            self.builder(name, text, data["build"])
        if "electron" not in declared:
            return
        self.electron.append(folder)
        self.report.checked += 1
        version = self.locked(folder) or str(declared["electron"])
        match = re.search(r"\d+", version) if re.match(r"[~^>=v ]*\d+", version) else None
        if not match:
            return self.report.note(f"{name}: the Electron version `{version}` names no number, so its support was not checked.")
        major = int(match.group())
        self.major = max(self.major or 0, major)
        behind, line = self.latest - major, find_line(text, '"electron"')
        oldest = self.latest - 2
        if major < oldest:
            self.report.add("HIGH" if behind > 6 else "MEDIUM", "electron-unsupported", name, line,
                            f"Electron {major} gets no security fixes: only {oldest} to {self.latest} did on {FACTS_FROM:%d %B %Y}. Its Chromium and Node.js have public, unpatched holes. "
                            "Update one major at a time and read the breaking changes of each.")

    def locked(self, folder):
        """The installed version from a lockfile next to the package or at the root."""
        for place in dict.fromkeys((folder, "")):
            prefix = place + "/" if place else ""
            if prefix + "package-lock.json" in self.names:
                found = re.search(r'"(?:node_modules/)?electron": \{\s*"version": "([\d.]+[^"]*)"', self.text(prefix + "package-lock.json") or "")
            elif prefix + "yarn.lock" in self.names:
                found = re.search(r'(?m)^"?electron@[^\n]*:\n\s+version:? "?([\d.]+[^"\n]*)', self.text(prefix + "yarn.lock") or "")
            elif prefix + "pnpm-lock.yaml" in self.names:
                found = re.search(r"(?m)^[ \t]+'?/?electron@([\d.]+[\w.-]*)", self.text(prefix + "pnpm-lock.yaml") or "")
            else:
                continue
            if found:
                return found.group(1)
        return None

    def builder_file(self, name):
        text = self.text(name) or ""
        try:
            data = apei_yaml.load(text) if name.endswith((".yml", ".yaml")) else read_json(text)
        except (apei_yaml.YamlError, JsonError) as error:
            return self.report.skip(name, str(error))
        if isinstance(data, dict):
            self.report.checked += 1
            self.builder(name, text, {"publish": data} if "update.yml" in name else data)
        return None

    def builder(self, name, text, build):
        lines = text.splitlines()
        if "update.yml" not in name:
            self.shipping.builder(name, text, build, self.declared)
        fuses = build.get("electronFuses")
        for fuse, value in fuses.items() if isinstance(fuses, dict) else ():
            self.shipping.fuse(name, text, str(fuse), str(value).lower())
        publish = build.get("publish")
        for item in publish if isinstance(publish, list) else [publish]:
            url = item.get("url") if isinstance(item, dict) else None
            if isinstance(url, str) and is_plain_http(url):
                self.report.add("HIGH", "update-over-http", name, find_line(text, url), "Updates are fetched over plain HTTP. Someone on the same network can hold back a fix or offer another file. Use https.", allow_in=lines)
        windows, mac = build.get("win"), build.get("mac")
        sign = windows.get("signtoolOptions") if isinstance(windows, dict) else None
        if isinstance(windows, dict) and False in (windows.get("verifyUpdateCodeSignature"), sign.get("verifyUpdateCodeSignature") if isinstance(sign, dict) else None):
            self.report.add("HIGH", "update-unsigned", name, find_line(text, "verifyUpdateCodeSignature"), "The Windows updater installs whatever the update server sends, without looking at the signature. Whoever gets that server gets "
                            "every installation. Remove the line and sign the builds.", allow_in=lines)
        if isinstance(mac, dict) and "identity" in mac and mac["identity"] is None:
            self.report.add("MEDIUM", "update-unsigned", name, find_line(text, "identity"), "`identity: null` leaves the macOS app unsigned: Gatekeeper blocks it on other computers, and automatic updates do not work.", allow_in=lines)

    # --- JavaScript and TypeScript -------------------------------------------------------------------------------

    def scripts(self):
        folders = [f + "/" if f else "" for f in self.electron]
        csp = guard = remote = handlers = unchecked = windows = 0
        first_handler = first_window = None
        own = [n for n in self.names if any(n.startswith(f) for f in folders) or "electron" in n.lower() or "desktop" in n.lower()]
        for name in own:
            if SKIP.search(name) or apei_code.TEST_PATH.search(name) or not name.endswith((*SCRIPTS, ".html")):
                continue
            text = self.text(name)
            if text is None:
                continue
            csp += "content-security-policy" in text.lower()
            if name.endswith(".html") or not re.search(r"electron|webPreferences|BrowserWindow|ipcMain|openExternal", text) or apei_code.is_generated("", text):
                continue
            try:
                script = ElectronFile(name, text, self.report, self.major)
            except RecursionError:
                self.report.skip(name, "nested too deeply")
                continue
            self.report.checked += 1
            script.run()
            guard += script.guards_navigation
            remote += script.loads_remote
            handlers += script.handlers
            unchecked += script.unchecked
            windows += script.windows
            first_handler = first_handler or script.first_unchecked and (name, script.first_unchecked)
            first_window = first_window or script.first_window and (name, script.first_window)
        if first_handler:
            self.report.add("MEDIUM" if remote else "LOW", "ipc-sender", *first_handler, f"{unchecked} of {handlers} IPC handlers do not look at the sender. Every frame of the app can call them, a frame with foreign content too. "
                            "Compare `event.senderFrame.url` with your own origin, first in handlers that write files, run programs, or return secrets.")
        if first_window and not guard:
            self.report.add("MEDIUM" if remote else "LOW", "navigation-open", *first_window, "Nothing limits where a window can go: no `will-navigate` listener and no `setWindowOpenHandler`. A link in user content then opens a foreign page "
                            "inside the app, with your preload script.")
        if first_window and not csp:
            self.report.add("LOW", "no-csp", *first_window, "No Content Security Policy was found in the HTML files or headers. It is the second wall when an injection gets through.")


def is_plain_http(url):
    return bool(re.match(r"(?i)http://(?!localhost|127\.|\[::1\]|0\.0\.0\.0|10\.|192\.168\.|[\w.-]+\.(?:local|test|internal|lan)\b)", url))


def main():
    parser = argparse.ArgumentParser(description="Check an Electron or Tauri project for dangerous settings. Reads files only.")
    parser.add_argument("paths", nargs="*", default=["."], help="project folders (default: this folder)")
    parser.add_argument("--base", metavar="REF", help="report only findings on lines added since REF")
    parser.add_argument("--electron-latest", type=int, metavar="N", default=ELECTRON_LATEST, help=f"newest stable Electron major (default: {ELECTRON_LATEST}, from {FACTS_FROM:%d %B %Y})")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("desktop-check")
    folders = [Path(p) for p in args.paths]
    for root in folders:
        if not root.is_dir():
            report.skip(root, "no such folder")
            continue
        part = apei_report.Report("desktop-check")
        desktop = Desktop(root, apei_report.walk(root, args.exclude), part, args.electron_latest)
        desktop.run()
        if desktop.electron and args.electron_latest == ELECTRON_LATEST and (datetime.date.today() - FACTS_FROM).days > RELEASE_DAYS:
            part.note(f"The list of supported Electron versions is from {FACTS_FROM:%d %B %Y} and a major comes every eight weeks. Pass the current one with --electron-latest.")
        if args.base:
            added = apei_report.added_lines(root, args.base)
            if added is None:
                part.skip(root, f"git cannot compare with {args.base}")
            else:
                part.findings = [f for f in part.findings if f["line"] in added.get(f["path"], ()) or f["path"] in added and not f["line"]]
                part.allowed = [f for f in part.allowed if f["line"] in added.get(f["path"], ())]
        part.findings = list({(f["path"], f["line"], f["rule"], f["message"]): f for f in part.findings}.values())
        prefix = "" if len(folders) == 1 else root.as_posix() + "/"
        for name in ("findings", "allowed", "skipped"):
            for item in getattr(part, name):
                item["path"] = prefix + item["path"]
            getattr(report, name).extend(getattr(part, name))
        report.notes += part.notes
        report.checked += part.checked
        report.incomplete = report.incomplete or part.incomplete
    if not report.checked and not report.skipped:
        report.note("No package.json with Electron and no tauri.conf.json here.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
