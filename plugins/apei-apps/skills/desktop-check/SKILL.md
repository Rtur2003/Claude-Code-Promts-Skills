---
name: desktop-check
description: Checks Electron and Tauri apps for settings that let a web bug take over the computer (nodeIntegration, exposed ipcRenderer, openExternal, wide permissions) and for code signing, notarization, and auto-update mistakes. Use when building, signing, or reviewing a desktop app, preload script, tauri.conf.json, or capability file.
argument-hint: "[project folder | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_desktop.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_desktop.py" *)
---

# Desktop check

In a browser an injected script gets one tab. In a desktop app it gets what the app allows: files, programs, the update channel. The settings that decide this are few, and one wrong line is enough. The script reads them from the code and the configuration and starts nothing.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_desktop.py"                         # the whole project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_desktop.py" --base main             # only lines this branch added; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_desktop.py" --electron-latest 46    # when a newer Electron is out than this script knows
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, or there is no Electron or Tauri project. A comment `// apei-allow: reason` accepts a finding.

## What it reports

| Where | Rules |
|---|---|
| Electron windows | `node-integration`, `context-isolation-off`, `web-security-off` (HIGH), `sandbox-off`, `insecure-content` (MEDIUM), `experimental-features` (LOW) |
| Electron, page to main process | `ipc-exposed` (HIGH for the whole `ipcRenderer`, MEDIUM when the page picks the channel), `open-external` (HIGH when the address comes from the page), `ipc-command` (HIGH: a value of the page is run as a command), `ipc-any-file` (MEDIUM: the page picks the path), `ipc-sender`, `navigation-open`, `no-csp` (once per project) |
| Electron, whole app | `certificate-check-off` (HIGH), `debug-port`, `electron-unsupported`, `electron-deprecated` |
| Tauri configuration | `no-csp`, `csp-wide` (MEDIUM), `files-open` for the asset protocol (HIGH) |
| Tauri capabilities | `files-open`, `command-open`, `remote-access` (HIGH to MEDIUM), `requests-open` (LOW), `permission-wide` (Tauri 1) |
| Updates, both | `update-over-http`, `update-unsigned`, `update-cannot-work` (HIGH: no `zip` target on macOS, MEDIUM when the updater looks at the platform; no `createUpdaterArtifacts` in Tauri) |
| Signing, both | `not-notarized`, `signing-secret` (HIGH to MEDIUM), `signing-not-found`, `signature-expires` (no time stamp), `code-injection` (an entitlement that loads foreign libraries), `fuse-open` (MEDIUM), `signing-not-forced` (LOW) |

Settings inside `if (isDev)` or `!app.isPackaged` do not count. Signing is searched in the builder, Forge, and Tauri configuration and in the workflows.

## Act on the findings

1. Updates first: whoever controls them controls every installation.
2. Then `nodeIntegration` and `contextIsolation`. Move each use of Node.js from the page into the main process, one IPC function per task, with `contextBridge` in between. Turning the flags around without that work breaks the app.
3. For each IPC handler ask what the worst value from the page could do. Check paths and addresses in the main process, not in the page.
4. In Tauri name folders, hosts, and commands. When a plugin says "not allowed", add the one path it needs, not `**`.
5. Update an old Electron one major at a time.
6. Signing: let the release job fail without a certificate (`forceCodeSigning` in electron-builder). Then test one update from the last release on a clean computer, because a first installation shows nothing about it.

## Dates and versions (read on 24 December 2026)

