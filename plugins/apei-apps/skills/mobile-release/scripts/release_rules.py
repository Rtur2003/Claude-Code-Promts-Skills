"""Rules that need the code and the settings together: crashes on new Android versions, certificate checks, icons, logins, and links."""

import re

import apei_code
from android_rules import OTHER_SOURCE_SET, SAMPLE
from apple_projects import NOT_AN_APP
from app_files import ReadError, read_xml

PENDING = {"getActivity", "getBroadcast", "getService", "getForegroundService", "getActivities"}
PLAIN_FLAGS = {"PendingIntent", "FLAG_UPDATE_CURRENT", "FLAG_CANCEL_CURRENT", "FLAG_ONE_SHOT", "FLAG_NO_CREATE", "or", "android", "app", "Intent", "FLAG_ACTIVITY_NEW_TASK", "FLAG_ACTIVITY_CLEAR_TOP"}
# https://developer.android.com/about/versions/14/changes/fgs-types-required
SERVICE_PERMISSION = {kind: "FOREGROUND_SERVICE_" + re.sub(r"([A-Z])", r"_\1", kind).upper() for kind in (
    "camera", "connectedDevice", "dataSync", "health", "location", "mediaPlayback", "mediaProcessing", "mediaProjection", "microphone", "phoneCall", "remoteMessaging", "specialUse", "systemExempted")}
# Google Play asks for a form or a video for these: https://support.google.com/googleplay/android-developer/answer/9888170
DECLARED = {"QUERY_ALL_PACKAGES", "REQUEST_INSTALL_PACKAGES", "MANAGE_EXTERNAL_STORAGE", "ACCESS_BACKGROUND_LOCATION", "USE_EXACT_ALARM", "USE_FULL_SCREEN_INTENT", "READ_MEDIA_IMAGES", "READ_MEDIA_VIDEO",
            "READ_SMS", "SEND_SMS", "RECEIVE_SMS", "READ_CALL_LOG", "WRITE_CALL_LOG", "PROCESS_OUTGOING_CALLS"}
SOCIAL = {"google_sign_in", "flutter_facebook_auth", "@react-native-google-signin/google-signin", "react-native-fbsdk-next", "react-native-google-signin"}
APPLE = re.compile(r"(?i)apple[-_]?(auth|sign)|sign[-_]?in[-_]?with[-_]?apple|oauth_apple")
TEST_ADS = "ca-app-pub-3940256099942544"
CODE = re.compile(r"\b(PendingIntent|onReceivedSslError|checkServerTrusted|badCertificateCallback|startForeground)\b")
ONLY_DEBUG = re.compile(r"localhost|127\.0\.0\.1|BuildConfig\.DEBUG|kDebugMode|kReleaseMode|\bassert\b")


