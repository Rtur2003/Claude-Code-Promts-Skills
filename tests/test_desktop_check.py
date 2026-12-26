"""Tests for plugins/apei-apps/skills/desktop-check. Nothing is built or started."""

import datetime
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mobile_release import AppCase, load_app  # noqa: E402
from test_scripts import write  # noqa: E402

tool = load_app("desktop-check", "check_desktop")


def package(version="^45.1.0", **more):
    return json.dumps({"name": "a", "devDependencies": {"electron": version}, **more}, indent=1)


class DesktopCase(AppCase):
    tool = tool

    def electron(self, code, name="src/main.js", **files):
        """Findings for one script, without the project-wide hints."""
        self.check({"package.json": package(), name: code, "index.html": '<meta http-equiv="Content-Security-Policy" content="default-src \'self\'">', **files})
        self.found = {f for f in self.found if f[1] not in ("navigation-open", "ipc-sender", "no-csp")}
        return self.found


class Electron(DesktopCase):
    WINDOW = "const { BrowserWindow, app, shell, ipcMain } = require('electron')\nconst w = new BrowserWindow({ webPreferences: { preload: p, %s } })\n"

    def test_window_preferences(self):
        for setting, expected in (("nodeIntegration: true", ("HIGH", "node-integration")), ("contextIsolation: false", ("HIGH", "context-isolation-off")), ("webSecurity: false", ("HIGH", "web-security-off")),
                                  ("sandbox: false", ("MEDIUM", "sandbox-off")), ("allowRunningInsecureContent: true", ("MEDIUM", "insecure-content"))):
            with self.subTest(setting):
                self.assertEqual({expected}, self.electron(self.WINDOW % setting))
        for setting in ("nodeIntegration: false", "contextIsolation: true", "/* nodeIntegration: true */ sandbox: true", "title: 'nodeIntegration: true'"):
            with self.subTest(setting):
                self.assertFalse(self.electron(self.WINDOW % setting))

    def test_development_branch_does_not_count(self):
        code = "const { app } = require('electron')\nif (isDev) {\n  app.commandLine.appendSwitch('ignore-certificate-errors')\n}\nif (!app.isPackaged) app.commandLine.appendSwitch('remote-debugging-port', '1')\n"
        self.assertFalse(self.electron(code))
        self.assertEqual({("HIGH", "certificate-check-off")}, self.electron(code.replace("if (isDev) {", "{")))

    def test_open_external(self):
        start = "const { shell, ipcMain } = require('electron')\n"
        self.assertEqual({("HIGH", "open-external")}, self.electron(start + "ipcMain.on('open', (event, url) => { shell.openExternal(url) })\n"))
        self.assertEqual({("HIGH", "open-external")}, self.electron(start + "w.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' } })\n"))
        self.assertEqual({("MEDIUM", "open-external")}, self.electron(start + "function open (link) { shell.openExternal(link) }\n"))
        for code in ("shell.openExternal('https://a.example')", "const HELP_URL = x\nshell.openExternal(HELP_URL)", "shell.openExternal(`https://a.example/${id}`)",
                     "ipcMain.on('open', (event, url) => { if (new URL(url).protocol === 'https:') shell.openExternal(url) })", "function open (link) { if (!isAllowed(link)) return\n shell.openExternal(link) }",
                     "w.webContents.setWindowOpenHandler(({ url }) => { if (shouldOpen(url)) { void shell.openExternal(url) } return { action: 'deny' } })"):
            with self.subTest(code):
                self.assertFalse(self.electron(start + code))

    def test_preload(self):
        start = "const { contextBridge, ipcRenderer } = require('electron')\n"
        for value, expected in (("ipcRenderer", "HIGH"), ("{ ipc: ipcRenderer }", "HIGH"), ("{ ...ipcRenderer }", "HIGH"), ("{ send: ipcRenderer.send }", "HIGH"), ("{ send: (channel, data) => ipcRenderer.send(channel, data) }", "MEDIUM")):
            with self.subTest(value):
                self.assertEqual({(expected, "ipc-exposed")}, self.electron(start + f"contextBridge.exposeInMainWorld('api', {value})\n", "preload.js"))
        for value in ("{ save: (text) => ipcRenderer.invoke('save', text) }", "{ send: (channel, data) => { if (valid.includes(channel)) ipcRenderer.send(channel, data) } }"):
            with self.subTest(value):
                self.assertFalse(self.electron(start + f"contextBridge.exposeInMainWorld('api', {value})\n", "preload.js"))

    def test_certificates_and_plain_http(self):
        start = "const { app, session, BrowserWindow, autoUpdater } = require('electron')\n"
        self.assertEqual({("HIGH", "certificate-check-off")}, self.electron(start + "session.defaultSession.setCertificateVerifyProc((request, callback) => { callback(0) })\n"))
        self.assertFalse(self.electron(start + "session.defaultSession.setCertificateVerifyProc((request, callback) => { if (request.hostname === own) callback(0)\n else callback(-3) })\n"))
        self.assertEqual({("HIGH", "insecure-content"), ("HIGH", "update-over-http")}, self.electron(start + "win.loadURL('http://a.example')\nautoUpdater.setFeedURL({ url: 'http://u.example/feed' })\n"))
        self.assertFalse(self.electron(start + "win.loadURL('http://localhost:3000')\nautoUpdater.setFeedURL({ url: 'https://u.example/feed' })\n"))

    def test_project_hints(self):
        self.check({"package.json": package(), "main.js": "const { ipcMain, BrowserWindow } = require('electron')\nnew BrowserWindow({})\nipcMain.handle('read', async (event, name) => { return fs.readFile(name) })\n"})
        self.assertEqual({("LOW", "ipc-sender"), ("LOW", "navigation-open"), ("LOW", "no-csp"), ("MEDIUM", "ipc-any-file")}, self.found)
        self.check({"main.js": "const { ipcMain, BrowserWindow, session } = require('electron')\nconst w = new BrowserWindow({})\nw.webContents.on('will-navigate', stop)\n"
                               "ipcMain.handle('read', async (event, name) => { if (!trusted(event.senderFrame)) return null; return fs.readFile(name) })\nconst h = { 'Content-Security-Policy': ['default-src'] }\n"})
        self.assertFalse(self.found)

    def test_version_support(self):
        for version, expected in (("^45.0.0", None), ("43.2.1", None), ("^42.0.0", "MEDIUM"), ("~31.4.0", "HIGH")):
            with self.subTest(version):
                self.check({"package.json": package(version)})
                self.assertEqual({(expected, "electron-unsupported")} if expected else set(), self.found)
        self.check({"package.json": package("^42.0.0"), "package-lock.json": '{"packages": {"node_modules/electron": {\n      "version": "45.0.2"}}}'})
        self.assertFalse(self.found)
        self.check({"package.json": package("45.0.2")}, "--electron-latest", "48")
        self.assertEqual({("MEDIUM", "electron-unsupported")}, self.found)

    def test_old_list_says_so(self):
        class Later(datetime.date):
            @classmethod
            def today(cls):
                return cls(2027, 6, 1)
        with mock.patch.object(tool.datetime, "date", Later):
            self.check({"package.json": package()})
        self.assertIn("--electron-latest", self.output)

    def test_packager(self):
        self.check({"package.json": package(), "electron-builder.yml": "appId: a\npublish:\n  provider: generic\n  url: http://u.example/files\nwin:\n  verifyUpdateCodeSignature: false\nmac:\n  identity: null\n"})
        self.assertEqual({("HIGH", "update-over-http"), ("HIGH", "update-unsigned"), ("MEDIUM", "update-unsigned")}, self.found)
        self.check({"electron-builder.yml": "appId: a\npublish:\n  provider: generic\n  url: https://u.example/files\nwin:\n  target: nsis\nmac:\n  identity: Team\n"})
        self.assertFalse(self.found)


