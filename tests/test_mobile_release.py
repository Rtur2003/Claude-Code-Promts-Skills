"""Tests for plugins/apei-apps/skills/mobile-release. Files are built in a temporary folder; nothing is built or started."""

import contextlib
import importlib.util
import json
import os
import struct
import sys
import unittest
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import ROOT, TempCase, call_main, write  # noqa: E402

SKILLS = ROOT / "plugins" / "apei-apps" / "skills"
sys.dont_write_bytecode = True


def load_app(skill, script):
    """A script of the apei-apps pack with the modules next to it. Helper names are the same in no two skills."""
    folder = SKILLS / skill / "scripts"
    spec = importlib.util.spec_from_file_location(f"apps_{script}", folder / f"{script}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(folder))
    sys.modules[script] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(folder))
    return module


class AppCase(TempCase):
    """check() writes files, runs the script on the folder, and gives {(severity, rule)} pairs."""
    tool = None

    @contextlib.contextmanager
    def inside(self):
        before = Path.cwd()
        os.chdir(self.root)
        try:
            yield
        finally:
            os.chdir(before)

    def check(self, files, *args):
        write(self.root, files)
        with self.inside():
            code, output = call_main(self.tool, *args, "--format", "json")
        self.data = json.loads(output)
        self.found = {(f["severity"], f["rule"]) for f in self.data["findings"]}
        self.output = output
        return code

    def rule(self, name):
        return [f for f in self.data["findings"] if f["rule"] == name]


tool = load_app("mobile-release", "check_mobile")
MANIFEST = '<?xml version="1.0" encoding="utf-8"?>\n<manifest xmlns:android="http://schemas.android.com/apk/res/android" xmlns:tools="http://schemas.android.com/tools">\n{before}<application android:label="A" android:allowBackup="false" {attributes}>\n{body}\n</application></manifest>\n'
GRADLE = 'plugins { id("com.android.application") }\nandroid {\n    namespace = "a.b"\n    defaultConfig {\n        applicationId = "a.b"\n        targetSdk = 36\n        versionCode = 7\n    }\n}\n'
MAIN = "app/src/main/AndroidManifest.xml"


def manifest(body="", attributes="", before=""):
    return MANIFEST.format(body=body, attributes=attributes, before=before)


def plist(body):
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>\n<key>CFBundlePackageType</key><string>APPL</string>\n<key>ITSAppUsesNonExemptEncryption</key><false/><key>UILaunchScreen</key><dict/>\n{body}\n</dict></plist>\n'


def pbxproj(settings="IPHONEOS_DEPLOYMENT_TARGET = 17.0;", more=""):
    return ("// !$*UTF8*$!\n{ archiveVersion = 1; objects = {\n"
            "P /* Project */ = {isa = PBXProject; buildConfigurationList = L1; targets = (T); };\n"
            "L1 = {isa = XCConfigurationList; buildConfigurations = (C1); };\nC1 = {isa = XCBuildConfiguration; buildSettings = {SDKROOT = iphoneos; }; name = Release; };\n"
            "T /* App */ = {isa = PBXNativeTarget; buildConfigurationList = L2; name = App; productType = \"com.apple.product-type.application\"; };\n"
            f"L2 = {{isa = XCConfigurationList; buildConfigurations = (C2); }};\nC2 = {{isa = XCBuildConfiguration; buildSettings = {{\n{settings}\n}}; name = Release; }};\n{more}\n}}; rootObject = P; }}\n")


def library(align):
    """The head of a 64-bit ELF file with one loadable segment."""
    head = b"\x7fELF" + bytes([2, 1, 1]) + bytes(9) + struct.pack("<HHIQQQIHHHHHH", 3, 183, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    return head + struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, 100, 100, align)


class MobileCase(AppCase):
    tool = tool