- **Electron 45** is the [newest stable major](https://github.com/electron/electron/tags). [Only the latest three majors get fixes](https://github.com/electron/electron/blob/main/docs/tutorial/electron-timelines.md), today 43 to 45, and a new one comes every eight weeks. A version from this spring is out of support.
- [Breaking changes](https://github.com/electron/electron/blob/main/docs/breaking-changes.md) that old examples run into:
  - 42: `electron` no longer downloads itself in `postinstall`, but on the first start. A CI cache or an offline build has to know that.
  - 45: a sandboxed preload script has no `Buffer`, `setImmediate`, `events`, `timers`, or `url`. `safeStorage.encryptString` and its siblings are deprecated.
  - 46: those `safeStorage` functions are removed. The `Async` ones read the old data.
  - 47: `BrowserView` is removed. Use `WebContentsView`.
- **Tauri 2.13** is current. In Tauri 2, [all files in `capabilities/` are active](https://github.com/tauri-apps/tauri-docs/blob/v2/src/content/docs/security/capabilities.mdx) until `tauri.conf.json` names some, then only those.
- **macOS** needs [a signature and then notarization](https://github.com/electron/electron/blob/main/docs/tutorial/code-signing.md), and the updater of Electron works only in a signed app. electron-builder [needs `zip` besides `dmg`](https://github.com/electron-userland/electron-builder/blob/master/website/docs/features/auto-update.md) for updates.
- **Windows:** certificates issued since 1 March 2026 are [valid for 460 days at most](https://github.com/cabforum/code-signing/blob/main/docs/CSBR.md), so a time stamp on the signature is not optional. An EV certificate [no longer gives an immediate reputation](https://github.com/tauri-apps/tauri-docs/blob/v2/src/content/docs/distribute/Sign/windows.mdx) with SmartScreen. Azure Artifact Signing is the new name of Trusted Signing.
- **electron-builder 27** is an alpha. It will [refuse to publish without signed update manifests and to update over http](https://github.com/electron-userland/electron-builder/blob/master/website/docs/migration/whats-new-v27.md).
- **Tauri's update signature** [cannot be switched off](https://github.com/tauri-apps/tauri-docs/blob/v2/src/content/docs/plugin/updater.mdx) and is not the signature that Windows and macOS ask for. You need both. A lost updater key means that installed apps never update again.
- Your own `#[tauri::command]` functions are open to every window by default. Limit them with `AppManifest::commands` in `build.rs`.

## Traps

- **Tauri adds nonces and hashes only to a policy that exists.** Without `csp` there is no protection, and [`'unsafe-inline'` has no effect](https://github.com/tauri-apps/tauri-docs/blob/v2/src/content/docs/security/csp.mdx) next to a nonce. Styles that a library adds then fail in the built app and work in development.
- `sandbox: false` is often there because the preload script imports a package. Bundle the preload script instead.
- `shell.openExternal` starts programs: `file:`, `smb:`, and installed schemes count as addresses. Compare `new URL(x).protocol` with a list.
- `setWindowOpenHandler` covers `window.open`, not links in the same window. That is `will-navigate`.
- On Linux and Android [Tauri cannot tell an iframe from its window](https://github.com/tauri-apps/tauri-docs/blob/v2/src/content/docs/security/capabilities.mdx), so a remote capability also covers embedded pages.
- An update signature protects against a changed file, not against an old one. Do not allow downgrades.

## Measured

24 December 2026, first run of the present rules on 16 public Electron and Tauri projects found by a topic search on GitHub (449 files): 12 HIGH in 6 of them. 10 are right, such as `nodeIntegration`, `webSecurity: false`, and a scope over all files. 2 were false: `update-cannot-work` in apps that never update themselves on macOS. That is MEDIUM now when the script with the updater asks for the platform.

Older rules, same day: on the 16 projects used for tuning (695 files) 34 HIGH remain. Three runs on projects it had not seen: 11 (731 files) gave 12 HIGH, none judged false; 9 (325 files) gave 11 HIGH, 2 false, fixed; 8 small Tauri apps (27 files) gave none, and `signing-not-found` in 4 of them. The most frequent are `webSecurity: false`, `nodeIntegration`, `openExternal` with an address from the page, and an Electron without support. One published app builds for macOS without the `zip` that its updater needs.

## Limits

- It does not follow values through functions. A window whose preferences come from a variable, or a wrapper around `openExternal`, is not judged.
- It reads the configuration, not the finished app. Signing that happens in a script or on another server is not seen, so `signing-not-found` asks and does not accuse. For the result use `npx @electron/fuses read --app <path>` ([fuses](https://github.com/electron/electron/blob/main/docs/tutorial/fuses.md)), `spctl -a -vv` and `xcrun stapler validate` on macOS, and `signtool verify /pa` on Windows.
- Rust commands are not checked for injection. Clippy and a person have to read them.
- The full list is [Electron's security checklist](https://github.com/electron/electron/blob/main/docs/tutorial/security.md). Electronegativity, the scanner that old articles name, is [archived](https://github.com/doyensec/electronegativity).

## Remember

> Assume that one script in the page is not yours. What can it call?
