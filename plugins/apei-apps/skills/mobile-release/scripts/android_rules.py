"""Rules for the Android side: manifests, Gradle files, network and backup rules, native libraries, signing."""

import re
from pathlib import PurePosixPath

import apei_code
import apei_report
from app_files import ReadError, load_alignment, normal, read_catalog, read_gradle, read_xml

# https://developer.android.com/google/play/requirements/target-sdk and /guide/practices/page-sizes, read on 24 December 2026
PLAY_TARGET = {"phone": 36, "watch": 35, "car": 35, "tv": 34}
PLAY_SINCE = "31 August 2026"
PAGE_SIZE_DATE = "1 February 2027"
OTHER_SOURCE_SET = re.compile(r"(^|/)src/(?!main/)[^/]+/|(^|/)(benchmark|baselineprofile)[^/]*/", re.I)
SAMPLE = re.compile(r"(?i)(^|/)[\w.-]*(samples?|examples?|demos?|playground|templates?|catalog|appscan|testapp|test-app|fixtures?)[\w.-]*/")
BUILD_LOGIC = re.compile(r"(?i)(^|/)(build-logic|buildSrc|build-plugin|build-logic-[\w-]+|gradle|plugins?)/")
LOCAL_HOST = re.compile(r"(?i)^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|0\.0\.0\.0|\[?::1)|(^|\.)(local|localhost|test|example|invalid|internal|lan|home|onion|i2p|arpa|intranet|private|corp)$")
PLACEHOLDER = re.compile(r"(?i)^(\$|<|%|\{)|changeme|change_me|your[-_ ]?|example|placeholder|^x+$|^\*+$|^password$|^android$|^\.+$|^-+$|^dummy|^todo")
SECRET_NAMES = {"storepassword", "keypassword", "signingkeypassword", "keystorepassword", "releasestorepassword", "releasekeypassword"}
SENSITIVE = {
    "SEND_SMS", "RECEIVE_SMS", "READ_SMS", "RECEIVE_WAP_PUSH", "RECEIVE_MMS", "READ_CALL_LOG", "WRITE_CALL_LOG", "PROCESS_OUTGOING_CALLS",
    "ACCESS_BACKGROUND_LOCATION", "MANAGE_EXTERNAL_STORAGE", "READ_MEDIA_IMAGES", "READ_MEDIA_VIDEO",
}
DANGEROUS = SENSITIVE | {
    "CAMERA", "RECORD_AUDIO", "ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION", "READ_CONTACTS", "WRITE_CONTACTS", "GET_ACCOUNTS", "READ_CALENDAR",
    "WRITE_CALENDAR", "READ_PHONE_STATE", "READ_PHONE_NUMBERS", "CALL_PHONE", "ANSWER_PHONE_CALLS", "BODY_SENSORS", "ACTIVITY_RECOGNITION",
    "BLUETOOTH_SCAN", "BLUETOOTH_CONNECT", "BLUETOOTH_ADVERTISE", "NEARBY_WIFI_DEVICES", "READ_MEDIA_AUDIO",
}
# A cross-platform project may ask through a package, so a word like "camera" in the package list is enough to stay quiet.
CALLER_CHECK = re.compile(r"\b(callingPackage|getCallingPackage|getCallingUid|checkCallingPermission|checkCallingOrSelfPermission|enforceCallingPermission|enforceCallingOrSelfPermission|checkSignatures|sentFromPackage|getSentFromPackage)\b")
PACKAGE_HINT = {"CAMERA": "camera|scan|barcode|qr|webrtc|image.?picker|permission", "RECORD_AUDIO": "camera|audio|record|voice|speech|webrtc|sound|permission",
                "BLUETOOTH": "ble|bluetooth|permission|webrtc|headset", "LOCATION": "location|geo|map|gps|wifi|network|ble|permission",
                "CONTACTS": "contact|permission", "CALENDAR": "calendar|permission", "MEDIA": "image|photo|media|picker|gallery|video|permission|file",
                "STORAGE": "file|storage|permission|media"}


class Module:
    def __init__(self, folder, path, statements, lines):
        self.folder, self.path, self.statements, self.lines = folder, path, statements, lines
        self.is_app = any(s.name == "applicationId" for s in statements)
        for s in statements:
            applied = " ".join([s.name, *s.names(), *s.strings()]) if s.path[:1] == ("plugins",) or s.name == "apply" else ""
            if re.search(r"\bandroid[ .-]application\b|\bapp[ .]android\b|android\.application", applied) and "false" not in s.names():
                self.is_app = True

    def find(self, *names, inside=None):
        return [s for s in self.statements if s.name in names and not set(s.path) & {"lint", "testOptions"}
                and (inside is None or any(re.search(inside, p) for p in s.path))]