class Tauri(DesktopCase):
    def tauri(self, capability=None, conf=None, **files):
        conf = conf or {"productName": "a", "app": {"security": {"csp": "default-src 'self'"}}}
        files = {"src-tauri/tauri.conf.json": json.dumps(conf, indent=1), **files}
        files["src-tauri/capabilities/main.json"] = json.dumps({"identifier": "main", "windows": ["main"], **(capability or {"permissions": ["core:default"]})}, indent=1)
        self.check(files)
        return self.found

    def test_configuration(self):
        self.assertFalse(self.tauri())
        self.assertEqual({("MEDIUM", "no-csp")}, self.tauri(conf={"app": {"security": {"csp": None}}}))
        self.assertEqual({("MEDIUM", "csp-wide")}, self.tauri(conf={"app": {"security": {"csp": "script-src 'self' 'unsafe-eval'"}}}))
        csp = {"csp": "default-src 'self'"}
        self.assertEqual({("HIGH", "files-open")}, self.tauri(conf={"app": {"security": {**csp, "assetProtocol": {"enable": True, "scope": ["**"]}}}}))
        self.assertFalse(self.tauri(conf={"app": {"security": {**csp, "assetProtocol": {"enable": True, "scope": ["$APPDATA/images/**"]}}}}))
        updater = {"endpoints": ["http://u.example/{{target}}"], "pubkey": "", "dangerousInsecureTransportProtocol": True}
        self.assertEqual({("HIGH", "update-over-http"), ("HIGH", "update-unsigned")}, self.tauri(conf={"app": {"security": csp}, "bundle": {"createUpdaterArtifacts": True}, "plugins": {"updater": updater}}))
        self.assertFalse(self.tauri(conf={"app": {"security": csp}, "bundle": {"createUpdaterArtifacts": True}, "plugins": {"updater": {"endpoints": ["https://u.example/x"], "pubkey": "abc"}}}))

    def test_capabilities(self):
        for permission, expected in (({"identifier": "fs:scope", "allow": [{"path": "**"}]}, ("HIGH", "files-open")), ({"identifier": "fs:allow-read", "allow": ["$HOME/**"]}, ("MEDIUM", "files-open")),
                                     ({"identifier": "shell:allow-execute", "allow": [{"name": "run", "cmd": "sh", "args": True}]}, ("HIGH", "command-open")), ({"identifier": "shell:allow-execute", "allow": [{"name": "ff", "cmd": "ffmpeg", "args": True}]}, ("MEDIUM", "command-open")),
                                     ({"identifier": "http:default", "allow": [{"url": "https://*"}]}, ("LOW", "requests-open"))):
            with self.subTest(permission):
                self.assertEqual({expected}, self.tauri({"permissions": [permission]}))
        for permission in ({"identifier": "fs:scope", "allow": [{"path": "$APPDATA/**"}]}, {"identifier": "shell:allow-execute", "allow": [{"name": "v", "cmd": "sh", "args": ["-c", "date"]}]}, {"identifier": "http:default", "allow": [{"url": "https://api.a.example/*"}]}):
            with self.subTest(permission):
                self.assertFalse(self.tauri({"permissions": [permission]}))

    def test_remote_pages(self):
        for url, expected in (("https://*", "HIGH"), ("http://a.example", "HIGH"), ("https://*.a.example", "MEDIUM")):
            with self.subTest(url):
                self.assertEqual({(expected, "remote-access")}, self.tauri({"remote": {"urls": [url]}, "permissions": ["fs:allow-read-text-file"]}))
        for url in ("http://localhost:1420", "app://*", "https://a.example"):
            with self.subTest(url):
                self.assertFalse(self.tauri({"remote": {"urls": [url]}, "permissions": ["core:default"]}))

    def test_rust(self):
        code = "fn a() {{ let c = Client::builder(){}.build(); }}\n// danger_accept_invalid_certs(true)\n"
        self.assertEqual({("HIGH", "certificate-check-off")}, self.tauri(**{"src-tauri/src/net.rs": code.format(".danger_accept_invalid_certs(true)")}))
        self.assertFalse(self.tauri(**{"src-tauri/src/net.rs": code.format("")}))
        self.assertEqual({("MEDIUM", "certificate-check-off")}, self.tauri(**{"src-tauri/src/net.rs": "fn a(o: bool) { let mut c = Client::builder(); if o { c = c.danger_accept_invalid_certs(true); } }"}))

    def test_comments_in_json(self):
        self.assertEqual(self.check({"src-tauri/tauri.conf.json5": '{ // main\n "app": {"security": {"csp": "default-src \'self\'"}, "url": "https://x", }, }'}), 0)
        self.assertEqual(self.check({"src-tauri/tauri.conf.json": "{ nope"}), 2)