class Android(MobileCase):
    def test_target_sdk(self):
        self.assertEqual(self.check({"app/build.gradle.kts": GRADLE.replace("36", "35"), MAIN: manifest()}), 1)
        self.assertIn(("HIGH", "target-sdk-too-low"), self.found)
        self.assertEqual(self.check({"app/build.gradle.kts": GRADLE}), 0)
        self.assertFalse(self.found)

    def test_target_sdk_behind_a_name(self):
        groovy = "apply plugin: 'com.android.application'\nandroid {\n  defaultConfig {\n    applicationId 'a.b'\n    targetSdkVersion {}\n  }\n}\n"
        for expression, extra in (("rootProject.ext.target", {"build.gradle": "ext {\n  target = 34\n}\n"}), ("libs.versions.target.sdk.get().toInteger()", {"gradle/libs.versions.toml": '[versions]\ntarget-sdk = "34"\n'})):
            with self.subTest(expression):
                self.check({"app/build.gradle": groovy.replace("{}", expression, 1), MAIN: manifest(), **extra})
                self.assertIn("targetSdk 34", self.output)
        self.check({"app/build.gradle": groovy.replace("{}", "flutter.targetSdkVersion", 1)})
        self.assertFalse(self.found)
        self.assertIn("not determined", self.output)

    def test_new_block_syntax_and_wear(self):
        block = GRADLE.replace("targetSdk = 36", "targetSdk { version = release(35) }")
        self.check({"app/build.gradle.kts": block, MAIN: manifest(before='<uses-feature android:name="android.hardware.type.watch"/>')})
        self.assertFalse(self.rule("target-sdk-too-low"))
        self.check({MAIN: manifest()})
        self.assertTrue(self.rule("target-sdk-too-low"))

    def test_comment_and_lint_setting_are_not_the_target(self):
        self.check({"app/build.gradle.kts": GRADLE + "// targetSdk = 30\nandroid { lint.targetSdk = 30\n testOptions { targetSdk = 30 } }\n"})
        self.assertFalse(self.found)

    def test_exported_components(self):
        body = ('<provider android:name=".Data" android:authorities="x" android:exported="true"/>\n<service android:name=".Work" android:exported="true"/>\n'
                '<receiver android:name=".Hook" android:exported="true"><intent-filter><action android:name="a.b.HOOK"/></intent-filter></receiver>\n'
                '<activity android:name=".Later"><intent-filter><action android:name="a.b.LATER"/></intent-filter></activity>')
        self.check({"app/build.gradle.kts": GRADLE, MAIN: manifest(body), "app/src/main/java/a/Data.kt": "class Data : ContentProvider()"})
        self.assertEqual({("HIGH", "exported-component"), ("MEDIUM", "exported-component"), ("HIGH", "exported-missing")}, self.found)

    def test_ordinary_components_stay_quiet(self):
        body = ('<activity android:name=".Main" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity>\n'
                '<service android:name=".Tile" android:exported="true" android:permission="android.permission.BIND_QUICK_SETTINGS_TILE"/>\n'
                '<receiver android:name=".Boot" android:exported="true"><intent-filter><action android:name="android.intent.action.BOOT_COMPLETED"/></intent-filter></receiver>\n'
                '<provider android:name=".Checked" android:authorities="x" android:exported="true"/>\n<service android:name=".Inner" android:exported="false"/>')
        self.check({"app/build.gradle.kts": GRADLE, MAIN: manifest(body), "app/src/main/java/a/Checked.kt": "class Checked { fun q() { if (callingPackage != OWN) throw SecurityException() } }"})
        self.assertFalse(self.found)

    def test_weak_permission(self):
        level = '<permission android:name="a.b.USE" {}/>\n'
        body = '<service android:name=".S" android:exported="true" android:permission="a.b.USE"/>'
        self.check({MAIN: manifest(body, before=level.format(""))})
        self.assertIn(("MEDIUM", "weak-permission"), self.found)
        self.check({MAIN: manifest(body, before=level.format('android:protectionLevel="signature"'))})
        self.assertFalse(self.found)

    def test_debuggable_fixture(self):
        """A module that only exists for tests is not the app in the store."""
        self.check({"a11y-fixture/src/main/AndroidManifest.xml": manifest(attributes='android:debuggable="true"')})
        self.assertEqual({"MEDIUM"}, {f["severity"] for f in self.rule("debuggable-release")})

    def test_cleartext_and_certificates(self):
        self.check({MAIN: manifest(attributes='android:usesCleartextTraffic="true" android:debuggable="true"')})
        self.assertEqual({("MEDIUM", "cleartext-traffic"), ("HIGH", "debuggable-release")}, self.found)
        rules = '<network-security-config>\n{}\n<debug-overrides><trust-anchors><certificates src="user"/></trust-anchors></debug-overrides></network-security-config>'
        xml = "app/src/main/res/xml/net.xml"
        self.check({MAIN: manifest(attributes='android:networkSecurityConfig="@xml/net"'), xml: rules.format('<domain-config cleartextTrafficPermitted="true"><domain>localhost</domain><domain>10.0.2.2</domain></domain-config>')})
        self.assertFalse(self.found)
        self.check({xml: rules.format('<base-config cleartextTrafficPermitted="true"><trust-anchors><certificates src="user"/></trust-anchors></base-config>')})
        self.assertEqual({("MEDIUM", "cleartext-traffic"), ("MEDIUM", "user-certificates")}, self.found)

    def test_debug_manifest_does_not_count(self):
        self.check({MAIN: manifest(), "app/src/debug/AndroidManifest.xml": manifest(attributes='android:usesCleartextTraffic="true" android:debuggable="true"')})
        self.assertFalse(self.found)

    def test_backup_of_encrypted_preferences(self):
        with_backup = manifest().replace('android:allowBackup="false"', "")
        code = {"app/src/main/java/a/Store.kt": "import androidx.security.crypto.EncryptedSharedPreferences\nval p = EncryptedSharedPreferences.create()"}
        self.check({"app/build.gradle.kts": GRADLE, MAIN: with_backup, **code})
        self.assertIn(("MEDIUM", "backup-exposes-data"), self.found)
        self.check({MAIN: with_backup.replace("<application", '<application android:dataExtractionRules="@xml/rules"'), "app/src/main/res/xml/rules.xml": '<data-extraction-rules><cloud-backup><exclude domain="sharedpref" path="s.xml"/></cloud-backup></data-extraction-rules>'})
        self.assertFalse(self.found)

    def test_permission_that_no_code_names(self):
        ask = '<uses-permission android:name="android.permission.{}"/>\n'
        self.check({MAIN: manifest(before=ask.format("READ_SMS") + ask.format("CAMERA") + ask.format("INTERNET"))})
        self.assertEqual({("MEDIUM", "permission-not-used"), ("LOW", "permission-not-used"), ("LOW", "play-declaration")}, self.found)
        self.check({"app/src/main/java/a/M.kt": "val p = arrayOf(Manifest.permission.READ_SMS, Manifest.permission.CAMERA)"})
        self.assertEqual({("LOW", "play-declaration")}, self.found)  # READ_SMS needs a form at Google; CAMERA does not

    def test_native_libraries(self):
        write(self.root, {"app/build.gradle.kts": GRADLE})
        for name, align, wrong in (("arm64-v8a", 0x1000, True), ("arm64-v8a", 0x4000, False), ("armeabi-v7a", 0x1000, False)):
            path = self.root / "app" / "libs" / name / "libx.so"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(library(align))
            self.check({})
            self.assertEqual(bool(self.rule("page-size-16k")), wrong, (name, align))
            path.unlink()
        native = GRADLE.replace("defaultConfig {", 'ndkVersion = "26.1.10909125"\n    externalNativeBuild { cmake { path = file("CMakeLists.txt") } }\n    defaultConfig {')
        self.check({"app/build.gradle.kts": native, "app/CMakeLists.txt": "project(x)"})
        self.assertIn(("MEDIUM", "page-size-16k"), self.found)
        self.check({"app/CMakeLists.txt": 'target_link_options(x PRIVATE "-Wl,-z,max-page-size=16384")'})
        self.assertFalse(self.found)

    def test_built_bundle(self):
        for align, code in ((0x1000, 1), (0x4000, 0)):
            with zipfile.ZipFile(self.root / "app.aab", "w") as archive:
                archive.writestr("base/lib/arm64-v8a/libx.so", library(align))
            self.assertEqual(self.check({}, "app.aab"), code)
        (self.root / "bad.apk").write_bytes(b"no zip")
        self.assertEqual(self.check({}, "bad.apk"), 2)

    def test_signing_secrets(self):
        secret = "Tr0ub" + "4dor-9"
        signing = GRADLE + 'android {\n signingConfigs {\n  create("release") {\n   storePassword = "%s"\n  }\n  getByName("debug") {\n   storePassword = "android1x"\n  }\n }\n}\n'
        self.check({"app/build.gradle.kts": signing % secret, "key.properties": f"storePassword={secret}\n", "release.jks": "x", "debug.keystore": "x"})
        self.assertEqual(len(self.rule("signing-secret")), 3)
        self.assertNotIn(secret, self.output)
        for name in ("key.properties", "release.jks"):
            (self.root / name).unlink()
        self.check({"app/build.gradle.kts": signing.replace('"%s"', 'System.getenv("STORE_PASSWORD")')})
        self.assertFalse(self.found)

    def test_app_links(self):
        view = '<activity android:name=".M" android:exported="true"><intent-filter android:autoVerify="true"><action android:name="android.intent.action.VIEW"/><category android:name="android.intent.category.DEFAULT"/>{}<data android:scheme="https" android:host="a.example"/></intent-filter></activity>'
        self.check({MAIN: manifest(view.format(""))})
        self.assertIn(("MEDIUM", "link-not-verified"), self.found)
        links = [{"relation": ["x"], "target": {"namespace": "android_app", "package_name": "a.b", "sha256_cert_fingerprints": [":".join(["AB"] * 32)]}}]
        self.check({MAIN: manifest(view.format('<category android:name="android.intent.category.BROWSABLE"/>')), "app/build.gradle.kts": GRADLE, "web/.well-known/assetlinks.json": json.dumps(links)})
        self.assertFalse(self.found)
        self.assertIn("a.example", self.output)
        links[0]["target"]["sha256_cert_fingerprints"] = ["YOUR_FINGERPRINT"]
        self.check({"web/.well-known/assetlinks.json": json.dumps(links)})
        self.assertIn(("HIGH", "link-file-invalid"), self.found)

    def test_https_link_without_verification(self):
        """The usual slip: the filter is right and only autoVerify is missing."""
        view = '<activity android:name=".M" android:exported="true"><intent-filter {}><action android:name="android.intent.action.VIEW"/><category android:name="android.intent.category.DEFAULT"/><category android:name="android.intent.category.BROWSABLE"/><data android:scheme="{}" android:host="{}"/></intent-filter></activity>'
        shop = {"app/build.gradle.kts": GRADLE.replace('"a.b"', '"com.myshop.app"')}
        self.check({MAIN: manifest(view.format("", "https", "www.myshop.com")), **shop})
        self.assertEqual({("MEDIUM", "link-not-verified")}, self.found)
        for verify, scheme, host in (('android:autoVerify="true"', "https", "www.myshop.com"), ("", "myshop", "www.myshop.com"), ("", "https", "www.youtube.com"), ("", "https", "*")):  # a client for another site cannot verify it
            with self.subTest(verify=verify, scheme=scheme, host=host):
                self.check({MAIN: manifest(view.format(verify, scheme, host))})
                self.assertFalse(self.found)

    def code(self, text, name="app/src/main/java/a/M.kt", target=36, **files):
        self.check({MAIN: manifest(), "app/build.gradle.kts": GRADLE.replace("36", str(target)), name: text, **files})
        return self.found

    def test_pending_intent(self):
        call = "fun f() = PendingIntent.getActivity(this, 0, intent, {})"
        for flags in ("0", "PendingIntent.FLAG_UPDATE_CURRENT", "FLAG_ONE_SHOT or FLAG_UPDATE_CURRENT"):
            self.assertEqual({("HIGH", "pending-intent")}, self.code(call.format(flags)), flags)
        for flags in ("PendingIntent.FLAG_IMMUTABLE", "FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE", "flags", "pendingFlags(0)"):
            self.assertFalse(self.code(call.format(flags)), flags)
        self.assertFalse(self.code("fun f() = if (Build.VERSION.SDK_INT >= 23) a() else\n " + call.format("0")[10:]))

    def test_certificates_in_code(self):
        web = "class W : WebViewClient() { override fun onReceivedSslError(v: WebView, h: SslErrorHandler, e: SslError) { %s } }"
        self.assertEqual({("HIGH", "certificate-check-off")}, self.code(web % "h.proceed()"))
        self.assertFalse(self.code(web % "h.cancel()"))
        self.assertFalse(self.code(web % "if (trusted(e)) h.proceed() else h.cancel()"))
        trust = "class T implements X509TrustManager { public void checkServerTrusted(X509Certificate[] c, String a) throws CertificateException { %s } }"
        self.assertEqual({("HIGH", "certificate-check-off")}, self.code(trust % "", "app/src/main/java/a/T.java"))
        self.assertFalse(self.code(trust % "real.checkServerTrusted(c, a);", "app/src/main/java/a/T.java"))
        dart = "final c = HttpClient()..badCertificateCallback = (cert, host, port) => %s;"
        self.assertEqual({("HIGH", "certificate-check-off")}, self.code(dart % "true", "lib/net.dart"))
        self.assertFalse(self.code(dart % "cert.pem == pinned", "lib/net.dart"))

    def test_foreground_service(self):
        service = '<service android:name=".Track" android:exported="false" {}/>'
        ask = '<uses-permission android:name="android.permission.FOREGROUND_SERVICE"/>\n'
        code = {"app/build.gradle.kts": GRADLE, "app/src/main/java/a/Track.kt": "class Track : Service() { fun go() { startForeground(1, n) } }"}
        self.check({MAIN: manifest(service.format(""), before=ask), **code})
        self.assertEqual({("HIGH", "foreground-service")}, self.found)
        kind = service.format('android:foregroundServiceType="mediaPlayback"')
        self.check({MAIN: manifest(kind, before=ask)})
        self.assertEqual({("HIGH", "foreground-service")}, self.found)
        self.assertIn("FOREGROUND_SERVICE_MEDIA_PLAYBACK", self.output)
        self.check({MAIN: manifest(kind, before=ask + ask.replace("SERVICE", "SERVICE_MEDIA_PLAYBACK"))})
        self.assertFalse(self.found)
        self.check({MAIN: manifest(service.format(""), before=ask), "app/build.gradle.kts": GRADLE.replace("36", "33")})
        self.assertNotIn(("HIGH", "foreground-service"), self.found)

    def test_test_ads(self):
        data = '<meta-data android:name="com.google.android.gms.ads.APPLICATION_ID" android:value="ca-app-pub-{}~3347511713"/>'
        self.check({MAIN: manifest(data.format("3940256099942544"))})
        self.assertEqual({("MEDIUM", "test-ads")}, self.found)
        self.check({MAIN: manifest(data.format("1234567890123456"))})
        self.assertFalse(self.found)

    def test_proguard(self):
        rules = GRADLE + 'android { buildTypes { release {\n proguardFiles(getDefaultProguardFile("proguard-android.txt"), "proguard-rules.pro")\n} } }\n'
        self.check({"app/build.gradle.kts": rules, "gradle/libs.versions.toml": '[versions]\nagp = "9.5.0"\n'})
        self.assertEqual({("MEDIUM", "proguard-file-missing"), ("MEDIUM", "proguard-default-removed")}, self.found)
        self.check({"app/build.gradle.kts": rules.replace("proguard-android.txt", "proguard-android-optimize.txt"), "app/proguard-rules.pro": ""})
        self.assertFalse(self.found)


