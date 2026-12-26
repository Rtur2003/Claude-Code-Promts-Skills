# apei-apps

Checks for software that runs on someone's own device: phone apps, desktop apps, firmware, games, and smart contracts. The five checks are Python scripts that read your files: no install step, no network, nothing of your project is built or executed.

```text
/plugin install apei-apps --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Use it for |
|---|---|
| [`mobile-release`](skills/mobile-release/SKILL.md) | What a store would refuse, or users would suffer from, in Android, iOS, Flutter, Expo, and React Native projects |
| [`desktop-check`](skills/desktop-check/SKILL.md) | Electron and Tauri settings that let a web bug take over the computer, and mistakes in signing, notarization, and updates |
| [`firmware-check`](skills/firmware-check/SKILL.md) | Interrupt handler mistakes, small task stacks, battery drain, unsafe updates over the air, and the flash and RAM budget from a linker map |
| [`game-check`](skills/game-check/SKILL.md) | Broken references, stutter, and frame-rate bugs in Unity, Godot, and Unreal projects |
| [`solidity-check`](skills/solidity-check/SKILL.md) | A first look at contracts: missing access checks, textbook reentrancy, and storage layouts that an upgrade would mix up |

Claude loads the skill that fits when you ask, for example, "can I upload this to the Play Store?" or "why does my ESP32 reset when I press the button?".

## What a result looks like

From five small sample projects, shortened:

```text
mobile-release: 1 high, 2 medium; 2 files checked
HIGH   app/build.gradle.kts:5  [target-sdk-too-low] targetSdk 35: Google Play refuses new apps and updates below 36
       since 31 August 2026. ...

desktop-check: 3 high, 1 medium, 3 low; 2 files checked
HIGH   main.js:4  [open-external] `openExternal(url)` opens any address, also `file:` and schemes that start
       programs. The value comes from the page. ...

firmware-check: 1 high, 1 medium; 1 file checked
HIGH   src/main.ino:4  [blocking-in-isr] In the interrupt handler `onPulse`: `delay` needs the tick interrupt or
       the scheduler, which do not run here, so the device hangs or crashes. ...

game-check: 2 high, 1 medium; 3 files checked
HIGH   Assets/Main.unity:4  [script-missing] 1 component(s) in this file have lost their script. ...

solidity-check: 1 high, 0 medium; 1 file checked
HIGH   src/Vault.sol:4  [storage-layout] Storage of `Vault` moved: slot 0 held `total` and is now read as
       `rewards`, while `total` reads slot 1. ...
```

Exit code 0 means nothing blocking was found, 1 means a HIGH finding, and 2 means that something could not be checked, which is never a pass. For CI, `--format github` writes annotations and `--format sarif` a report. `--base main` reports only what a branch changed.

## What it does not do

It does not build, sign, or start your app, and it does not see the store console, the board, or the chain. `solidity-check` is not an audit: it finds reentrancy only in its textbook form and does not look for price manipulation. Each skill names the tools that go further: Android Lint, Slither, `forge lint`, Microsoft.Unity.Analyzers, and others.

Store rules and version numbers in the skills carry the date on which they were read. They change, so follow the link beside a rule before you plan around it.

Requires Python 3.10 or newer. License: [MIT](LICENSE).