class Shipping(DesktopCase):
    """Signing, notarization, and updates that really arrive."""
    CSP = {"csp": "default-src 'self'"}

    def builder(self, text, **packages):
        data = json.loads(package())
        data["devDependencies"] = {**data.get("devDependencies", {}), "electron-builder": "^26.0.0", **packages}
        self.check({"package.json": json.dumps(data), "electron-builder.yml": "appId: a\n" + text})
        return self.found

    def test_update_needs_a_zip(self):
        self.assertEqual({("HIGH", "update-cannot-work")}, self.builder("forceCodeSigning: true\nmac:\n  target:\n    - target: dmg\n", **{"electron-updater": "6"}))
        for quiet in ("mac:\n  target: [dmg, zip]\n", "mac:\n  category: x\n"):
            self.assertFalse(self.builder("forceCodeSigning: true\n" + quiet, **{"electron-updater": "6"}))
        self.assertFalse(self.builder("mac:\n  target: dmg\n"))  # no updater, no problem
        write(self.root, {"src/updates.js": "const { autoUpdater } = require('electron-updater')\nif (process.platform === 'win32') autoUpdater.checkForUpdates()\n"})
        self.assertIn(("MEDIUM", "update-cannot-work"), self.builder("forceCodeSigning: true\nmac:\n  target: dmg\n", **{"electron-updater": "6"}))  # perhaps never on macOS
        write(self.root, {"src/updates.js": "const { autoUpdater } = require('electron-updater')\nautoUpdater.checkForUpdates() // every platform\n"})
        self.assertIn(("HIGH", "update-cannot-work"), self.builder("forceCodeSigning: true\nmac:\n  target: dmg\n", **{"electron-updater": "6"}))

    def test_notarization(self):
        for text in ("mac:\n  notarize: false\n", "mac:\n  hardenedRuntime: false\n", "mac:\n  sign:\n    hardenedRuntime: false\n"):
            with self.subTest(text):
                self.assertEqual({("MEDIUM", "not-notarized")}, self.builder(text))
        self.assertFalse(self.builder("afterSign: scripts/notarize.js\nmac:\n  notarize: false\n"))
        self.assertFalse(self.builder("mac:\n  notarize: true\n  hardenedRuntime: true\n"))
        self.assertEqual({("LOW", "signing-not-forced")}, self.builder("mac:\n  notarize: true\n", **{"electron-updater": "6"}))

    def test_forge(self):
        config = "module.exports = { packagerConfig: { osxSign: {}, %s }, plugins: [new FusesPlugin({ version: FuseVersion.V1, [FuseV1Options.RunAsNode]: %s })] };\n"
        self.check({"package.json": package(), "forge.config.js": config % ("", "true")})
        self.assertEqual({("MEDIUM", "not-notarized"), ("MEDIUM", "fuse-open")}, self.found)
        self.check({"forge.config.js": config % ("osxNotarize: { appleApiKey: process.env.KEY }", "false")})
        self.assertFalse(self.found)

    def test_entitlements(self):
        plist = '<?xml version="1.0"?><plist version="1.0"><dict>%s</dict></plist>'
        key = "<key>com.apple.security.%s</key><true/>"
        both = key % "cs.allow-dyld-environment-variables" + key % "cs.disable-library-validation"
        for body, expected in ((both, {("MEDIUM", "code-injection")}), (key % "get-task-allow", {("HIGH", "not-notarized")}), (key % "cs.allow-jit", set())):
            with self.subTest(body):
                self.check({"package.json": package(), "resources/entitlements.mac.plist": plist % body})
                self.assertEqual(expected, self.found)

    def test_keys_in_the_repository(self):
        self.check({"package.json": package(), "certs/release.pfx": "x", "test/dev.pfx": "x"})
        self.assertEqual([f["path"] for f in self.rule("signing-secret")], ["certs/release.pfx"])
        self.builder("win:\n  signtoolOptions:\n    certificatePassword: " + "hunter" + "2-long\n")
        self.assertIn(("HIGH", "signing-secret"), self.found)
        self.assertNotIn("hunter" + "2-long", self.output)

    def tauri(self, conf, **files):
        self.check({"src-tauri/tauri.conf.json": json.dumps({"productName": "a", "app": {"security": self.CSP}, **conf}, indent=1), **files})
        return self.found

    def test_tauri_updates(self):
        updater = {"updater": {"endpoints": ["https://u.example/x"], "pubkey": "abc"}}
        self.assertEqual({("HIGH", "update-cannot-work")}, self.tauri({"plugins": updater, "bundle": {"active": True}}))
        self.assertFalse(self.tauri({"plugins": updater, "bundle": {"createUpdaterArtifacts": True}}))
        self.assertFalse(self.tauri({"plugins": updater}, **{"src-tauri/tauri.release.conf.json": '{"bundle": {"createUpdaterArtifacts": true}}'}))
        (self.root / "src-tauri/tauri.release.conf.json").unlink()
        windows = {"certificateThumbprint": "A1B2", "digestAlgorithm": "sha256"}
        self.assertEqual({("MEDIUM", "signature-expires")}, self.tauri({"bundle": {"windows": windows}}))
        self.assertFalse(self.tauri({"bundle": {"windows": {**windows, "timestampUrl": "http://t.example"}}}))

    def test_nothing_signs(self):
        flow = "on: push\njobs:\n  a:\n    strategy:\n      matrix:\n        os: [macos-latest, windows-latest]\n    steps:\n      - uses: tauri-apps/tauri-action@v0\n%s"
        self.assertEqual({("MEDIUM", "signing-not-found")}, self.tauri({}, **{".github/workflows/release.yml": flow % ""}))
        self.assertFalse(self.tauri({}, **{".github/workflows/release.yml": flow % "        env:\n          APPLE_CERTIFICATE: ${{ secrets.APPLE_CERTIFICATE }}\n          AZURE: trusted-signing\n"}))
        self.assertFalse(self.tauri({}, **{".github/workflows/release.yml": "on: push\njobs:\n  a:\n    runs-on: macos-latest\n    steps:\n      - run: npm test\n"}))


