# Desktop application development

> **Small attack surface** | **Signed updates** | **Tested on three systems**

**Use this when:** building or changing a cross-platform desktop app: choosing Tauri, Electron, Qt, or .NET MAUI, IPC, system integration, packaging, signing, auto-update.
**Skip to:** [Decisions](#decisions) · [Phases](#phases) · [Traps](#traps-that-fail-silently) · [Check skills](#check-skills)

Versions checked against npm and Git tags on 24 December 2026.

## Role

Ship desktop software that starts fast, survives updates, and does not hand the user's machine to web content. Treat the web view as an untrusted client of the native side.

## Protocol: DESKTOP

```text
D  DISCOVER    Systems, versions, architectures, offline needs, and who installs it.
E  EVALUATE    Framework by what the team can maintain, not by bundle size alone.
S  STRUCTURE   A short list of commands between interface and system, each checked.
K  KEEP        User data in the system's folder for it, with a version and a migration.
T  TEST        The packaged app, on each system, including the update from the last release.
O  OUTPUT      Sign, notarize, publish, update.
P  POLISH      Menus, shortcuts, scaling, dark mode, screen reader.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Web team, small app, Rust is fine | Tauri 2. It uses the system's web view: WebView2, WKWebView, WebKitGTK | The interface must look and behave the same everywhere, or needs the newest Chromium features: Electron |
| Heavy web interface, many native npm modules | Electron. You ship a browser and must update it like one | |
| Native look, C++ or Python, embedded screens | Qt 6, after reading the LGPL and commercial terms | |
| Windows first, .NET team | .NET MAUI or WinUI | Linux is needed: MAUI does not cover it |
| macOS only | SwiftUI | |
| Local storage | SQLite in the system's data folder | |

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| Tauri CLI / API | 2.13.1 / 2.13.0 | 3.0 is alpha |
| Electron | 45.8.2 | Only the latest [three majors](https://www.electronjs.org/docs/latest/tutorial/electron-timelines) are supported: today 43, 44, 45 |
| electron-builder / electron-updater | 26.18.0 / 6.8.11 | |
| Electron Forge / `@electron/fuses` | 8.1.2 / 2.1.3 | |
| Qt | 6.12.1 | |
| .NET MAUI | 11.0.20 | |

## Phases

### Phase 1: structure

- [ ] List the commands the interface may call. Each takes data, not paths or shell strings, and checks it on the native side.
- [ ] The user picks files through the system dialog. If the app needs a path from the interface, canonicalize it and compare it with an allowed folder.
- [ ] Tauri: one capability file per window with single permissions. [All files in the capabilities folder are active](https://tauri.app/security/capabilities/) until you list some in the configuration.
- [ ] Electron: `contextIsolation` and `sandbox` on, `nodeIntegration` off, a small `contextBridge` API, the sender of each IPC message checked, navigation and new windows blocked, a permission handler set.

### Phase 2: harden Electron

Fuses switch off features of the binary for good. The defaults leave [`runAsNode` and `nodeCliInspect` enabled](https://www.electronjs.org/docs/latest/tutorial/fuses), so another program can use your signed app as a Node interpreter.

```bash
npx @electron/fuses read --app "dist/mac-arm64/My App.app"    # what is really set in the packaged app
```

Turn off `runAsNode`, `nodeOptions`, and `nodeCliInspect`; turn on `onlyLoadAppFromAsar` and `embeddedAsarIntegrityValidation`. Do it before signing.

### Phase 3: test the packaged app

```bash
xvfb-run --auto-servernum npx playwright test       # Electron through Playwright's _electron, Linux CI
cargo test --manifest-path src-tauri/Cargo.toml     # Tauri commands as plain functions
xvfb-run --auto-servernum npx wdio run wdio.conf.ts # Tauri interface through WebdriverIO
cargo audit && npm audit --omit=dev
```

Tauri recommends [WebdriverIO with `@wdio/tauri-service`](https://tauri.app/develop/tests/webdriver/), which now also works on macOS through an embedded driver.

- [ ] Start with no network, with a full disk, with a second instance running, and with a user name that contains a space and a non-ASCII letter.
- [ ] Two screens with different scaling. Unplug one while the window is on it.
- [ ] Update from the previous public version with real user data.

### Phase 4: sign and publish

- [ ] macOS: Developer ID signature, hardened runtime, notarization, and `stapler staple`. Check with `spctl --assess --type execute -v "My App.app"` on another Mac.
- [ ] Windows: a certificate or Azure Artifact Signing. Since 2024 EV certificates [bring no instant SmartScreen reputation](https://tauri.app/distribute/sign/windows/); reputation grows with signed downloads.
- [ ] Certificates issued since 1 March 2026 last [at most 460 days](https://cabforum.org/2025/11/17/ballot-csc-31-maximum-validity-reduction). Timestamp every signature and put the renewal in a calendar.
- [ ] Linux: build on the oldest distribution you support, because glibc is only compatible upwards.
- [ ] Tauri updater: signatures cannot be disabled, and `TAURI_SIGNING_PRIVATE_KEY` is [not read from a `.env` file](https://tauri.app/plugin/updater/). If the key is lost, installed apps can never update again: keep an offline copy.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Electron 45: `Buffer`, `setImmediate`, `require('events')` in a sandboxed preload | Removed. The preload throws and `window.api` is undefined | Web APIs, or bundle the preload |
| Electron 42 and later: no `postinstall` download | The binary is fetched at first start, which fails in an offline CI step | `npx install-electron --no` in the install step |
| Electron: `safeStorage` synchronous methods | Deprecated, removal in 46 | `encryptStringAsync` |
| Electron: `safeStorage` on Linux without a keyring | Falls back to a fixed password | Check `getSelectedStorageBackend()` |
| `file://` pages | More rights than a web page, and no CSP header | A custom protocol with `protocol.handle` |
| Unsigned or wrongly signed update on macOS | The updater stops without telling the user | Log updater errors and show the version in the app |
| Data next to the executable | Lost at the next update, or not writable | `app.getPath('userData')`, Tauri path API |

Electron facts are from its [list of breaking changes](https://www.electronjs.org/docs/latest/breaking-changes).

## Check skills

| When | Skill |
|---|---|
| Configuration, capabilities, or packaging changed | `apei-apps:desktop-check` |
| Interface changed | `apei-web:a11y-check` |
| Release prepared | `apei-quality:release-check` |
| New package | `apei:dependency-check` |
| Before saying "done" | `apei:prove-done` |

## Remember

> The web view is a guest. Give it a short list of commands, test the packaged and signed app, and never lose the update key.