class Release:
    def __init__(self, files, report, android, apple):
        self.files, self.report, self.android, self.apple = files, report, android, apple

    def run(self):
        services, granted, self.asks = {}, set(), []
        for path in self.files.names:
            if path.endswith("AndroidManifest.xml") and not apei_code.TEST_PATH.search(path) and not OTHER_SOURCE_SET.search(path):
                try:
                    self.manifest(path, read_xml(self.files.text(path) or ""), services, granted)
                except (ReadError, IndexError):
                    continue  # android_rules said so
        starts = {}
        target = max((t for t in self.android.targets.values() if t), default=None)
        for path in self.files.names:
            if path.endswith((".kt", ".java", ".dart")) and not apei_code.TEST_PATH.search(path) and not OTHER_SOURCE_SET.search(path):
                text = self.files.text(path) or ""
                if CODE.search(text):
                    self.code(path, text, target, starts)
        self.services(services, granted, starts, target)
        if self.asks:
            path, line, _ = self.asks[0]
            names = sorted({n for _, _, n in self.asks})
            self.report.add("LOW", "play-declaration", path, line, f"Google Play asks for a declaration, for some also a video, before it accepts {', '.join(names)}, and removes apps that do not need them. Have the reason ready, or use what works without: the photo picker, the SMS Retriever, inexact alarms, `<queries>`.")
        if self.apple.projects or any(n.endswith("app.json") for n in self.files.names):
            self.login()
        for project in self.apple.projects:
            self.ios(project)
        main_icons = {v for p in self.apple.projects for t in p.apps() for _, v in t.values("ASSETCATALOG_COMPILER_APPICON_NAME")} or {"AppIcon"}  # other icons may have holes
        for path in self.files.names:
            if path.endswith(".appiconset/Contents.json") and path.rsplit("/", 2)[-2][:-11] in main_icons and not NOT_AN_APP.search(path) and not SAMPLE.search(path):
                self.icon(path)

    # --- Android -----------------------------------------------------------------------------------------------------------

    def manifest(self, path, root, services, granted):
        lines = self.files.lines(path)
        for item in root.direct("uses-permission", "uses-permission-sdk-23"):
            name = (item.get("name") or "").rsplit(".", 1)[-1]
            if item.attrs.get("tools:node") != "remove":
                granted.add(name)
                if name in DECLARED and not SAMPLE.search(path):
                    self.asks.append((path, item.line, name))
        for application in root.direct("application"):
            if application.get("testOnly") == "true":
                self.report.add("HIGH", "debuggable-release", path, application.line, "`android:testOnly=\"true\"`: the app installs only with `adb install -t`, and Google Play refuses the upload. Delete it.", allow_in=lines)
            for item in application.every("meta-data"):
                if TEST_ADS in (item.get("value") or "") and not SAMPLE.search(path):
                    self.report.add("MEDIUM", "test-ads", path, item.line, "This is Google's public test ID for AdMob. A release with it shows test ads and earns nothing. Put the ID of your app here, and keep the test ID in the debug build.", allow_in=lines)
            for item in application.direct("service"):
                name = (item.get("name") or "").rsplit(".", 1)[-1]
                known = services.setdefault(name, [path, item.line, None, lines, False])
                known[2] = known[2] or item.get("foregroundServiceType")
                known[4] = known[4] or any(k.startswith("tools:") for k in item.attrs)

    def services(self, services, granted, starts, target):
        if not target or target < 34:
            return
        for name, (path, line, kinds, lines, merged) in sorted(services.items()):
            if kinds and "$" not in kinds and "@" not in kinds:
                missing = [SERVICE_PERMISSION[k] for k in kinds.split("|") if k in SERVICE_PERMISSION and SERVICE_PERMISSION[k] not in granted]
                if missing and "FOREGROUND_SERVICE" in granted:
                    self.report.add("HIGH", "foreground-service", path, line, f"The service `{name}` has the type `{kinds}`, but the manifest does not ask for {', '.join(missing)}. With targetSdk 34 or higher `startForeground` throws a SecurityException and the app stops.", allow_in=lines)
            elif not kinds and name in starts and not merged:
                self.report.add("HIGH", "foreground-service", path, line, f"The service `{name}` calls `startForeground` ({starts[name]}), but has no `android:foregroundServiceType`. With targetSdk 34 or higher the app stops with MissingForegroundServiceTypeException. Add the type and its permission.", allow_in=lines)

    def code(self, path, text, target, starts):
        language = {"kt": "kotlin", "ava": "java", "art": "dart"}[path[-2:] if path.endswith("kt") else path[-3:]]
        tokens, lines = apei_code.tokenize(text, language), text.splitlines()
        code = Code(tokens)

        def add(severity, rule, i, message):
            self.report.add(severity, rule, path, tokens[i].line, message, allow_in=lines)
        for i, token in enumerate(tokens):
            if token.kind != "name":
                continue
            word, after = token.text, code.text(i + 1)
            if word == "startForeground" and after == "(":
                starts.setdefault(path.rsplit("/", 1)[-1].rsplit(".", 1)[0], f"{path}:{token.line}")
            elif word in PENDING and after == "(" and code.text(i - 2) == "PendingIntent" and target and target >= 31:
                parts = code.parts(i + 1)
                if len(parts) < 4:
                    continue
                part = next((p for p in parts if code.text(p[0]) == "flags" and code.text(p[0] + 1) == "="), parts[3])
                flags = tokens[part[0] + 2 * (code.text(part[0] + 1) == "="):part[1]]
                if all(t.text in PLAIN_FLAGS or t.kind == "number" and t.text == "0" or t.text in (".", "|", "=", "(", ")") for t in flags) and "SDK_INT" not in "\n".join(lines[max(0, token.line - 8):token.line]):
                    add("HIGH", "pending-intent", i, "This PendingIntent names neither FLAG_IMMUTABLE nor FLAG_MUTABLE. With targetSdk 31 or higher Android 12 and newer throw an IllegalArgumentException here. Add `PendingIntent.FLAG_IMMUTABLE`, unless another app has to fill it in.")
            elif word == "onReceivedSslError" and after == "(" and code.text(i - 1) in ("void", "fun"):
                body = code.body(i + 1)
                words = {t.text for t in tokens[slice(*body)]} if body else set()
                if "proceed" in words and not words & {"if", "when", "switch", "?", "cancel", "Builder", "AlertDialog", "MaterialAlertDialogBuilder", "try"} and not ONLY_DEBUG.search(text):
                    add("HIGH", "certificate-check-off", i, "The WebView goes on after every certificate error, so anybody in the network can show their own page in your app and read what is typed. Google Play refuses such apps. Call `cancel()`.")
            elif word == "checkServerTrusted" and after == "(" and code.text(i - 1) in ("void", "fun"):
                body = code.body(i + 1)
                if body and body[0] == body[1] and not ONLY_DEBUG.search(text):
                    add("HIGH", "certificate-check-off", i, "This trust manager accepts every certificate, so anybody in the network can read and change the traffic. Google Play refuses such apps. For your own certificate use a network security configuration.")
            elif word == "badCertificateCallback" and after == "=":
                rest = [t.text for t in tokens[i + 2:i + 22]]
                if "=>" in rest and rest[rest.index("=>") + 1:rest.index("=>") + 2] == ["true"] and not ONLY_DEBUG.search(text):
                    add("HIGH", "certificate-check-off", i, "The app accepts every certificate, so anybody in the network can read and change its traffic. Add the certificate of your server to a `SecurityContext` instead.")

    # --- iOS ------------------------------------------------------------------------------------------------------------------

    def login(self):
        """Guideline 4.8: an app that signs people in with Google or Facebook also has to offer a login that keeps the e-mail address private."""
        used = sorted(self.files.package_names & SOCIAL)
        if not used or any(APPLE.search(p) for p in self.files.package_names):
            return
        for name in self.files.names:
            if name.endswith(".entitlements") and "com.apple.developer.applesignin" in (self.files.text(name) or "") or name.endswith("app.json") and "usesAppleSignIn" in (self.files.text(name) or "") \
                    or name.endswith((".dart", ".ts", ".tsx", ".js", ".jsx", ".swift", ".m")) and re.search(r"AppleAuthProvider|ASAuthorizationAppleID|apple\.com['\"]", self.files.text(name) or ""):
                return
        place = next((n for n in self.files.by_name.get("pubspec.yaml", []) + self.files.by_name.get("package.json", []) if used[0] in (self.files.text(n) or "")), "")
        text = self.files.text(place) or ""
        self.report.add("MEDIUM", "login-choice", place, text.count("\n", 0, text.find(used[0])) + 1, f"`{used[0]}` signs people in, and nothing here offers Sign in with Apple or a similar login. App Review guideline 4.8 asks for a second choice that lets people hide their e-mail address. "
                        "It does not apply when the package is only used for access to Google data.")

    def ios(self, project):
        plists = [p for p in project.plists if p[1].get("CFBundlePackageType") in ("APPL", "$(PRODUCT_BUNDLE_PACKAGE_TYPE)") and "NSExtension" not in p[1] and not re.search(r"(?i)watch|mac(os)?\b|test|widget|clip", p[0])]
        if not project.apps() or not plists:
            return
        path, value, text = plists[0]
        if len(plists) == 1 and "WKApplication" not in value and not any(k.startswith("UILaunch") for k in project.keys) and not project.from_spec:
            self.report.add("MEDIUM", "launch-screen-missing", path, 0, "No launch screen is set (`UILaunchScreen` or `UILaunchStoryboardName`). App Store Connect refuses such builds, or the app runs in a small window with black bars. Add an empty `UILaunchScreen` dictionary.")
        for path, value, text in plists:
            if TEST_ADS in str(value.get("GADApplicationIdentifier", "")):
                self.report.add("MEDIUM", "test-ads", path, text.count("\n", 0, text.find(TEST_ADS)) + 1, "This is Google's public test ID for AdMob. A release with it shows test ads and earns nothing. Put the ID of your app here.", allow_in=text.splitlines())
            modes = value.get("UIBackgroundModes")
            if isinstance(modes, list) and not self.files.package_names:
                self.modes(project, path, text, modes)

    def modes(self, project, path, text, modes):
        """Guideline 2.5.4: a background mode has to be used."""
        needs = {"location": r"allowsBackgroundLocationUpdates|startMonitoringSignificantLocationChanges|CLLocationManager|CLBackgroundActivitySession|CLServiceSession", "audio": r"AVAudio|AVPlayer|AudioUnit|MPNowPlaying|AudioQueue|AVFoundation|CallKit", "voip": r"PKPushRegistry|CallKit|CXProvider"}
        open_modes = {m: re.compile(needs[m]) for m in modes if m in needs}
        for name in self.files.names:
            if not open_modes:
                return
            if name.endswith((".swift", ".m", ".mm", ".cpp", ".kt", ".rs")):
                source = self.files.text(name) or ""
                open_modes = {m: p for m, p in open_modes.items() if not p.search(source)}
        for mode in open_modes:
            self.report.add("MEDIUM", "background-mode-unused", path, text.count("\n", 0, text.find(f"<string>{mode}</string>")) + 1, f"The background mode `{mode}` is on, but no source file uses it. App Review rejects that (guideline 2.5.4). Remove it, or say where a library uses it.", allow_in=text.splitlines())

    def icon(self, path):
        import json
        try:
            images = json.loads(self.files.text(path) or "").get("images", [])
        except (ValueError, AttributeError, RecursionError):
            return self.report.skip(path, "not readable JSON")
        folder = path.rpartition("/")[0]
        for item in images if isinstance(images, list) else []:
            if not isinstance(item, dict) or item.get("size") != "1024x1024" or item.get("appearances") or item.get("idiom") in ("mac", "watch", "tv") or item.get("platform", "ios") != "ios" or not item.get("filename"):
                continue
            name = f"{folder}/{item['filename']}"
            if not self.files.exists(name):
                self.report.add("HIGH", "store-icon", path, 0, f"The store icon `{item['filename']}` is not in the repository, so the upload fails for a missing icon.")
                continue
            self.report.checked += 1
            if see_through((self.files.root / name).read_bytes()):
                self.report.add("HIGH", "store-icon", name, 0, "The 1024-pixel icon has transparent pixels. App Store Connect refuses the upload with \"Invalid large app icon\". Save it without an alpha channel, on a full background.")
        return None