class Apple(MobileCase):
    PROJECT = "ios/App.xcodeproj/project.pbxproj"

    def test_usage_text_missing(self):
        code = "import AVFoundation\n// requestWhenInUseAuthorization()\nfunc go() { AVCaptureDevice.requestAccess(for: .video) { _ in } }\n"
        self.assertEqual(self.check({self.PROJECT: pbxproj(), "ios/App/Info.plist": plist(""), "ios/App/A.swift": code}), 1)
        self.assertEqual([f["line"] for f in self.rule("usage-text-missing")], [3])
        text = "<key>NSCameraUsageDescription</key><string>Scan the code on a ticket.</string>"
        self.assertEqual(self.check({"ios/App/Info.plist": plist(text)}), 0)
        (self.root / "ios/App/Info.plist").unlink()
        self.check({self.PROJECT: pbxproj('IPHONEOS_DEPLOYMENT_TARGET = 17.0; INFOPLIST_KEY_NSCameraUsageDescription = "Scan a ticket."; INFOPLIST_KEY_ITSAppUsesNonExemptEncryption = NO;')})
        self.assertFalse(self.found)

    def test_info_plist_with_another_name(self):
        text = "<key>NSCameraUsageDescription</key><string>Scan the code on a ticket.</string>"
        self.check({self.PROJECT: pbxproj('IPHONEOS_DEPLOYMENT_TARGET = 17.0; INFOPLIST_FILE = "$(SRCROOT)/Brand/Client.plist";'), "ios/Brand/Client.plist": plist(text), "ios/App/A.swift": "func go() { AVCaptureDevice.requestAccess(for: .video) { _ in } }\n"})
        self.assertFalse(self.found)

    def test_vague_and_empty_text(self):
        self.check({"App/Info.plist": plist("<key>NSCameraUsageDescription</key><string>TODO</string>\n<key>NSMicrophoneUsageDescription</key><string></string>")})
        self.assertEqual({("MEDIUM", "usage-text-vague"), ("MEDIUM", "usage-text-empty")}, self.found)

    def test_transport_security(self):
        ats = "<key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/>{}</dict>"
        self.check({"App/Info.plist": plist(ats.format(""))})
        self.assertIn(("MEDIUM", "cleartext-traffic"), self.found)
        self.check({"App/Info.plist": plist(ats.format("<key>NSAllowsLocalNetworking</key><true/>"))})
        self.assertFalse(self.found)

    def test_required_reason(self):
        files = {self.PROJECT: pbxproj(more='F = {isa = PBXFileReference; path = PrivacyInfo.xcprivacy; };'), "ios/App/Info.plist": plist(""), "ios/App/A.swift": 'let x = UserDefaults.standard\n#if os(macOS)\nlet up = ProcessInfo.processInfo.systemUptime\n#endif\nlet s = "volumeTotalCapacityKey"\n'}
        self.check(files)
        self.assertEqual(len(self.rule("privacy-reason-missing")), 1)
        entry = "<key>NSPrivacyAccessedAPITypes</key><array><dict><key>NSPrivacyAccessedAPIType</key><string>NSPrivacyAccessedAPICategoryUserDefaults</string><key>NSPrivacyAccessedAPITypeReasons</key><array><string>{}</string></array></dict></array>"
        self.check({"ios/App/PrivacyInfo.xcprivacy": plist(entry.format("CA92.1"))})
        self.assertFalse(self.found)
        self.check({"ios/App/PrivacyInfo.xcprivacy": plist(entry.format("C617.1"))})
        self.assertIn(("HIGH", "privacy-reason-invalid"), self.found)

    def test_manifest_outside_the_target(self):
        self.check({self.PROJECT: pbxproj(), "ios/App/Info.plist": plist(""), "ios/PrivacyInfo.xcprivacy": plist("")})
        self.assertIn(("MEDIUM", "privacy-manifest-not-in-target"), self.found)

    def test_deployment_target(self):
        self.check({self.PROJECT: pbxproj("IPHONEOS_DEPLOYMENT_TARGET = 12.0;"), "ios/App/Info.plist": plist(""), "ios/Podfile": "platform :ios, '11.0'\n"})
        self.assertEqual({("HIGH", "ios-target-too-low"), ("MEDIUM", "ios-target-too-low")}, self.found)
        self.check({self.PROJECT: pbxproj("IPHONEOS_DEPLOYMENT_TARGET = 12.0; SDKROOT = macosx;"), "ios/Podfile": "platform :ios, min_ios_version\n"})
        self.assertFalse(self.found)

    def test_entitlements_and_site_file(self):
        self.check({"App/A.entitlements": plist("<key>com.apple.developer.associated-domains</key><array><string>applinks:a.example?mode=developer</string></array>"), "web/apple-app-site-association": '{"applinks": {"details": [{"appIDs": ["com.a.b"]}]}}'})
        self.assertEqual({("MEDIUM", "link-not-verified"), ("HIGH", "link-file-invalid")}, self.found)
        self.check({"App/A.entitlements": plist("<key>com.apple.developer.associated-domains</key><array><string>applinks:a.example</string></array>"), "web/apple-app-site-association": '{"applinks": {"details": [{"appIDs": ["ABCDE12345.com.a.b"]}]}}'})
        self.assertFalse(self.found)

    def test_texts_in_one_language(self):
        text = plist("<key>NSCameraUsageDescription</key><string>Scan the code on a ticket.</string>")
        self.check({self.PROJECT: pbxproj(), "ios/App/Info.plist": text, "ios/App/en.lproj/L.strings": "", "ios/App/tr.lproj/L.strings": ""})
        self.assertIn(("LOW", "usage-text-not-localized"), self.found)
        self.check({"ios/App/tr.lproj/InfoPlist.strings": ""})
        self.assertFalse(self.found)

    def test_broken_files_are_not_a_pass(self):
        self.assertEqual(self.check({"App/Info.plist": "<plist><dict>"}), 2)
        self.assertEqual(self.check({"App/Info.plist": plist(""), self.PROJECT: "{ objects = { A = {"}), 2)