class Android:
    def __init__(self, files, report):
        self.files, self.report = files, report
        self.modules, self.versions, self.catalog, self.targets, self.permissions = [], {}, {}, {}, []
        self.agp = None
        self.unverified = []  # https filters without autoVerify

    # --- reading -------------------------------------------------------------------------------------------

    def run(self):
        for path in self.files.names:
            name = path.rsplit("/", 1)[-1]
            if name.endswith((".gradle", ".gradle.kts")) and not apei_code.TEST_PATH.search(path):
                self.gradle(path)
            elif name.endswith(".versions.toml"):
                self.catalog.update(read_catalog(self.files.text(path) or ""))
            elif name.endswith(".kt") and BUILD_LOGIC.search(path) or name.endswith(".properties"):
                for number, line in enumerate((self.files.text(path) or "").splitlines(), 1):
                    if match := re.match(r"\s*(?:(?:const|internal|private|public)\s+)*(?:val\s+)?[\"']?([\w.-]+)[\"']?\s*(?::\s*Int)?\s*=\s*(\d{2})\s*$", line):
                        self.versions.setdefault(normal(match.group(1).rsplit(".", 1)[-1]), set()).add(int(match.group(2)))
        for key, value in self.catalog.items():
            if re.fullmatch(r"\d{2}", value):
                self.versions.setdefault(key, set()).add(int(value))
        self.agp = self.plugin_version()
        for module in self.modules:
            if module.is_app:
                self.application(module)
            self.build(module)
        for path in self.files.names:
            if path.endswith("AndroidManifest.xml") and not apei_code.TEST_PATH.search(path) and not OTHER_SOURCE_SET.search(path):
                self.manifest(path)
        self.unused_permissions()
        self.native()
        self.signing()
        self.asset_links()
        self.own_links()

    def gradle(self, path):
        text = self.files.text(path)
        if text is None:
            return self.report.skip(path, "unreadable")
        statements = read_gradle(text, path.endswith(".kts"))
        self.report.checked += 1
        module = Module(path.rsplit("/", 1)[0] if "/" in path else "", path, statements, text.splitlines())
        self.modules.append(module)
        for s in statements:
            if len(s.numbers()) == 1 and not s.names() and len(s.value) <= 3 and 9 < s.numbers()[0] < 100:
                self.versions.setdefault(normal(s.name), set()).add(s.numbers()[0])

    def plugin_version(self):
        for key in ("agp", "androidgradleplugin", "androidgradle", "androidplugin", "gradleandroid", "androidbuildtools", "androidapplication"):
            if re.match(r"\d+\.\d+", self.catalog.get(key, "")):
                return version(self.catalog[key])
        for module in self.modules:
            text = "\n".join(module.lines)
            match = re.search(r"com\.android\.tools\.build:gradle:(\d+\.\d+(?:\.\d+)?)", text) \
                or re.search(r"com\.android\.(?:application|library)[\"']\)?\s*version\s*\(?[\"'](\d+\.\d+(?:\.\d+)?)", text)
            if match:
                return version(match.group(1))
        return None

    def resolve(self, statement):
        """The number behind a setting: written there, or defined once somewhere in the build."""
        if statement.numbers():
            return statement.numbers()[0]
        names = [n for n in statement.names() if n not in ("get", "toInt", "asProvider", "toInteger", "Integer", "parseInt", "Int", "int", "as", "release", "version", "requiredVersion")]
        words = names or [x for s in statement.strings() for x in [s]]
        if statement.strings() and statement.strings()[-1].isdigit():
            return int(statement.strings()[-1])
        if "flutter" in names:
            return None
        if statement.strings():
            words = [statement.strings()[-1]]
        for start in range(len(words)):
            found = self.versions.get(normal("".join(words[start:])), set())
            if len(found) == 1:
                return next(iter(found))
        return None

    # --- the application module ------------------------------------------------------------------------------

    def application(self, module):
        target, line, own = self.target_sdk(module)
        wanted = PLAY_TARGET[self.form_factor(module)]
        self.targets[module.folder] = target
        if target is None:
            uses_flutter = any("flutter" in s.names() for s in module.find("targetSdk", "targetSdkVersion"))
            return self.report.note(f"{module.path}: targetSdk not determined" + (" (it comes from the Flutter SDK; 3.50 sets 36)." if uses_flutter else "."))
        if target < wanted:
            sample = SAMPLE.search(module.path)
            self.report.add("MEDIUM" if sample else "HIGH", "target-sdk-too-low", own, line,
                            f"targetSdk {target}: Google Play refuses new apps and updates below {wanted} since {PLAY_SINCE}"
                            + (", and hides an app below 35 from new users on newer Android versions." if target < 35 and wanted == 36 else ".")
                            + " Raise it and work through the behavior changes of each version in between. Apps outside Play are not affected.", allow_in=self.files.lines(own))

    def target_sdk(self, module):
        """(value, line, file) for an application module, also when a convention plugin or a shared file sets it."""
        found = module.find("targetSdk", "targetSdkVersion") + [s for s in module.find("version") if s.path and "targetSdk" in s.path[-1]]
        for s in found:
            if not s.is_block and (value := self.resolve(s)):
                return value, s.line, module.path
        if any(not s.is_block for s in found):
            return None, 0, module.path
        shared = []
        for other in self.modules:
            if other is not module and not other.is_app:
                shared += [(self.resolve(s), s.line, other.path) for s in other.find("targetSdk", "targetSdkVersion") if not s.is_block and "ext" not in s.path]
        for path in self.files.names:
            if path.endswith(".kt") and BUILD_LOGIC.search(path):
                for s in read_gradle(self.files.text(path) or "", True) if "targetSdk" in (self.files.text(path) or "") else ():
                    if s.name == "targetSdk" and not set(s.path) & {"lint", "testOptions"} and not re.search(r"(?i)test|library|benchmark", path.rsplit("/", 1)[-1]):
                        shared.append((self.resolve(s), s.line, path))
        values = {s[0] for s in shared}
        if len(values) == 1 and None not in values:
            return shared[0]
        if not shared and self.agp and self.agp >= (9, 0):
            for s in module.find("compileSdk", "compileSdkVersion") + [s for s in module.find("version") if s.path and "compileSdk" in s.path[-1]]:
                if not s.is_block and (value := self.resolve(s)):
                    return value, s.line, module.path
        return None, 0, module.path

    def form_factor(self, module):
        for path in (f"{module.folder}/src/main/AndroidManifest.xml".lstrip("/"),):
            text = self.files.text(path) or ""
            if "android.hardware.type.watch" in text:
                return "watch"
            if "android.hardware.type.automotive" in text:
                return "car"
            if "android.intent.category.LEANBACK_LAUNCHER" in text and "android.intent.category.LAUNCHER" not in text:
                return "tv"
        return "phone"

    def build(self, module):
        lines = module.lines
        for s in module.find("debuggable", "isDebuggable", inside=r"(?i)\brelease\b"):
            if "true" in s.names():
                self.report.add("MEDIUM" if SAMPLE.search(module.path) else "HIGH", "debuggable-release", module.path, s.line, "The release build is debuggable: anyone with the phone in hand can attach a debugger and read "
                                "the app's data, and Google Play refuses the upload. Remove the line.", allow_in=lines)
        for s in module.statements:
            if normal(s.name) in SECRET_NAMES and any("signing" in p.lower() for p in s.path) and not any("debug" in p.lower() for p in s.path):
                value = s.strings()[0] if len(s.value) in (1, 3) and len(s.strings()) == 1 else ""
                if value and not PLACEHOLDER.search(value) and "$" not in value:
                    self.report.add("HIGH", "signing-secret", module.path, s.line, f"`{s.name}` of the release key is written into the build file, so everyone with the repository can read it. "
                                    "Read it from the environment or an ignored file, and change the password.", allow_in=lines)
            if s.name == "getDefaultProguardFile" or "getDefaultProguardFile" in s.names():
                if "proguard-android.txt" in s.strings() and self.agp and self.agp >= (9, 0):
                    self.report.add("MEDIUM", "proguard-default-removed", module.path, s.line, "Android Gradle Plugin 9 no longer accepts `proguard-android.txt`. Use `proguard-android-optimize.txt`, "
                                    "and test the release build, because R8 now optimizes too.", allow_in=lines)
            if module.path.endswith(("build.gradle", "build.gradle.kts")) and s.name in ("proguardFiles", "proguardFile", "consumerProguardFiles", "consumerProguardFile"):
                for name in s.strings():
                    if re.fullmatch(r"[\w./-]+\.(pro|txt|cfg)", name) and not name.startswith("proguard-android") and not self.files.exists(self.files.join(module.folder, name)) and not self.files.exists(name):
                        self.report.add("MEDIUM", "proguard-file-missing", module.path, s.line, f"`{name}` does not exist, so its keep rules are not applied and the shrunk release build "
                                        "can crash where the debug build works.", allow_in=lines)

    # --- manifests -------------------------------------------------------------------------------------------

    def manifest(self, path):
        text = self.files.text(path)
        try:
            root = read_xml(text or "")
        except (ReadError, IndexError) as error:
            return self.report.skip(path, str(error) or "empty")
        lines = text.splitlines()
        self.report.checked += 1
        add = lambda severity, rule, element, message: self.report.add(severity, rule, path, element.line, message, allow_in=lines)  # noqa: E731
        target = self.target_for(path)
        own_permissions = {e.get("name"): e for e in root.direct("permission") if e.get("name")}
        for element in root.direct("uses-permission", "uses-permission-sdk-23"):
            name = (element.get("name") or "").rsplit(".", 1)[-1]
            if name in DANGEROUS and element.attrs.get("tools:node") != "remove" and not (element.get("name") or "").startswith("${"):
                self.permissions.append((name, path, element.line, lines))
        for application in root.direct("application"):
            if application.get("debuggable") == "true":
                add("MEDIUM" if SAMPLE.search(path) else "HIGH", "debuggable-release", application, "`android:debuggable=\"true\"` in the main manifest also applies to the release build. Delete it; the debug build sets it by itself.")
            self.network(path, application, add)
            if self.is_app_manifest(path):
                self.backup(path, application, add)
            for component in application.direct("activity", "activity-alias", "service", "receiver", "provider"):
                self.component(component, add, target, own_permissions)

    def target_for(self, path):
        folder = str(PurePosixPath(path).parent)
        known = [(len(f), t) for f, t in self.targets.items() if (folder + "/").startswith(f + "/" if f else "")]
        return max(known)[1] if known else (max((t for t in self.targets.values() if t), default=None))

    def component(self, component, add, target, own):
        filters, exported = component.direct("intent-filter"), component.get("exported")
        name = (component.get("name") or "?").rsplit(".", 1)[-1]
        actions = {a.get("name") or "" for f in filters for a in f.direct("action")}
        categories = {c.get("name") or "" for f in filters for c in f.direct("category")}
        if component.attrs.get("tools:node") in ("remove", "removeAll") or component.get("enabled") == "false":
            return
        for f in filters:
            self.link_filter(f, add)
        if filters and exported is None and target and target >= 31 and "tools:node" not in component.attrs and "tools:replace" not in component.attrs:
            return add("HIGH", "exported-missing", component, f"`{name}` has an intent filter but no `android:exported`. With targetSdk 31 or higher the build fails, or the app does not install.")
        if exported != "true":
            return None
        permission = component.get("permission")
        if component.tag == "provider":
            permission = permission or component.get("readPermission") and component.get("writePermission")
        if permission:
            weak = own.get(permission)
            level = (weak.get("protectionLevel") or "normal") if weak else ""
            if weak and re.fullmatch(r"normal|dangerous|0x0|0x1|0|1", level):
                add("MEDIUM", "weak-permission", component, f"`{name}` is protected by `{permission}`, but that permission has protection level {level}, so any app can hold it. Use `signature`.")
            return None
        if component.tag == "provider":
            half = component.get("readPermission") or component.get("writePermission")
            source = self.source_of(name)
            if CALLER_CHECK.search(source):
                return None
            missing = "writing" if component.get("readPermission") else "reading"
            return add("HIGH" if source and not half else "MEDIUM", "exported-component", component, f"Every app on the phone can query the provider `{name}`" + (f": {missing} needs no permission." if half else ".")
                       + " Set `android:exported=\"false\"`, or add a permission and check the caller in the code.")
        if CALLER_CHECK.search(self.source_of(name)):
            return None
        if component.tag == "service" and not any(a.startswith(("android.", "com.google.", "androidx.", "com.android.")) for a in actions):
            return add("MEDIUM", "exported-component", component, f"Every app on the phone can start or bind the service `{name}`. Set `android:exported=\"false\"`, or protect it with a signature permission.")
        if component.tag == "receiver" and not any(a.startswith(("android.", "com.google.", "com.android.", "androidx.")) for a in actions):
            return add("MEDIUM", "exported-component", component, f"Every app on the phone can send broadcasts to `{name}`. Set `android:exported=\"false\"`, or protect it with a permission.")
        if component.tag.startswith("activity") and not filters:
            return add("LOW", "exported-component", component, f"`{name}` is exported without an intent filter: other apps can open it by name, past any screen that comes before it, such as a login. "
                       "Set it to false unless another app opens it.")
        return categories and None

    def source_of(self, name):
        """The source of a component, to see whether it checks its caller itself."""
        found = self.files.by_name.get(name + ".kt", []) + self.files.by_name.get(name + ".java", [])
        return "\n".join(self.files.text(f) or "" for f in found[:3])

    def link_filter(self, element, add):
        actions = {a.get("name") for a in element.direct("action")}
        categories = {c.get("name") for c in element.direct("category")}
        data = element.direct("data")
        schemes, hosts = {d.get("scheme") for d in data} - {None}, {d.get("host") for d in data} - {None}
        if element.get("autoVerify") != "true":
            fixed = sorted(h for h in hosts if h != "*" and "$" not in h and not h.startswith("@") and not LOCAL_HOST.search(h))
            if "android.intent.action.VIEW" in actions and "android.intent.category.BROWSABLE" in categories and "https" in schemes and fixed:
                self.unverified.append((add, element, fixed))
            return
        wrong = [text for bad, text in (
            ("android.intent.action.VIEW" not in actions, "the VIEW action"),
            (not {"android.intent.category.DEFAULT", "android.intent.category.BROWSABLE"} <= categories, "the DEFAULT and BROWSABLE categories"),
            (not schemes & {"http", "https"} and not any("$" in s or s.startswith("@") for s in schemes), "an http or https scheme"), (not hosts, "a host")) if bad]
        if wrong:
            add("MEDIUM", "link-not-verified", element, f"`autoVerify` does nothing here: the filter lacks {' and '.join(wrong)}, so the links open in the browser or show a chooser.")
        self.files.link_hosts |= {h for h in hosts if "$" not in h and not h.startswith("@")}

    def own_links(self):
        """An https link to the app's own host needs autoVerify. For a client of somebody else's website it cannot work."""
        ids = {v for m in self.modules for s in m.find("applicationId", "namespace") for v in s.strings()}
        words = {part.lower() for v in ids for part in v.split(".") if len(part) > 3 and part.lower() not in ("android", "mobile", "apps", "github", "google", "example")}
        for add, element, hosts in self.unverified:
            own = [h for h in hosts if h.removeprefix("*.").removeprefix("www.") in {k.removeprefix("www.") for k in self.files.link_hosts} or any(w in words for w in h.lower().split("."))]
            if own:
                add("MEDIUM", "link-not-verified", element, f"The filter for https://{own[0]} has no `android:autoVerify=\"true\"`, so Android 12 and newer open these links in the browser and not in the app. Add it, and serve /.well-known/assetlinks.json on that host.")

    def resource(self, manifest, reference):
        """The path of @xml/name, preferring the module of the manifest."""
        match = re.fullmatch(r"@xml/([\w.]+)", reference or "")
        if not match:
            return None
        found = [n for n in self.files.by_name.get(match.group(1) + ".xml", ()) if "/xml" in n and not re.search(r"/src/(debug|androidTest|test)/", n)]
        folder = manifest.rsplit("/", 1)[0]
        return min(found, key=lambda n: (not n.startswith(folder), len(n)), default=None)

    def network(self, path, application, add):
        config = application.get("networkSecurityConfig")
        if application.get("usesCleartextTraffic") == "true" and not config:
            add("MEDIUM", "cleartext-traffic", application, "The app may send plain HTTP to any host, where everyone on the network can read and change it. Remove `usesCleartextTraffic`, "
                "or allow single hosts in a network security configuration.")
        rules = self.resource(path, config)
        if not rules:
            return
        text = self.files.text(rules) or ""
        try:
            root = read_xml(text)
        except (ReadError, IndexError) as error:
            return self.report.skip(rules, str(error))
        lines = text.splitlines()
        self.report.checked += 1
        for block in root.direct("base-config", "domain-config"):
            domains = [d.text.strip() for d in block.direct("domain")]
            public = [d for d in domains if not LOCAL_HOST.search(d)]
            scope = "any host" if block.tag == "base-config" else ", ".join((public or domains)[:3])
            if block.attrs.get("cleartextTrafficPermitted") == "true" and not (domains and not public):
                self.report.add("MEDIUM", "cleartext-traffic", rules, block.line, f"Plain HTTP is allowed to {scope}, so the network can read and change that traffic.", allow_in=lines)
            for anchor in block.every("certificates"):
                if anchor.attrs.get("src") == "user":
                    self.report.add("MEDIUM", "user-certificates", rules, anchor.line, f"The release build trusts certificates that a user or a device administrator installed, for {scope}. "
                                    "That allows interception. Move it to `<debug-overrides>`.", allow_in=lines)

    def is_app_manifest(self, path):
        owners = [m for m in self.modules if path.startswith(m.folder + "/" if m.folder else "") and m.path.endswith(("build.gradle", "build.gradle.kts"))]
        return not owners or max(owners, key=lambda m: len(m.folder)).is_app

    def backup(self, path, application, add):
        if application.get("allowBackup") == "false" or application.get("backupAgent"):
            return
        rules = [r for r in (self.resource(path, application.get(k)) for k in ("dataExtractionRules", "fullBackupContent")) if r]
        uses_keys = self.files.uses_keystore
        if rules:
            for name in rules:
                try:
                    root = read_xml(self.files.text(name) or "")
                except (ReadError, IndexError) as error:
                    self.report.skip(name, str(error))
                    continue
                self.report.checked += 1
                if uses_keys and not list(root.every("include", "exclude")):
                    add("MEDIUM", "backup-exposes-data", application, f"`{name}` holds no include or exclude, so all app data is backed up, including what `{uses_keys[1]}` encrypts ({uses_keys[0]}). "
                        "The key stays on the old phone, so the restored file cannot be read. Exclude it.")
                    break
        elif application.get("fullBackupContent") != "false":
            if uses_keys:
                add("MEDIUM", "backup-exposes-data", application, f"All app data goes to the cloud backup, including what `{uses_keys[1]}` encrypts ({uses_keys[0]}). The key does not leave the phone, "
                    "so the file cannot be read after a restore, which often crashes the app at start. Exclude it in `dataExtractionRules`.")
            elif application.get("name") or application.get("label"):
                add("LOW", "backup-default", application, "Backup is on and nothing says what it may contain. Everything in files, databases, and preferences is copied. Decide it: "
                    "`dataExtractionRules` (Android 12 and newer) and `fullBackupContent` (older).")

    def unused_permissions(self):
        wanted = {p[0] for p in self.permissions}
        if not wanted:
            return
        used, packages = self.files.permission_words(wanted), self.files.packages
        seen = set()
        for name, path, line, lines in self.permissions:
            if name in used or name in seen:
                continue
            seen.add(name)
            if packages and any(part in name and re.search(hint, packages) for part, hint in PACKAGE_HINT.items()):
                continue
            severity = "MEDIUM" if name in SENSITIVE else "LOW"
            self.report.add(severity, "permission-not-used", path, line, f"The app declares {name}, but no source file names it, and this permission has to be requested at run time. "
                            "Remove it if nothing needs it: users see it" + (", and Google Play asks for a justification." if severity == "MEDIUM" else "."), allow_in=lines)

    # --- native code, signing, links ---------------------------------------------------------------------------

    def native(self):
        targets = [t for t in self.targets.values() if t]
        concerned = any(t >= 35 for t in targets) or not targets
        shown = 0
        for path in self.files.names:
            if path.endswith(".so") and re.search(r"(^|/)(arm64-v8a|x86_64)/", path) and not apei_code.TEST_PATH.search(path):
                with open(self.files.root / path, "rb") as handle:
                    align = load_alignment(handle.read(4096))
                if align is None:
                    continue
                self.report.checked += 1
                if align < 0x4000 and concerned and shown < 10:
                    shown += 1
                    self.report.add("HIGH" if targets else "MEDIUM", "page-size-16k", path, 0, page_size_message(align))
        for module in self.modules:
            if not any(s.name in ("externalNativeBuild", "ndkBuild", "cmake") for s in module.statements) or SAMPLE.search(module.path):
                continue
            text = "\n".join(module.lines)
            for s in module.find("ndkVersion"):
                number = next((v for v in s.strings()), "") or self.catalog.get(normal("".join(n for n in s.names() if n not in ("get", "libs", "versions"))), "")
                if re.match(r"\d+\.", number) and int(number.split(".")[0]) < 28 and not self.files.flexible_pages(module.folder, text):
                    self.report.add("MEDIUM", "page-size-16k", module.path, s.line, f"NDK {number} links 64-bit libraries for 4 KB pages. Use NDK 28 or newer, or pass "
                                    f"`-Wl,-z,max-page-size=16384`. From {PAGE_SIZE_DATE} Google Play refuses updates without 16 KB support.", allow_in=module.lines)

    def signing(self):
        for path in self.files.names:
            name = path.rsplit("/", 1)[-1].lower()
            if apei_code.TEST_PATH.search(path) or SAMPLE.search(path):
                continue
            if name.endswith((".jks", ".keystore")) and not re.search(r"debug|test|sample|example|dummy|(^|[/_.-])(qa|ci|dev|staging|local)[/_.-]", path.lower()):
                self.report.checked += 1
                self.report.add("HIGH" if re.search(r"release|upload|prod", path.lower()) else "MEDIUM", "signing-secret", path, 0, "A signing keystore is in the repository. If it signs releases, whoever has this file "
                                "and its password can publish an update as you: reset the upload key in the Play Console and remove the file from the history. A key for debug builds only is fine.")
            elif re.fullmatch(r"authkey_\w+\.p8|.*play.*service.*account.*\.json|.*(distribution|release|prod)\w*\.p12", name) and (name.endswith(".p12") or "PRIVATE KEY" in (self.files.text(path) or "")):
                self.report.checked += 1
                self.report.add("HIGH", "signing-secret", path, 0, "A store or signing key is in the repository. Revoke it in App Store Connect or the Play Console, then remove the file.")
            elif name.endswith(".properties"):
                for number, line in enumerate((self.files.text(path) or "").splitlines(), 1):
                    match = re.match(r"\s*([\w.]+)\s*[=:]\s*(\S+)", line)
                    if match and normal(match.group(1)).endswith(("storepassword", "keypassword")) and not PLACEHOLDER.search(match.group(2)) and "debug" not in (path + match.group(1)).lower():
                        self.report.add("HIGH", "signing-secret", path, number, f"`{match.group(1)}` is in a file that git tracks or would add. Add the file to .gitignore and change the password.",
                                        allow_in=(self.files.text(path) or "").splitlines())
                        break

    def asset_links(self):
        import json
        ids = {v for m in self.modules for s in m.find("applicationId") for v in s.strings()}
        dynamic = any(m.is_app and not m.find("applicationId") or m.find("applicationIdSuffix") for m in self.modules)
        for path in self.files.names:
            if not path.endswith("/assetlinks.json") and path != "assetlinks.json" or apei_code.TEST_PATH.search(path):
                continue
            text = self.files.text(path) or ""
            self.report.checked += 1
            try:
                entries = json.loads(text)
                targets = [e["target"] for e in entries if e["target"].get("namespace") == "android_app"]
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                if "{{" not in text and "<%" not in text:
                    self.report.add("HIGH", "link-file-invalid", path, 0, "This is not a valid Digital Asset Links file (a JSON list of statements with a target), so Android verifies no link.")
                continue
            for item in targets:
                prints = item.get("sha256_cert_fingerprints") or []
                if not prints or any(not re.fullmatch(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}", str(p)) for p in prints):
                    self.report.add("HIGH", "link-file-invalid", path, 0, f"The certificate fingerprint for `{item.get('package_name')}` is not 32 uppercase hex pairs with colons. "
                                    "Copy the SHA-256 of the app signing key from the Play Console, not the one of the upload key.")
                elif ids and not dynamic and item.get("package_name") not in ids:
                    self.report.add("MEDIUM", "link-file-invalid", path, 0, f"The package `{item.get('package_name')}` is no applicationId of this project ({', '.join(sorted(ids)[:3])}).")


def version(text):
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def page_size_message(align):
    return (f"This 64-bit library is aligned to {align // 1024} KB and does not load on phones with 16 KB pages. From {PAGE_SIZE_DATE} Google Play refuses updates that contain it. "
            "Update the dependency it comes from, or rebuild it with NDK 28 or newer.")