def see_through(data):
    """True when a PNG has at least one pixel that is not opaque. Reads up to 1024 x 1024 pixels of the simple kinds."""
    import struct
    import zlib
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) > 20_000_000:
        return False
    at, body, transparent, header = 8, b"", False, None
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", data[at + 8:at + 21])
        elif kind == b"IDAT":
            body += data[at + 8:at + 8 + length]
        elif kind == b"tRNS":
            transparent = any(b < 255 for b in data[at + 8:at + 8 + length]) if header and header[3] == 3 else True
        at += length + 12
    if not header or header[3] not in (4, 6):
        return transparent
    wide, high, depth, color, _, _, laced = header
    if depth != 8 or laced or wide * high > 1100 * 1100:
        return False
    try:
        raw = zlib.decompressobj().decompress(body, (wide * 4 + 1) * high + 1)
    except zlib.error:
        return False
    step = 4 if color == 6 else 2
    row = wide * step + 1
    before = bytearray(wide)
    for y in range(len(raw) // row):  # only the alpha channel is unfiltered; each channel stands alone
        kind, line, left, corner = raw[y * row], raw[y * row + step:(y + 1) * row:step], 0, 0
        now = bytearray(wide)
        if kind == 0:
            now[:] = line
        elif kind == 2:
            now[:] = bytes((a + b) & 255 for a, b in zip(line, before))
        else:
            for x in range(wide):
                up = before[x]
                if kind == 1:
                    guess = left
                elif kind == 3:
                    guess = (left + up) // 2
                else:
                    p = left + up - corner
                    near = (abs(p - left), abs(p - up), abs(p - corner))
                    guess = left if near[0] <= near[1] and near[0] <= near[2] else up if near[1] <= near[2] else corner
                left, corner = (line[x] + guess) & 255, up
                now[x] = left
        if now.count(255) != wide:
            return True
        before = now
    return False


class Code:
    """Brackets of a token list."""

    def __init__(self, tokens):
        self.tokens, self.close, stack = tokens, {}, []
        for i, t in enumerate(tokens):
            if t.kind == "op" and t.text in ("(", "[", "{"):
                stack.append(i)
            elif t.kind == "op" and t.text in (")", "]", "}") and stack:
                self.close[stack.pop()] = i

    def text(self, i):
        return self.tokens[i].text if 0 <= i < len(self.tokens) else ""

    def parts(self, opening):
        end, start, at, result = self.close.get(opening, opening), opening + 1, opening + 1, []
        while at < end:
            if self.text(at) == ",":
                result.append((start, at))
                start = at + 1
            at = self.close.get(at, at) + 1
        return [*result, (start, end)] if end > start else result

    def body(self, opening):
        """(start, stop) of the braces after the parameter list at `opening`, or None for a declaration."""
        at = self.close.get(opening, opening) + 1
        while at < len(self.tokens) and self.text(at) not in ("{", ";", "=", "}"):
            at += 1
        return (at + 1, self.close.get(at, at)) if self.text(at) == "{" else None
