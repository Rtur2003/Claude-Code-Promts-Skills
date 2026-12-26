"""Rules for the Apple side: Info.plist, privacy manifests, entitlements, Xcode project settings, Podfile."""

import plistlib
import re
from xml.parsers import expat

import apei_code
import apple_projects
from app_files import ReadError, read_pbxproj, targets_of

# https://developer.apple.com/support/upcoming-requirements/, read on 24 December 2026
MINIMUM_IOS = 13
MINIMUM_SINCE = "9 September 2026"
# https://developer.apple.com/documentation/bundleresources/app-privacy-configuration/nsprivacyaccessedapitypes/nsprivacyaccessedapitype
REASONS = {
    "FileTimestamp": {"DDA9.1", "C617.1", "3B52.1", "0A2A.1"},
    "SystemBootTime": {"35F9.1", "8FFB.1", "3D61.1"},
    "DiskSpace": {"85F4.1", "E174.1", "7D9E.1", "B728.1"},
    "ActiveKeyboards": {"3EC4.1", "54BD.1"},
    "UserDefaults": {"CA92.1", "1C8F.1", "C56D.1", "AC6B.1"},
}
API_CATEGORY = {
    "UserDefaults": "UserDefaults", "NSUserDefaults": "UserDefaults", "AppStorage": "UserDefaults", "SceneStorage": None,
    "systemUptime": "SystemBootTime", "mach_absolute_time": "SystemBootTime",
    "volumeAvailableCapacityKey": "DiskSpace", "volumeAvailableCapacityForImportantUsageKey": "DiskSpace", "volumeTotalCapacityKey": "DiskSpace",
    "volumeAvailableCapacityForOpportunisticUsageKey": "DiskSpace", "systemFreeSize": "DiskSpace", "NSFileSystemFreeSize": "DiskSpace", "NSFileSystemSize": "DiskSpace",
    "statfs": "DiskSpace", "statvfs": "DiskSpace", "NSURLVolumeAvailableCapacityKey": "DiskSpace", "NSURLVolumeAvailableCapacityForImportantUsageKey": "DiskSpace",
    "contentModificationDateKey": "FileTimestamp", "creationDateKey": "FileTimestamp", "fileModificationDate": "FileTimestamp", "NSFileModificationDate": "FileTimestamp",
    "NSFileCreationDate": "FileTimestamp", "NSURLContentModificationDateKey": "FileTimestamp", "NSURLCreationDateKey": "FileTimestamp",
    "getattrlist": "FileTimestamp", "fgetattrlist": "FileTimestamp", "getattrlistbulk": "FileTimestamp",
    "activeInputModes": "ActiveKeyboards",
}
API_CATEGORY = {k: v for k, v in API_CATEGORY.items() if v}
# A call that ends the app when the text is missing: (name, following words that must be near, keys of which one is enough)
USAGE = [
    ("requestRecordPermission", "", ("NSMicrophoneUsageDescription",)),
    ("requestWhenInUseAuthorization", "", ("NSLocationWhenInUseUsageDescription",)),
    ("requestAlwaysAuthorization", "", ("NSLocationAlwaysAndWhenInUseUsageDescription",)),
    ("requestTrackingAuthorization", "", ("NSUserTrackingUsageDescription",)),
    ("requestFullAccessToEvents", "", ("NSCalendarsFullAccessUsageDescription",)),
    ("requestFullAccessToReminders", "", ("NSRemindersFullAccessUsageDescription",)),
    ("requestAccess", "video", ("NSCameraUsageDescription",)),
    ("requestAccess", "audio", ("NSMicrophoneUsageDescription",)),
    ("requestAccess", "contacts", ("NSContactsUsageDescription",)),
    ("requestAccessForMediaType", "AVMediaTypeVideo", ("NSCameraUsageDescription",)),
    ("requestAccessForMediaType", "AVMediaTypeAudio", ("NSMicrophoneUsageDescription",)),
    ("PHPhotoLibrary", "requestAuthorization", ("NSPhotoLibraryUsageDescription", "NSPhotoLibraryAddUsageDescription")),
    ("UIImageWriteToSavedPhotosAlbum", "", ("NSPhotoLibraryAddUsageDescription", "NSPhotoLibraryUsageDescription")),
    ("SFSpeechRecognizer", "requestAuthorization", ("NSSpeechRecognitionUsageDescription",)),
    ("CBCentralManager", "(", ("NSBluetoothAlwaysUsageDescription",)),
    ("CBPeripheralManager", "(", ("NSBluetoothAlwaysUsageDescription",)),
    ("deviceOwnerAuthenticationWithBiometrics", "", ("NSFaceIDUsageDescription",)),
    ("LAPolicyDeviceOwnerAuthenticationWithBiometrics", "", ("NSFaceIDUsageDescription",)),
]
WORDS = re.compile(r"\b(?:" + "|".join(sorted({*API_CATEGORY, *(u[0] for u in USAGE)}, key=len, reverse=True)) + r")\b")
# Packages that ask for the permission themselves
PACKAGES = {
    "camera": ("NSCameraUsageDescription",), "mobile_scanner": ("NSCameraUsageDescription",), "geolocator": ("NSLocationWhenInUseUsageDescription",),
    "local_auth": ("NSFaceIDUsageDescription",), "speech_to_text": ("NSSpeechRecognitionUsageDescription",),
    "react-native-vision-camera": ("NSCameraUsageDescription",), "@react-native-community/geolocation": ("NSLocationWhenInUseUsageDescription",),
    "react-native-ble-plx": ("NSBluetoothAlwaysUsageDescription",),
}
VAGUE = re.compile(r"(?i)^(todo|tbd|fixme|lorem|test|description|string|usage|reason|needed|required|camera|location|photos?|microphone|your usage.*|privacy - .*|message to user.*)[.!]?$")
GENERATORS = re.compile(r"(^|/)(project\.ya?ml|Project\.swift|BUILD(\.bazel)?|BUCK)$")


