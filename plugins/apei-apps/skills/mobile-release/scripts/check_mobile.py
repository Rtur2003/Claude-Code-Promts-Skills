#!/usr/bin/env python3
"""Checks a mobile project for what the stores refuse, what ends the app at run time, and what leaks data.

    check_mobile.py                        the whole project (Android, iOS, Flutter, Expo, React Native)
    check_mobile.py path/to/app            one folder
    check_mobile.py --base main            only findings on lines this branch added; also a lowered version code
    check_mobile.py --released v2.3.0      also compare version and build numbers with the last store release
    check_mobile.py app-release.aab        the native libraries inside a built .aab or .apk, for 16 KB pages

It reads files only: no build, no network, nothing of the project is executed. Standard library only.
Exit code: 0 = no HIGH finding, 1 = HIGH finding (--strict: MEDIUM too), 2 = something could not be checked.
"""

import argparse
import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
import apei_code  # noqa: E402
import apei_report  # noqa: E402
import android_rules  # noqa: E402
import apple_rules  # noqa: E402
import release_rules  # noqa: E402
from app_files import ReadError, load_alignment, read_gradle, read_pbxproj, targets_of  # noqa: E402

FACTS = "24 December 2026"
SOURCE = (".kt", ".java", ".swift", ".dart", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cs", ".cpp", ".m", ".mm", ".rs", ".py", ".cljs")
KEYSTORE_USE = re.compile(r"\bimport\s+androidx\.security\.crypto\.(EncryptedSharedPreferences|EncryptedFile|MasterKeys?)\b")
SECRET_KEY = re.compile(r"(?i)(secret|private.?key|service.?role|password|access.?token|auth.?token)$")


class Files:
    """The project's files, with a cache, because Android and iOS rules read some of them twice."""

    def __init__(self, root, names):
        self.root, self.names, self.cache = root, names, {}
        self.known, self.by_name = set(names), {}
        for name in names:
            self.by_name.setdefault(name.rsplit("/", 1)[-1], []).append(name)
        self.link_hosts, self.packages, self.package_names = set(), "", set()
        self.package_folders = {}  # {folder of a pubspec.yaml or package.json: names}
        self._keystore = None

    def text(self, name):
        if name not in self.known:
            return None
        if name not in self.cache:
            text = apei_report.read_text(self.root / name, 5_000_000)
            if name.endswith(SOURCE):
                return text  # read once or twice, and too many to keep
            self.cache[name] = text
        return self.cache[name]

    def lines(self, name):
        return (self.text(name) or "").splitlines()

    def packages_of(self, folder):
        """The packages of the nearest pubspec.yaml or package.json at or above a folder."""
        while True:
            if folder in self.package_folders or not folder:
                return self.package_folders.get(folder, set())
            folder = folder.rpartition("/")[0]

    def exists(self, name):
        return name in self.known or (self.root / name).is_file()

    def join(self, folder, name):
        return posixpath.normpath(f"{folder}/{name}" if folder else name)

    def scan(self, permissions):
        """One pass over the sources: names of permissions, and the first use of the Android key store."""
        self._keystore, self._words = (), set()
        words = re.compile(r"\b(" + "|".join(sorted(permissions)) + r")\b") if permissions else None
        for name in self.names:
            if not name.endswith(SOURCE):
                continue
            text = self.text(name) or ""
            if words:
                self._words |= set(words.findall(text))
            if not self._keystore and name.endswith((".kt", ".java")) and not apei_code.TEST_PATH.search(name) and (match := KEYSTORE_USE.search(text)):
                line = text.count("\n", 0, match.start()) + 1
                self._keystore = (f"{name}:{line}", match.group(1))

    @property
    def uses_keystore(self):
        if self._keystore is None:
            self.scan(android_rules.DANGEROUS)
        return self._keystore

    def permission_words(self, permissions):
        if self._keystore is None:
            self.scan(android_rules.DANGEROUS)
        # Flutter and React Native name them differently: Permission.camera, PERMISSIONS.ANDROID.CAMERA
        return self._words

    def flexible_pages(self, folder, gradle):
        texts = [gradle] + [self.text(n) or "" for n in self.names if n.startswith(folder) and n.endswith(("CMakeLists.txt", ".mk", ".cmake"))]
        return any("max-page-size" in t or "FLEXIBLE_PAGE_SIZES" in t for t in texts)


class CrossPlatform:
    """pubspec.yaml, package.json, and the Expo app.json."""

    def __init__(self, files, report):
        self.files, self.report = files, report

    def packages(self):
        for name in self.files.by_name.get("pubspec.yaml", []) + self.files.by_name.get("package.json", []):
            text = self.files.text(name) or ""
            if name.endswith(".json"):
                try:
                    data = json.loads(text)
                    found = {**(data.get("dependencies") or {})}
                except (ValueError, TypeError, AttributeError, RecursionError):
                    continue
            else:
                block = re.search(r"(?m)^dependencies:[^\n]*\n((?:[ \t#].*\n|\s*\n)*)", text + "\n")
                found = re.findall(r"(?m)^  ([\w]+):", block.group(1)) if block else []
            self.files.package_names |= set(found)
            self.files.package_folders[name.rpartition("/")[0]] = self.files.package_folders.get(name.rpartition("/")[0], set()) | set(found)
        self.files.packages = " ".join(sorted(self.files.package_names)).lower()

    def expo(self):
        for name in self.files.by_name.get("app.json", []) + self.files.by_name.get("app.config.json", []):
            text = self.files.text(name) or ""
            if '"expo"' not in text or apei_code.TEST_PATH.search(name):
                continue
            try:
                expo = json.loads(text)["expo"]
            except (ValueError, KeyError, TypeError, RecursionError) as error:
                self.report.skip(name, f"not readable JSON ({type(error).__name__})")
                continue
            self.report.checked += 1
            self.app_json(name, text, expo if isinstance(expo, dict) else {})
            folder = name.rpartition("/")[0]
            absent = [side for side in ("android", "ios") if not any(n.startswith(self.files.join(folder, side) + "/") for n in self.files.names)]
            if absent:
                self.report.note(f"{name}: `expo prebuild` makes the {' and '.join(absent)} project{'s' if len(absent) > 1 else ''} at build time, so {'they were' if len(absent) > 1 else 'it was'} not checked. Run `npx expo prebuild` in a copy and check the result before a release.")
        for name in self.files.by_name.get("app.config.js", []) + self.files.by_name.get("app.config.ts", []):
            self.report.note(f"{name} is a program, so its values were not checked. Run `npx expo config --json > app.config.json` and check that file.")

    def app_json(self, name, text, expo):
        def add(severity, rule, needle, message):
            at = text.find(needle)
            self.report.add(severity, rule, name, text.count("\n", 0, at) + 1 if at >= 0 else 0, message)
        android, ios = as_dict(expo.get("android")), as_dict(expo.get("ios"))
        for plugin in expo.get("plugins") or []:
            if isinstance(plugin, list) and len(plugin) > 1 and plugin[0] == "expo-build-properties":
                options = as_dict(plugin[1])
                built, apple = as_dict(options.get("android")), as_dict(options.get("ios"))
                target = built.get("targetSdkVersion")
                if isinstance(target, int) and target < android_rules.PLAY_TARGET["phone"]:
                    add("HIGH", "target-sdk-too-low", '"targetSdkVersion"', f"targetSdkVersion {target}: Google Play refuses new apps and updates below 36 since {android_rules.PLAY_SINCE}. "
                        "Remove the override; the Expo SDK sets a current value.")
                if built.get("usesCleartextTraffic") is True:
                    add("MEDIUM", "cleartext-traffic", '"usesCleartextTraffic"', "The app may send plain HTTP to any host, where everyone on the network can read and change it.")
                low = str(apple.get("deploymentTarget") or "13").split(".")[0]
                if low.isdigit() and int(low) < apple_rules.MINIMUM_IOS:
                    add("HIGH", "ios-target-too-low", '"deploymentTarget"', f"App Store Connect refuses uploads below iOS {apple_rules.MINIMUM_IOS} since {apple_rules.MINIMUM_SINCE}.")
        for block in android.get("intentFilters") or []:
            data = as_dict(block).get("data")
            hosts = [str(d.get("host")) for d in (data if isinstance(data, list) else [data]) if isinstance(d, dict) and d.get("scheme") == "https" and d.get("host")]
            if hosts and as_dict(block).get("autoVerify") is not True:
                add("MEDIUM", "link-not-verified", hosts[0], f"The filter for https://{hosts[0]} has no `\"autoVerify\": true`, so Android 12 and newer open these links in the browser and not in the app.")
        info = as_dict(ios.get("infoPlist"))
        if as_dict(info.get("NSAppTransportSecurity")).get("NSAllowsArbitraryLoads") is True:
            add("MEDIUM", "cleartext-traffic", '"NSAllowsArbitraryLoads"', "App Transport Security is off for every host. App Review asks for a reason. Name single hosts instead.")
        for key, words in info.items():
            if key.endswith("UsageDescription") and isinstance(words, str) and (not words.strip() or apple_rules.VAGUE.match(words.strip())):
                add("MEDIUM", "usage-text-vague", f'"{key}"', f"{key} does not say what the app does with the data. App Review rejects that.")
        for path, value in leaves(as_dict(expo.get("extra"))):
            if SECRET_KEY.search(path) and isinstance(value, str) and len(value) >= 12 and not android_rules.PLACEHOLDER.search(value):
                add("HIGH", "secret-in-app", f'"{path.rsplit(".", 1)[-1]}"', f"`extra.{path}` is copied into the app, where everyone can read it. Keep it on a server, and replace the value.")

    # --- versions ----------------------------------------------------------------------------------------------

    def numbers(self, read):
        """{(file, what): build number} from the files that `read` returns."""
        result = {}
        for name in self.files.names:
            short = name.rsplit("/", 1)[-1]
            if apei_code.TEST_PATH.search(name) or android_rules.SAMPLE.search(name):
                continue
            if short in ("build.gradle", "build.gradle.kts") and "versionCode" in (text := read(name) or ""):
                for s in read_gradle(text, name.endswith(".kts")):
                    if s.name == "versionCode" and len(s.numbers()) == 1 and not s.names() and s.path and "defaultConfig" in s.path[-1]:
                        result[name, "versionCode"] = s.numbers()[0], s.line
            elif short == "pubspec.yaml" and (match := re.search(r"(?m)^version:\s*[\w.-]+\+(\d+)", read(name) or "")):
                result[name, "build number"] = int(match.group(1)), line_of(read(name), match.start())
            elif short in ("app.json", "app.config.json") and '"expo"' in (text := read(name) or ""):
                try:
                    expo = json.loads(text)["expo"]
                except (ValueError, KeyError, TypeError, RecursionError):
                    continue
                for side, key in (("android", "versionCode"), ("ios", "buildNumber")):
                    value = as_dict(as_dict(expo).get(side)).get(key)
                    if str(value).isdigit():
                        result[name, key] = int(value), line_of(text, text.find(f'"{key}"'))
            elif short == "project.pbxproj":
                text = read(name) or ""
                try:
                    apps = [t for t in targets_of(read_pbxproj(text)) if t.kind == "app"]
                except ReadError:
                    continue
                values = [v for t in apps for _, v in t.values("CURRENT_PROJECT_VERSION") if v.isdigit()]
                if values:
                    result[name, "CURRENT_PROJECT_VERSION"] = max(map(int, values)), line_of(text, text.find("CURRENT_PROJECT_VERSION"))
        return result

    def compare(self, ref, released):
        """Compares with the merge base (only a lower number is wrong) or with a release (an equal one is wrong too)."""
        root = self.files.root
        start = apei_report.git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}") if released else apei_report.merge_base(root, ref)
        if not start:
            return self.report.skip(ref, "git does not know this ref")
        before, now = self.numbers(lambda n: apei_report.show(root, start.strip(), n)), self.numbers(self.files.text)
        for (name, what), (number, line) in sorted(now.items()):
            old = before.get((name, what), (None, 0))[0]
            if old is None:
                continue
            if number < old:
                self.report.add("HIGH", "version-not-raised", name, line, f"{what} went from {old} down to {number}. The stores refuse a build whose number is not higher than the last one.")
            elif released and number == old:
                self.report.add("HIGH", "version-not-raised", name, line, f"{what} is still {number}, as in {ref}. The stores refuse a second build with the same number.")
        if released and not now:
            self.report.note("No fixed version code or build number was found; it is probably set by the build server, so it was not compared.")