class WithoutXcodeProject(MobileCase):
    """XcodeGen, Tuist, and an Info.plist alone: "no .xcodeproj" is no clean project."""
    CODE = "import AVFoundation\nimport UIKit\nfunc go() { AVCaptureDevice.requestAccess(for: .video) { _ in }; UserDefaults.standard.set(1, forKey: \"a\") }\n"
    BAD = {("HIGH", "usage-text-missing"), ("HIGH", "privacy-reason-missing"), ("HIGH", "ios-target-too-low")}
    TEXT = "NSCameraUsageDescription"

    def test_xcodegen(self):
        spec = "name: App\noptions:\n  deploymentTarget:\n    iOS: '{}'\ntargets:\n  App:\n    type: application\n    platform: iOS\n    sources: [App]\n    info:\n      path: App/Info.plist\n      properties:\n        ITSAppUsesNonExemptEncryption: false\n        {}\n"
        self.assertEqual(self.check({"project.yml": spec.format("12.0", "CFBundleName: App"), "App/A.swift": self.CODE}), 1)
        self.assertEqual(self.BAD, self.found)
        reasons = plist("<key>NSPrivacyAccessedAPITypes</key><array><dict><key>NSPrivacyAccessedAPIType</key><string>NSPrivacyAccessedAPICategoryUserDefaults</string><key>NSPrivacyAccessedAPITypeReasons</key><array><string>CA92.1</string></array></dict></array>")
        good = {"project.yml": spec.format("17.0", self.TEXT + ": Scan the code on a ticket."), "App/PrivacyInfo.xcprivacy": reasons}
        self.assertEqual(self.check(good), 0)
        self.assertFalse(self.found)
        self.check({"project.yml": "include: [targets.yml]\n", "targets.yml": spec.format("12.0", "CFBundleName: App")})
        self.assertIn(("HIGH", "ios-target-too-low"), self.found)
        self.assertEqual(self.check({"project.yml": "targets: {a: [\n"}), 2)

    def test_tuist(self):
        spec = 'import ProjectDescription\nlet project = Project(name: "App", targets: [.target(name: "App", destinations: .iOS, product: .app, bundleId: "a.b", deploymentTargets: .iOS("{}"), infoPlist: .extendingDefault(with: ["ITSAppUsesNonExemptEncryption": false, "{}": "Scan the code on a ticket."]), sources: ["Sources/**"])])\n'
        self.check({"Project.swift": spec.format("12.0", "CFBundleName"), "Sources/A.swift": self.CODE})
        self.assertEqual(self.BAD, self.found)
        self.check({"Project.swift": spec.format("17.0", self.TEXT)})
        self.assertEqual({("HIGH", "privacy-reason-missing")}, self.found)

    def test_only_an_info_plist(self):
        self.assertEqual(self.check({"App/Info.plist": plist(""), "App/A.swift": self.CODE}), 1)
        self.assertEqual({("HIGH", "usage-text-missing"), ("HIGH", "privacy-reason-missing")}, self.found)
        self.assertIn("no Xcode project", self.data["not_checked"][0]["reason"])
        self.assertEqual(self.check({"App/A.swift": "import UIKit\n"}), 2)  # nothing wrong, but the build settings are not known

    def test_only_code(self):
        app = "import UIKit\n@main\nclass D: UIResponder, UIApplicationDelegate {}\n"
        self.assertEqual(self.check({"App/D.swift": app, "project.gradle": ""}), 2)
        self.assertTrue(self.data["not_checked"])
        self.check({"Package.swift": "import PackageDescription\n"})
        self.assertFalse(self.data["not_checked"])

    def test_committed_project_wins(self):
        self.assertEqual(self.check({"project.yml": "targets:\n  App:\n    type: application\n    platform: iOS\n    deploymentTarget: '12.0'\n", "App.xcodeproj/project.pbxproj": pbxproj(), "App/Info.plist": plist("")}), 0)