def load_plist(data):
    """A property list as a dict. plistlib refuses XML entities by itself."""
    try:
        value = plistlib.loads(data)
    except (plistlib.InvalidFileException, expat.ExpatError, ValueError, OverflowError, RecursionError, AttributeError, TypeError, KeyError, IndexError) as error:
        raise ReadError(f"not a readable property list ({type(error).__name__})") from None
    if not isinstance(value, dict):
        raise ReadError("not a dictionary")
    return value


def key_line(text, key, start=0):
    at = text.find(f"<key>{key}</key>", start)
    return text.count("\n", 0, at) + 1 if at >= 0 else 0


class Project:
    def __init__(self, folder, path):
        self.folder, self.path = folder, path
        self.targets, self.text = [], ""
        self.plists, self.keys, self.generated = [], {}, False
        self.from_spec = self.complete = False  # read from project.yml or Project.swift; that file holds the whole Info.plist
        self.reasons, self.manifests, self.apis, self.usage = {}, [], {}, []

    def apps(self):
        return [t for t in self.targets if t.kind == "app" and any(for_ios(s) for _, s, _ in t.configurations)]


def for_ios(settings):
    root, platforms = str(settings.get("SDKROOT", "")), str(settings.get("SUPPORTED_PLATFORMS", ""))
    if platforms:
        return "iphoneos" in platforms
    return "iphone" in root or root in ("", "auto") and "IPHONEOS_DEPLOYMENT_TARGET" in settings