class ValuesFromThePage(DesktopCase):
    def test_commands_and_paths(self):
        code = "import {{ ipcMain, shell }} from 'electron';\nipcMain.handle('x', async (event, name) => {{ if (event.senderFrame.url !== HOME) return; {} }});\n"
        for body, expected in (("exec(`git log ${name}`)", ("HIGH", "ipc-command")), ("child.execSync('git log ' + name)", ("HIGH", "ipc-command")), ("shell.openPath(name)", ("HIGH", "ipc-command")), ("return fs.readFileSync(name, 'utf8')", ("MEDIUM", "ipc-any-file"))):
            with self.subTest(body):
                self.check({"package.json": package(), "main.ts": code.format(body)})
                self.assertIn(expected, self.found)
        for body in ("execFile('git', ['log', name])", "pattern.exec(name)", "exec('git log')", "if (!isAllowed(name)) return; shell.openPath(name)", "return fs.readFileSync(path.join(DIR, 'a.json'))", "// exec(`${name}`)"):
            with self.subTest(body):
                self.check({"package.json": package(), "main.ts": code.format(body)})
                self.assertFalse({r for _, r in self.found} & {"ipc-command", "ipc-any-file"})


class Runs(DesktopCase):
    def test_base_and_codes(self):
        write(self.root, {"package.json": package("^30.0.0")})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.assertEqual(self.check({}), 1)
        self.assertEqual(self.check({"main.js": Electron.WINDOW % "webSecurity: false"}, "--base", "main"), 1)
        self.assertNotIn(("HIGH", "electron-unsupported"), self.found)
        self.assertEqual(self.check({"package.json": package(), "main.js": ""}, "--base", "nope"), 2)

    def test_nothing_here_and_odd_paths(self):
        self.assertEqual(self.check({"a.js": "const x = { nodeIntegration: true }"}), 2)
        self.assertEqual(self.check({}, "missing"), 2)
        self.assertEqual(self.check({"mein Ordner ü/package.json": package("^20.0.0")}, "mein Ordner ü"), 1)

    def test_reason_accepts_a_finding(self):
        self.check({"package.json": package(), "main.js": "const { BrowserWindow } = require('electron')\nnew BrowserWindow({ webPreferences: { preload: p,\n  // apei-allow: the printer module needs it\n  sandbox: false } })\n"})
        self.assertFalse(self.rule("sandbox-off"))
        self.assertEqual(len(self.data["allowed"]), 1)


if __name__ == "__main__":
    unittest.main()
