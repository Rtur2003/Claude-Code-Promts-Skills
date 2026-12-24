"""Rules about what reaches the user: code signing, notarization, and updates that work, in electron-builder, Electron Forge, and Tauri."""

import plistlib
import re

import apei_code

MAC = re.compile(r"APPLE_ID\b|APPLE_API_KEY|APPLE_CERTIFICATE|APPLE_SIGNING_IDENTITY|APPLE_TEAM_ID|CSC_LINK|CSC_NAME|CSC_KEYCHAIN|MAC_CERT\w*|MACOS_CERT\w*|codesign\b|notarytool|import-codesign-certs|osxSign|osxNotarize|electron-notarize|@electron/notarize", re.I)
WINDOWS = re.compile(r"signtool|azuresigntool|azure-code-signing|trusted-signing|azureSignOptions|WIN_CSC_LINK|CSC_LINK|WINDOWS_CERT\w*|WIN_CERT\w*|certificateFile|certificateSubjectName|certificateSha1|certificateThumbprint|signCommand|signpath|sslcom|jsign|osslsigncode|windowsSign|esigner", re.I)
CERTIFICATE = re.compile(r"(?i)\.(pfx|p12)$")
TAURI_KEY = "dW50cnVzdGVkIGNvbW1lbnQ6IHJzaWduIGVuY3J5cHRlZCBzZWNyZXQga2V5"  # apei-allow: base64 of the first words of every such key file, no key
PLACE = re.compile(r"(^|/)\.(github/workflows|gitlab-ci\.yml|circleci|azure-pipelines|buildkite)|(^|/)(azure-pipelines\.ya?ml|appveyor\.yml|fastlane/|scripts?/|build/|tools?/)|electron-builder|forge\.config|tauri(\.\w+)?\.conf|(^|/)package\.json$")