class Apple:
    def __init__(self, files, report):
        self.files, self.report = files, report
        self.projects = []
        self.listed = set()  # files that INFOPLIST_FILE of an app names; not all are called Info.plist

    def run(self):
        names = [n for n in self.files.names if not re.search(r"(^|/)(Pods|Carthage|\.build|SourcePackages|DerivedData)/", n)]
        for path in names:
            if path.endswith(".xcodeproj/project.pbxproj") and not apei_code.TEST_PATH.search(path):
                self.open_project(path)
        for more in (apple_projects.spec_projects(self.files, names, self.report, Project), None):
            more = apple_projects.loose_projects(self.files, names, self.report, self.projects, Project) if more is None else more
            self.projects += more
            self.report.checked += len(more)
            if more and more[0].path.endswith((".yml", ".yaml", ".swift")):
                self.report.note(f"No Xcode project is in the repository. Targets and settings were read from {', '.join(p.path for p in more[:3])}; what a template or a build script adds is not visible.")
        self.projects.sort(key=lambda p: -len(p.folder))
        for path in names:
            name = path.rsplit("/", 1)[-1]
            if path in self.listed or name.endswith("Info.plist") or name.endswith("-Info.plist") or name.endswith(".xcprivacy") or name.endswith(".entitlements"):
                self.property_list(path, name)
            elif name == "Podfile":
                self.podfile(path)
            elif name in ("apple-app-site-association", "apple-app-site-association.json"):
                self.site_association(path)
            elif name.endswith((".swift", ".m", ".mm")) and not apei_code.TEST_PATH.search(path):
                self.source(path)
            elif name.endswith(".xcconfig"):
                project = self.owner(path)
                for match in re.finditer(r"(?m)^[ \t]*INFOPLIST_KEY_(\w+)\s*=\s*(.*)$", self.files.text(path) or "") if project else ():
                    project.keys.setdefault(match.group(1), match.group(2))
        for project in self.projects:
            self.settings(project)
            self.missing_text(project)
            self.required_reasons(project)
            self.localized(project)

    def owner(self, path):
        return next((p for p in self.projects if not p.folder or path.startswith(p.folder + "/")), None)

    def open_project(self, path):
        text = self.files.text(path) or ""
        folder = path.rsplit("/", 2)[0] if path.count("/") >= 2 else ""
        project = Project(folder, path)
        try:
            project.targets = targets_of(read_pbxproj(text))
        except ReadError as error:
            return self.report.skip(path, str(error))
        project.text = text
        project.generated = any(GENERATORS.search(n) and (not folder or n.startswith(folder)) for n in self.files.names)
        for target in project.targets:
            for _, settings, _ in target.configurations:
                if target.kind == "app" and "INFOPLIST_FILE" in settings:
                    self.listed.add(self.files.join(folder, re.sub(r"^\$[({](SRCROOT|PROJECT_DIR)[)}]/", "", str(settings["INFOPLIST_FILE"]))))
                for key, value in settings.items():
                    if key.startswith("INFOPLIST_KEY_"):
                        project.keys.setdefault(key[14:], value)
        self.projects.append(project)
        self.report.checked += 1

    # --- property lists --------------------------------------------------------------------------------------

    def property_list(self, path, name):
        try:
            data = (self.files.root / path).read_bytes()
        except OSError:
            return self.report.skip(path, "unreadable")
        if b"{{" in data[:3000] or b"<%" in data[:3000]:
            return self.report.skip(path, "a template; check the generated file", incomplete=False)
        try:
            value = load_plist(data)
        except ReadError as error:
            if b"\n#" in data or b"/*" in data[:200]:
                return None
            return self.report.skip(path, str(error))
        text = data.decode("utf-8", "replace") if not data.startswith(b"bplist") else ""
        project = self.owner(path)
        self.report.checked += 1
        if name.endswith(".xcprivacy"):
            return self.privacy_manifest(path, value, text, project)
        if name.endswith(".entitlements"):
            return self.entitlements(path, value, text)
        if project:
            project.plists.append((path, value, text))
            project.keys.update(value)
        if value.get("CFBundlePackageType") in ("FMWK", "BNDL", "XPC!") or re.search(r"(?i)test|mac(os)?\b|osx", path):
            return None
        return self.info(path, value, text)

    def info(self, path, value, text):
        lines = text.splitlines()
        add = lambda severity, rule, key, message: self.report.add(severity, rule, path, key_line(text, key), message, allow_in=lines)  # noqa: E731
        ats = value.get("NSAppTransportSecurity")
        if isinstance(ats, dict):
            narrower = {"NSAllowsArbitraryLoadsInWebContent", "NSAllowsArbitraryLoadsForMedia", "NSAllowsLocalNetworking"} & set(ats)
            if ats.get("NSAllowsArbitraryLoads") is True and not narrower:
                add("MEDIUM", "cleartext-traffic", "NSAllowsArbitraryLoads", "App Transport Security is off for every host, so the app accepts plain HTTP and weak TLS. App Review asks for a reason. "
                    "Remove the key, or name single hosts under NSExceptionDomains.")
            domains = ats.get("NSExceptionDomains")
            for domain, rule in (domains.items() if isinstance(domains, dict) else ()):
                if isinstance(rule, dict) and rule.get("NSExceptionAllowsInsecureHTTPLoads") is True and not re.search(r"(?i)^(localhost|127\.|10\.|192\.168\.)|\.(local|localhost|test)$", domain):
                    self.report.add("LOW", "cleartext-traffic", path, key_line(text, domain), f"Plain HTTP is allowed to {domain}. Remove the exception when the server has HTTPS.", allow_in=lines)
        for key, words in value.items():
            if key.endswith("UsageDescription") and isinstance(words, str) and not words.startswith("$(") and not re.match(r"NS(\w+Folder|FileProvider|\w+Volumes|SystemAdministration)", key):
                plain = re.sub(r"\$\(\w+\)", "", words).strip()
                if not plain:
                    add("MEDIUM", "usage-text-empty", key, f"{key} is empty. Write what the app does with the data, or delete the key when nothing uses it.")
                elif VAGUE.match(plain):
                    add("MEDIUM", "usage-text-vague", key, f"{key} says \"{plain}\". App Review rejects texts that do not name the use. Say what the user gets from it.")

    def entitlements(self, path, value, text):
        lines = text.splitlines()
        if value.get("get-task-allow") is True and not re.search(r"(?i)debug|dev", path):
            self.report.add("MEDIUM", "debuggable-release", path, key_line(text, "get-task-allow"), "`get-task-allow` lets a debugger attach. Xcode adds it to debug builds by itself; a store upload with it is refused.", allow_in=lines)
        domains = value.get("com.apple.developer.associated-domains")
        for item in domains if isinstance(domains, list) else ():
            kind, _, host = str(item).partition(":")
            if "?mode=" in host and not re.search(r"(?i)debug|dev", path):
                line = text.count("\n", 0, text.find(item)) + 1 if item in text else 0
                self.report.add("MEDIUM", "link-not-verified", path, line, f"`{item}`: the mode suffix works only for development-signed builds, so the link does not open the App Store version. Add the plain domain too.", allow_in=lines)
            elif kind == "applinks" and "$" not in host:
                self.files.link_hosts.add(host.split("?")[0])

    def privacy_manifest(self, path, value, text, project):
        lines = text.splitlines()
        if project:
            project.manifests.append(path)
        kinds = value.get("NSPrivacyAccessedAPITypes")
        for item in kinds if isinstance(kinds, list) else ():
            category = str(item.get("NSPrivacyAccessedAPIType", "") if isinstance(item, dict) else "").replace("NSPrivacyAccessedAPICategory", "")
            reasons = item.get("NSPrivacyAccessedAPITypeReasons") if isinstance(item, dict) else None
            reasons = [str(r) for r in reasons] if isinstance(reasons, list) else []
            line = text.count("\n", 0, text.find("Category" + category)) + 1 if category and "Category" + category in text else 0
            if category not in REASONS:
                self.report.add("HIGH", "privacy-reason-invalid", path, line, f"`{category or 'missing'}` is no category that Apple lists ({', '.join(sorted(REASONS))}).", allow_in=lines)
                continue
            if project:
                project.reasons.setdefault(category, set()).update(reasons)
            unknown = [r for r in reasons if r not in REASONS[category]]
            if not reasons or unknown:
                self.report.add("HIGH", "privacy-reason-invalid", path, line, f"{category}: " + (f"`{', '.join(unknown)}` is not among the reasons Apple lists for it" if unknown else "no reason is given")
                                + f" (known on 24 December 2026: {', '.join(sorted(REASONS[category]))}).", allow_in=lines)

    # --- source code -------------------------------------------------------------------------------------------

    def source(self, path):
        project = self.owner(path)
        if not project:
            return
        text = self.files.text(path) or ""
        if not WORDS.search(text):
            return
        tokens = apei_code.tokenize(text, "swift" if path.endswith(".swift") else "cpp")
        macs = mac_only(text)
        for index, token in enumerate(tokens):
            if token.kind != "name" or token.line in macs:
                continue
            word = token.text
            if word in API_CATEGORY and not (index and tokens[index - 1].text in ("class", "struct", "enum", "protocol", "extension", "func", "var", "let", "import")):
                found = project.apis.setdefault(API_CATEGORY[word], [])
                found.append((path, token.line, word))
            for name, near, keys in USAGE:
                if word == name and (index == 0 or tokens[index - 1].text != "func"):
                    after = tokens[index + 1:index + 9]
                    if near == "(" and (not after or after[0].text != "("):
                        continue
                    if near and near != "(" and not any(near == t.text for t in after):
                        continue
                    project.usage.append((path, token.line, name, keys))

    # --- whole project -----------------------------------------------------------------------------------------

    def settings(self, project):
        lines = project.text.splitlines()
        for target in project.apps():
            for name, value in target.values("IPHONEOS_DEPLOYMENT_TARGET"):
                if re.match(r"\d+", value) and int(value.split(".")[0]) < MINIMUM_IOS:
                    line = next((n for n, text in enumerate(lines, 1) if "IPHONEOS_DEPLOYMENT_TARGET" in text and value in text), 0)
                    self.report.add("HIGH", "ios-target-too-low", project.path, line, f"Target `{target.name}` ({name}) has the deployment target iOS {value}. App Store Connect refuses uploads below iOS {MINIMUM_IOS} "
                                    f"since {MINIMUM_SINCE}.", allow_in=lines)
                    break
        app_plists = [p for p in project.plists if p[1].get("CFBundlePackageType") in ("APPL", "$(PRODUCT_BUNDLE_PACKAGE_TYPE)") and "NSExtension" not in p[1]]
        if project.apps() and "ITSAppUsesNonExemptEncryption" not in project.keys:
            place = app_plists[0][0] if app_plists else project.path
            self.report.add("LOW", "export-compliance", place, 0, "`ITSAppUsesNonExemptEncryption` is not set, so App Store Connect asks the encryption questions again for every upload and the build waits in TestFlight. "
                            "Set it to false when the app only uses HTTPS and the system's own encryption.")

    def missing_text(self, project):
        if not project.apps() or (project.generated or project.from_spec) and not project.plists and not project.complete:
            return
        seen = set()
        for path, line, name, keys in project.usage:
            if keys in seen or any(project.keys.get(k) for k in keys):
                continue
            seen.add(keys)
            severity = "MEDIUM" if keys == ("NSFaceIDUsageDescription",) else "HIGH"
            effect = "and Face ID does not work without it" if severity == "MEDIUM" else "and iOS ends the app at this call without it"
            self.report.add(severity, "usage-text-missing", path, line, f"`{name}` needs {' or '.join(keys)}. No Info.plist or build setting of this project has it, {effect}.",
                            allow_in=self.files.lines(path))
        own = self.files.packages_of(project.folder)
        for package, keys in PACKAGES.items():
            if package in own and keys not in seen and not any(project.keys.get(k) for k in keys):
                plist = next((p for p in project.plists if "NSExtension" not in p[1] and not p[0].endswith("AppFrameworkInfo.plist")), None)
                if plist:
                    self.report.add("MEDIUM", "usage-text-missing", plist[0], 0, f"The package `{package}` asks for this permission, but {keys[0]} is missing, so iOS ends the app when the feature is used.")

    def required_reasons(self, project):
        if not project.apps():
            return
        in_target = any(m.rsplit("/", 1)[-1] in project.text for m in project.manifests) or "FileSystemSynchronizedRootGroup" in project.text or project.from_spec
        for category, places in sorted(project.apis.items()):
            if category in project.reasons:
                continue
            path, line, word = places[0]
            more = f" and {len(places) - 1} more place(s)" if len(places) > 1 else ""
            has = "PrivacyInfo.xcprivacy does not declare it" if project.manifests else "the project has no PrivacyInfo.xcprivacy"
            self.report.add("HIGH", "privacy-reason-missing", path, line, f"`{word}`{more}: a required reason API (NSPrivacyAccessedAPICategory{category}), but {has}. Apple's rule since 1 May 2024: "
                            f"uploads without it are not accepted. Declare the category with the reason that is true for this app: {', '.join(sorted(REASONS[category]))}.", allow_in=self.files.lines(path))
        if project.manifests and not in_target and not project.generated:
            self.report.add("MEDIUM", "privacy-manifest-not-in-target", project.manifests[0], 0, f"{project.path} does not mention this file, so it is not copied into the app. Add it to the app target.")

    def localized(self, project):
        languages = {m.group(1) for n in self.files.names if (not project.folder or n.startswith(project.folder + "/")) and "/Pods/" not in n and (m := re.search(r"([\w-]+)\.lproj/", n))} - {"Base"}
        texts = [k for k in project.keys if k.endswith("UsageDescription")]
        if len(languages) > 1 and texts and project.apps() and not any(n.rsplit("/", 1)[-1] in ("InfoPlist.strings", "InfoPlist.xcstrings") for n in self.files.names):
            plist = next((p for p in project.plists if any(k in p[1] for k in texts)), (project.path, {}, ""))
            self.report.add("LOW", "usage-text-not-localized", plist[0], key_line(plist[2], texts[0]), f"The app has {len(languages)} languages, but the {len(texts)} permission text(s) exist in one. Add InfoPlist.strings per language, or InfoPlist.xcstrings.")

    def podfile(self, path):
        text = self.files.text(path) or ""
        self.report.checked += 1
        match = re.search(r"(?m)^[ \t]*platform\s+:ios\s*,\s*['\"](\d+)(?:\.\d+)?['\"]", text)
        if match and int(match.group(1)) < MINIMUM_IOS:
            self.report.add("MEDIUM", "ios-target-too-low", path, text.count("\n", 0, match.start(1)) + 1, f"The pods are built for iOS {match.group(1)}. App Store Connect refuses apps below iOS {MINIMUM_IOS} since {MINIMUM_SINCE}; raise both.",
                            allow_in=text.splitlines())

    def site_association(self, path):
        import json
        text = self.files.text(path) or ""
        if apei_code.TEST_PATH.search(path) or "{{" in text or "<%" in text:
            return
        self.report.checked += 1
        try:
            details = json.loads(text).get("applinks", {}).get("details", [])
        except (ValueError, AttributeError, RecursionError):
            return self.report.add("HIGH", "link-file-invalid", path, 0, "This file is not valid JSON, so iOS opens no universal link.")
        found = [i for d in details if isinstance(d, dict) for i in ([d.get("appID")] if d.get("appID") else d.get("appIDs") or [])] if isinstance(details, list) else []
        for item in found:
            if not re.match(r"[A-Z0-9]{10}\.[\w.*-]+$", str(item)) and "$" not in str(item):
                self.report.add("HIGH", "link-file-invalid", path, 0, f"`{item}` is no app ID. It has to be the ten-character team or app ID prefix, a dot, and the bundle ID.")
        return None


def mac_only(text):
    """Lines inside `#if os(macOS)` or `#if TARGET_OS_OSX` blocks: Apple asks for reasons on the other platforms only."""
    result, stack = set(), []
    for number, line in enumerate(text.splitlines(), 1):
        if match := re.match(r"\s*#\s*(if|ifdef|ifndef|elseif|elif|else|endif)\b(.*)", line):
            word, rest = match.groups()
            mac = bool(re.fullmatch(r"\s*(os\(macOS\)|TARGET_OS_OSX|canImport\(AppKit\))\s*(//.*)?", rest))
            if word in ("if", "ifdef", "ifndef"):
                stack.append(mac and word != "ifndef")
            elif stack and word == "endif":
                stack.pop()
            elif stack:
                stack[-1] = mac and word != "else"
        elif any(stack):
            result.add(number)
    return result