def as_dict(value):
    return value if isinstance(value, dict) else {}


def leaves(value, path=""):
    for key, item in value.items():
        here = f"{path}.{key}".lstrip(".")
        if isinstance(item, dict):
            yield from leaves(item, here)
        else:
            yield here, item


def line_of(text, at):
    return (text or "").count("\n", 0, max(at, 0)) + 1


def check_bundle(path, report):
    """The 64-bit Android libraries inside a built .apk or .aab: alignment of the segments and of the zip entry."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = [i for i in archive.infolist() if re.search(r"(^|/)lib/(arm64-v8a|x86_64)/[^/]+\.so$", i.filename)]
            for item in entries[:2000]:
                with archive.open(item) as handle:
                    align = load_alignment(handle.read(4096))
                if align is None:
                    report.skip(f"{path.name}!{item.filename}", "not a readable 64-bit library")
                    continue
                report.checked += 1
                if align < 0x4000:
                    report.add("HIGH", "page-size-16k", f"{path.name}!{item.filename}", 0, android_rules.page_size_message(align))
            if not entries:
                report.checked += 1
                report.note(f"{path.name} holds no 64-bit native library, so 16 KB pages are no question here.")
    except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as error:
        report.skip(path, f"not a readable archive ({type(error).__name__})")


def main():
    parser = argparse.ArgumentParser(description="Check an Android, iOS, Flutter, Expo, or React Native project before a store release. Reads files only.")
    parser.add_argument("paths", nargs="*", default=["."], help="project folder, or built .aab/.apk files (default: this folder)")
    parser.add_argument("--base", metavar="REF", help="report only findings on lines added since REF, and a version number that went down")
    parser.add_argument("--released", metavar="REF", help="tag of the last store release: the version code and build number have to be higher")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("mobile-release")
    folders = []
    for path in map(Path, args.paths):
        if path.suffix.lower() in (".apk", ".aab") and path.is_file():
            check_bundle(path, report)
        elif path.is_dir():
            folders.append(path)
        else:
            report.skip(path, "no such folder, .aab, or .apk file")
    for root in folders:
        files = Files(root, [n for n in apei_report.walk(root, args.exclude) if not re.search(r"(^|/)(node_modules|Pods|\.dart_tool)/", n)])
        mine = apei_report.Report("mobile-release")
        cross = CrossPlatform(files, mine)
        cross.packages()
        android, apple = android_rules.Android(files, mine), apple_rules.Apple(files, mine)
        android.run()
        apple.run()
        release_rules.Release(files, mine, android, apple).run()
        cross.expo()
        if files.link_hosts:
            shown = sorted(files.link_hosts)
            mine.note("Links to " + ", ".join(shown[:5]) + (f" and {len(shown) - 5} more" if len(shown) > 5 else "") + " open the app only if each host serves its "
                      "/.well-known file (assetlinks.json, apple-app-site-association) without a redirect. Not checked: that needs the network.")
        if args.base:
            added = apei_report.added_lines(root, args.base)
            if added is None:
                mine.skip(root, f"git cannot compare with {args.base}")
            else:
                mine.findings = [f for f in mine.findings if f["path"] in added and (not f["line"] or f["line"] in added[f["path"]])]
                mine.allowed = [f for f in mine.allowed if f["line"] in added.get(f["path"], ())]
                cross.compare(args.base, False)
        if args.released:
            cross.compare(args.released, True)
        merge(report, mine, "" if len(folders) == 1 else root.as_posix() + "/")
    if not report.checked and not report.skipped:
        report.note("No Android manifest, Gradle file, Xcode project, or Expo app.json here.")
    return report.finish(args)


def merge(report, part, prefix):
    for name in ("findings", "allowed", "skipped"):
        for item in getattr(part, name):
            item["path"] = prefix + item["path"]
        getattr(report, name).extend(getattr(part, name))
    report.notes += part.notes
    report.checked += part.checked
    report.incomplete = report.incomplete or part.incomplete


if __name__ == "__main__":
    apei_report.run(main)