class Shipping:
    def __init__(self, desktop):
        self.desktop, self.report = desktop, desktop.report
        self.updates = False  # the app updates itself

    def add(self, severity, rule, name, text, needle, message):
        from electron_rules import find_line
        self.report.add(severity, rule, name, find_line(text, needle) if needle else 0, message, allow_in=text.splitlines())

    # --- electron-builder ----------------------------------------------------------------------------------------------------

    def builder(self, name, text, build, dependencies):
        updater = "electron-updater" in dependencies
        self.updates = self.updates or updater
        mac, windows = as_dict(build.get("mac")), as_dict(build.get("win"))
        targets = mac.get("target")
        kinds = {str(t.get("target") if isinstance(t, dict) else t).lower() for t in (targets if isinstance(targets, list) else [targets]) if t}
        if updater and kinds & {"dmg", "pkg"} and not kinds & {"zip", "default"} and build.get("publish", "") is not None:
            chooses = self.updater_asks_platform()
            self.add("MEDIUM" if chooses else "HIGH", "update-cannot-work", name, text, '"mac"' if '"mac"' in text else "mac:", f"The macOS build makes only {', '.join(sorted(kinds))}, but the updater needs a `zip`: without it no `latest-mac.yml` is written and every update check fails. Add `zip` to `mac.target`."
                     + (f" `{chooses}` looks at the platform: when the app never updates itself on macOS, this is fine." if chooses else ""))
        signing = as_dict(mac.get("sign"))
        if False in (mac.get("hardenedRuntime"), signing.get("hardenedRuntime")):
            self.add("MEDIUM", "not-notarized", name, text, "hardenedRuntime", "Apple notarizes only apps with the hardened runtime. Without it macOS says that the app cannot be checked for malware. Remove `hardenedRuntime: false` and add the entitlements the app needs.")
        if mac.get("notarize") is False and not build.get("afterSign") and "identity" not in mac and not {"electron-notarize", "@electron/notarize"} & set(dependencies):
            self.add("MEDIUM", "not-notarized", name, text, "notarize", "`notarize: false` and no `afterSign` hook: the app is not notarized, so macOS refuses to open the download. Remove the line and give the build `APPLE_API_KEY`, `APPLE_API_KEY_ID`, and `APPLE_API_ISSUER`.")
        for owner in (windows, as_dict(windows.get("signtoolOptions")), as_dict(windows.get("sign")), as_dict(build)):
            secret = owner.get("certificatePassword") or owner.get("cscKeyPassword")
            if isinstance(secret, str) and secret and "$" not in secret:
                self.add("HIGH", "signing-secret", name, text, "certificatePassword" if "certificatePassword" in text else "cscKeyPassword", "The password of the signing certificate is written into the configuration. Whoever has it and the file signs programs in your name. Have the certificate revoked, and read the new password from `CSC_KEY_PASSWORD`.")
                break
        if updater and build.get("forceCodeSigning") is not True and mac.get("forceCodeSigning") is not True and windows.get("forceCodeSigning") is not True and (mac or windows):
            self.add("LOW", "signing-not-forced", name, text, "appId" if "appId" in text else "", "When the certificate is missing or has expired, electron-builder still builds, only without a signature, and the update then fails at the users. Set `forceCodeSigning: true` in the release build.")

    def updater_asks_platform(self):
        """The script that loads electron-updater and asks which system this is, or None."""
        for name in self.desktop.names:
            if name.endswith((".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")) and not apei_code.TEST_PATH.search(name) and "node_modules/" not in name:
                text = self.desktop.text(name) or ""
                if "electron-updater" in text and any(t.kind == "name" and t.text == "platform" for t in apei_code.tokenize(text, "ts")):
                    return name
        return None

    # --- Electron Forge --------------------------------------------------------------------------------------------------------

    def forge(self, name, text):
        tokens = apei_code.tokenize(text, "ts")
        keys = {t.text for i, t in enumerate(tokens) if t.kind == "name" and i + 1 < len(tokens) and tokens[i + 1].text in (":", ",", "}", "(")}
        self.report.checked += 1
        if "osxSign" in keys and "osxNotarize" not in keys and "notarize" not in text:
            self.add("MEDIUM", "not-notarized", name, text, "osxSign", "The macOS app is signed but not notarized (`osxNotarize` is missing), so macOS refuses to open the download. Add it with an App Store Connect API key from the environment.")
        for i, token in enumerate(tokens):
            if token.text == "FuseV1Options" and i + 5 < len(tokens) and tokens[i + 3].text == "]" and tokens[i + 4].text == ":":
                self.fuse(name, text, tokens[i + 2].text, tokens[i + 5].text)

    def fuse(self, name, text, fuse, value):
        """https://github.com/electron/electron/blob/main/docs/tutorial/fuses.md"""
        fuse = fuse[:1].upper() + fuse[1:]
        if value == "true" and fuse in ("RunAsNode", "EnableNodeOptionsEnvironmentVariable", "EnableNodeCliInspectArguments"):
            self.add("MEDIUM", "fuse-open", name, text, fuse if fuse in text else fuse[:1].lower() + fuse[1:], f"The fuse {fuse} stays on: any program on the computer can start your signed app as a plain Node.js and run its own code under your name and with your permissions. Switch it off unless the app starts itself that way.")

    # --- Tauri ------------------------------------------------------------------------------------------------------------------------

    def tauri(self, name, text, data):
        if re.search(r"tauri\.\w+\.conf|Tauri\.\w+\.toml", name):
            return  # a part for one platform or one channel
        bundle, updater = as_dict(data.get("bundle")), as_dict(as_dict(data.get("plugins")).get("updater"))
        folder = name.rpartition("/")[0]
        parts = [self.desktop.text(n) or "" for n in self.desktop.names if n.startswith(folder + "/" if folder else "") and re.search(r"tauri\.\w+\.conf\.json5?$", n)]
        if updater.get("endpoints") and "tauri" not in data:
            self.updates = True
            elsewhere = any("createUpdaterArtifacts" in p for p in parts) or self.mentions("createUpdaterArtifacts", name)
            if bundle.get("createUpdaterArtifacts") in (None, False) and not elsewhere:
                self.add("HIGH", "update-cannot-work", name, text, "updater", "The updater is set up, but `bundle.createUpdaterArtifacts` is not on, so the build makes no signed update files and no user ever gets an update. Set it to `true` and give the build `TAURI_SIGNING_PRIVATE_KEY`.")
        windows = as_dict(bundle.get("windows"))
        if windows.get("certificateThumbprint") and not windows.get("timestampUrl"):
            self.add("MEDIUM", "signature-expires", name, text, "certificateThumbprint", "The signature has no time stamp, so every installer you ever shipped becomes invalid on the day the certificate ends. Set `timestampUrl` to the server of your certificate issuer.")

    def mentions(self, word, but):
        return any(word in (self.desktop.text(n) or "") for n in self.desktop.names if n != but and PLACE.search(n) and n.endswith((".yml", ".yaml", ".json", ".js", ".mjs", ".ts", ".sh", ".ps1", ".toml", ".py")))

    # --- the whole project ----------------------------------------------------------------------------------------------------------------

    def project(self, electron, tauri):
        for name in self.desktop.names:
            short = name.rsplit("/", 1)[-1]
            if apei_code.TEST_PATH.search(name):
                continue
            if CERTIFICATE.search(short) and not re.search(r"(?i)test|dev|debug|sample|example|self.?signed|localhost|temporary", name):
                self.report.add("MEDIUM", "signing-secret", name, 0, "A certificate file with a private key is in the repository. If it signs releases, have it revoked: whoever has the file and its password signs programs in your name.")
            elif short.endswith(".key") and (self.desktop.text(name) or "").strip().startswith(TAURI_KEY):
                self.report.add("HIGH", "signing-secret", name, 0, "This is the private key of the Tauri updater. Whoever has it and its password can send an update to every installation. Make a new key, ship an update that is signed with the old one and holds the new public key, and delete this file.")
            elif short.endswith(".entitlements") or short.endswith(".plist") and "entitlements" in short.lower():
                self.entitlements(name)
            elif re.fullmatch(r"forge\.config\.[cm]?[jt]s", short) and electron:
                self.forge(name, self.desktop.text(name) or "")
        texts = [self.desktop.text(n) or "" for n in self.desktop.names if PLACE.search(n) and not apei_code.TEST_PATH.search(n) and not n.endswith((".png", ".ico", ".icns", ".lock"))]
        workflows = [n for n in self.desktop.names if re.search(r"(^|/)\.github/workflows/[^/]+\.ya?ml$", n)]
        releases = [n for n in workflows if re.search(r"tauri-action|electron-builder|electron-forge|tauri build|run (dist|package|publish|make|release|build:(mac|win\w*))\b|action-gh-release|gh release|upload-release-asset", self.desktop.text(n) or "")]
        if not releases or not (electron or tauri):
            return
        absent = [label for label, words, runner in (("macOS", MAC, "macos"), ("Windows", WINDOWS, "windows")) if runner in "".join(self.desktop.text(n) or "" for n in releases).lower() and not any(words.search(t) for t in texts)]
        if absent:
            effect = {"macOS": "macOS refuses to open an unsigned download" + (" and does not install updates for it" if self.updates and electron else ""), "Windows": "Windows shows the SmartScreen warning"}
            self.report.add("MEDIUM" if "macOS" in absent else "LOW", "signing-not-found", releases[0], 0, f"A workflow builds for {' and '.join(absent)}, but nothing in the workflows, scripts, or configuration signs the result. " + ". ".join(effect[a] for a in absent) + ". If signing happens elsewhere, write that down here with `apei-allow`.",
                            allow_in=(self.desktop.text(releases[0]) or "").splitlines())

    def entitlements(self, name):
        try:
            value = plistlib.loads((self.desktop.root / name).read_bytes())
        except Exception:
            return self.report.skip(name, "not a readable property list")
        if not isinstance(value, dict):
            return None
        text = self.desktop.text(name) or ""
        self.report.checked += 1
        on = {k.rsplit(".", 1)[-1] for k, v in value.items() if v is True}
        if "get-task-allow" in on and not re.search(r"(?i)debug|dev", name):
            self.add("HIGH", "not-notarized", name, text, "get-task-allow", "`get-task-allow` lets a debugger into the app, and Apple refuses to notarize it. Remove it from the release entitlements.")
        if {"allow-dyld-environment-variables", "disable-library-validation"} <= on:
            self.add("MEDIUM", "code-injection", name, text, "allow-dyld-environment-variables", "With these two entitlements together any program can load its own library into your signed app through an environment variable, and gets the app's permissions: camera, files, keychain. Remove `allow-dyld-environment-variables`; hardly any app needs it.")
        return None


def as_dict(value):
    return value if isinstance(value, dict) else {}