def png(alpha, size=1024):
    """A picture in one color; one pixel has the given alpha value."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    row = b"\x01" + b"\x09\x09\x09\xff" + b"\0\0\0\0" * (size - 1)  # filter 1: each pixel is the difference to the one before
    last = b"\x00" + b"\x09\x09\x09" + bytes([alpha]) + b"\x09\x09\x09\xff" * (size - 1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * (size - 1) + last)) + chunk(b"IEND", b"")


class StoreReview(MobileCase):
    PROJECT = Apple.PROJECT

    def test_icon(self):
        folder = "ios/App/Assets.xcassets/AppIcon.appiconset/"
        listed = {self.PROJECT: pbxproj(), "ios/App/Info.plist": plist(""), folder + "Contents.json": json.dumps({"images": [{"size": "1024x1024", "idiom": "universal", "platform": "ios", "filename": "a.png"}]})}
        self.check(listed)
        self.assertEqual({("HIGH", "store-icon")}, self.found)  # the file is missing
        for alpha, bad in ((0, True), (255, False)):
            (self.root / folder / "a.png").write_bytes(png(alpha))
            self.check({})
            self.assertEqual({("HIGH", "store-icon")} if bad else set(), self.found)

    def test_login_with_a_second_choice(self):
        pubspec = "name: a\ndependencies:\n  google_sign_in: ^7.0.0\n"
        base = {self.PROJECT: pbxproj(), "ios/App/Info.plist": plist("")}
        self.check({**base, "pubspec.yaml": pubspec})
        self.assertEqual({("MEDIUM", "login-choice")}, self.found)
        self.check({"pubspec.yaml": pubspec + "  sign_in_with_apple: ^7.0.0\n"})
        self.assertFalse(self.found)

    def test_background_mode_and_launch_screen(self):
        modes = "<key>UIBackgroundModes</key><array><string>location</string></array>"
        self.check({self.PROJECT: pbxproj(), "ios/App/Info.plist": plist(modes)})
        self.assertEqual({("MEDIUM", "background-mode-unused")}, self.found)
        self.check({"ios/App/L.swift": "let m = CLLocationManager()\n"})
        self.assertFalse(self.found)
        self.check({"ios/App/Info.plist": plist(modes).replace("<key>UILaunchScreen</key><dict/>", "")})
        self.assertEqual({("MEDIUM", "launch-screen-missing")}, self.found)

    def test_packages_of_another_app(self):
        files = {self.PROJECT: pbxproj(), "ios/App/Info.plist": plist(""), "other/pubspec.yaml": "dependencies:\n  camera: ^1.0.0\n"}
        self.check(files)
        self.assertFalse(self.found)
        self.check({"pubspec.yaml": files["other/pubspec.yaml"]})
        self.assertEqual({("MEDIUM", "usage-text-missing")}, self.found)


class CrossPlatform(MobileCase):
    def expo(self, **values):
        return json.dumps({"expo": {"name": "a", **values}}, indent=1)

    def test_expo(self):
        secret = "q9Zk" * 6
        build = ["expo-build-properties", {"android": {"targetSdkVersion": 35, "usesCleartextTraffic": True}, "ios": {"deploymentTarget": "12.0"}}]
        self.check({"app.json": self.expo(plugins=[build], extra={"stripeSecret": secret, "apiUrl": "https://a.example"}, ios={"infoPlist": {"NSCameraUsageDescription": "Camera"}})})
        self.assertEqual({("HIGH", "target-sdk-too-low"), ("MEDIUM", "cleartext-traffic"), ("HIGH", "ios-target-too-low"), ("HIGH", "secret-in-app"), ("MEDIUM", "usage-text-vague")}, self.found)
        self.assertNotIn(secret, self.output)
        self.assertEqual(self.check({"app.json": self.expo(plugins=["expo-router"], extra={"eas": {"projectId": "0c9b"}})}), 0)
        self.assertFalse(self.found)

    def test_expo_links_and_prebuild(self):
        rule = {"action": "VIEW", "data": [{"scheme": "https", "host": "shop.example"}], "category": ["BROWSABLE", "DEFAULT"]}
        self.assertEqual(self.check({"app.json": self.expo(android={"intentFilters": [rule]})}), 0)
        self.assertEqual({("MEDIUM", "link-not-verified")}, self.found)
        self.assertIn("expo prebuild", self.output)  # what it writes was not checked, and the report says so
        self.check({"app.json": self.expo(android={"intentFilters": [{**rule, "autoVerify": True}]})})
        self.assertFalse(self.found)

    def test_version_against_a_release(self):
        write(self.root, {"pubspec.yaml": "name: a\nversion: 1.2.0+14\n", "app/build.gradle.kts": GRADLE})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.git("tag", "v1")
        self.assertEqual(self.check({"pubspec.yaml": "name: a\nversion: 1.3.0+14\n", "app/build.gradle.kts": GRADLE.replace("= 7", "= 8")}, "--released", "v1"), 1)
        self.assertEqual([f["path"] for f in self.rule("version-not-raised")], ["pubspec.yaml"])
        self.assertEqual(self.check({}, "--base", "main"), 0)
        self.assertEqual(self.check({"app/build.gradle.kts": GRADLE.replace("= 7", "= 6")}, "--base", "main"), 1)
        self.assertEqual(self.check({}, "--released", "nope"), 2)

    def test_base_shows_only_new_lines(self):
        old = GRADLE.replace("36", "34")
        write(self.root, {"app/build.gradle.kts": old, MAIN: manifest()})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.assertEqual(self.check({MAIN: manifest(attributes='\nandroid:usesCleartextTraffic="true"').replace("<application", "\n<application")}, "--base", "main"), 0)
        self.assertEqual({("MEDIUM", "cleartext-traffic")}, self.found)

    def test_nothing_here_and_odd_paths(self):
        self.assertEqual(self.check({"readme.txt": "x"}), 2)
        self.assertEqual(self.check({}, "no such folder"), 2)
        self.assertEqual(self.check({"meine App ü/app/build.gradle.kts": GRADLE.replace("36", "30")}, "meine App ü"), 1)

    def test_reason_accepts_a_finding(self):
        self.assertEqual(self.check({"app/build.gradle.kts": GRADLE.replace("        targetSdk = 36", "        // apei-allow: only on F-Droid\n        targetSdk = 34")}), 0)
        self.assertEqual(len(self.data["allowed"]), 1)

    def test_entities_in_xml_are_refused(self):
        self.assertEqual(self.check({MAIN: '<!DOCTYPE m [<!ENTITY a "b">]><manifest>&a;</manifest>'}), 2)


if __name__ == "__main__":
    unittest.main()
