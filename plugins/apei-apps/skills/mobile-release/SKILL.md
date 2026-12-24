---
name: mobile-release
description: Checks an Android, iOS, Flutter, Expo, or React Native project before a store release - target SDK, exported components, plain HTTP, missing permission texts and privacy reasons, 16 KB pages, signing keys, version codes. Use before a Play or App Store upload, after a rejection, or when reviewing a manifest or Info.plist.
argument-hint: "[project folder | app.aab | --base main | --released v1.2.0]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_mobile.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_mobile.py" *)
---

# Mobile release

A store refuses an upload after the build, the tests, and the upload itself went fine. Most of the reasons are written in the project files. This script reads them on any computer, without Android Studio, Xcode, or a build.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_mobile.py"                      # the whole project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_mobile.py" --base main          # only lines this branch added; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/check_mobile.py" --released v2.3.0    # version code and build number against the last release
python3 "${CLAUDE_SKILL_DIR}/scripts/check_mobile.py" app-release.aab      # native libraries inside a built .aab or .apk
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, or there is no mobile project. A comment `apei-allow: reason` on the line or the line above accepts a finding.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `target-sdk-too-low`, `ios-target-too-low` | HIGH | The store refuses the upload |
| `privacy-reason-missing`, `privacy-reason-invalid` | HIGH | Code uses a required reason API, and `PrivacyInfo.xcprivacy` does not declare it or gives an unknown reason |
| `usage-text-missing` | HIGH | iOS ends the app at this call. MEDIUM for Face ID and for packages that ask by themselves |
| `exported-missing`, `exported-component` | HIGH to LOW | The build fails, or other apps can call a provider, service, receiver, or activity |
| `pending-intent`, `foreground-service` | HIGH | The app crashes on Android 12 or 14, because a flag, a type, or its permission is missing |
| `store-icon` | HIGH | The iOS icon is missing, has the wrong size, or is transparent |
| `certificate-check-off` | HIGH | The code accepts every certificate |
| `debuggable-release`, `signing-secret`, `secret-in-app` | HIGH | A debugger can attach, or a key is in the repository or in the app |
| `version-not-raised` | HIGH | The number went down (`--base`), or is not above the last release (`--released`) |
| `page-size-16k` | HIGH | A 64-bit library is linked for 4 KB pages. MEDIUM when only the NDK version says so |
| `link-file-invalid`, `link-not-verified` | HIGH, MEDIUM | An app link that opens the browser, also an https filter for your own host without `autoVerify` |
| `cleartext-traffic`, `user-certificates`, `weak-permission`, `backup-exposes-data` | MEDIUM | Data that others can read, or that breaks after a restore |
| `permission-not-used`, `usage-text-vague`, `usage-text-empty`, `proguard-file-missing`, `proguard-default-removed`, `privacy-manifest-not-in-target` | MEDIUM, LOW | Review trouble, or a release build that behaves unlike the debug build |
| `test-ads`, `login-choice`, `background-mode-unused`, `launch-screen-missing` | MEDIUM | Google's test ads in the release, a social login without a private alternative, a background mode that no code uses |
| `backup-default`, `export-compliance`, `usage-text-not-localized`, `play-declaration` | LOW | A decision nobody made, or a form that waits in the Play Console |

An iOS project without an `.xcodeproj` is read too: XcodeGen (`project.yml`), Tuist (`Project.swift`), and Expo (`app.json`, which `expo prebuild` turns into a project). When only an `Info.plist` or Swift code is there, the report says so with exit code 2. Generate the project first, then check again.

## Act on the findings

1. A leaked key first: change it at its source, then remove it from the files.
2. Then what the store refuses. Raising `targetSdk` is a task of its own: read the behavior changes of every version in between and test the screens they name.
3. Declare the privacy reason that is true for the app. A reason code that fits the checker but not the code is a false statement to Apple.
4. For an exported component ask who calls it. Nobody: `exported="false"`. Your own apps: a `signature` permission. Everyone: check the caller in the code.
5. Do not delete a permission because no source file names it before you looked at the libraries.

## Dates and versions (read on 24 December 2026)

- **Google Play:** new apps and updates need [target API 36 since 31 August 2026](https://developer.android.com/google/play/requirements/target-sdk) (Wear OS and Automotive 35, TV and XR 34). The extension ended on 1 November 2026. Apps below 35 are hidden from new users on newer Android versions.
- **16 KB pages:** apps that target 35 or higher need them, and [from 1 February 2027 updates without support cannot be released](https://developer.android.com/guide/practices/page-sizes). NDK 28 aligns by default, Android Gradle Plugin 8.5.1 packs correctly. One old `.so` from a dependency is enough to fail.
- **Target 36** takes away the edge-to-edge opt-out, and [`onBackPressed` is no longer called](https://developer.android.com/about/versions/16/behavior-changes-16).
- **Target 37 (Android 17):** [`ACCESS_LOCAL_NETWORK` is a runtime permission](https://developer.android.com/about/versions/17/behavior-changes-17), orientation and size locks are ignored on large screens without an opt-out, certificate transparency is on, SMS with codes arrive three hours late, and files for `System.load()` must be read-only.
- **Android Gradle Plugin** is at [9.5](https://developer.android.com/build/releases/agp-9-5-0-release-notes) (Gradle 9.6, JDK 17). [Version 9](https://developer.android.com/build/releases/agp-9-0-0-release-notes) has Kotlin built in, so `org.jetbrains.kotlin.android` goes away, refuses `proguard-android.txt`, and takes `compileSdk` as target when none is set.
- **Developer verification:** since 30 September 2026 apps from unverified developers are [blocked on certified devices in Brazil, Indonesia, Singapore, and Thailand](https://developer.android.com/developer-verification) for participating stores; the rest follows in 2027.
- **App Store:** uploads need [Xcode 26 and the iOS 26 SDK since 28 April 2026, and a deployment target of iOS 13 since 9 September 2026](https://developer.apple.com/support/upcoming-requirements/). [Required reasons](https://developer.apple.com/documentation/bundleresources/describing-use-of-required-reason-api) count since 1 May 2024, in SDKs too.
- **Flutter 3.50** needs [Android Gradle Plugin 9.1.1, Gradle 9.3.1, and Kotlin 2.4.10](https://github.com/flutter/website/blob/main/sites/docs/src/content/release/breaking-changes/android-build-tool-minimum-versions.md) and deprecates the built-in Material and Cupertino libraries for [the packages `material_ui` and `cupertino_ui`](https://github.com/flutter/website/blob/main/sites/docs/src/content/release/breaking-changes/material-ui-and-cupertino-ui.md).
- **React Native 0.89** needs [Xcode 26 and Node 22.13](https://github.com/reactwg/react-native-releases/blob/main/docs/support.md). The flags that switched the New Architecture or bridgeless mode off [were removed](https://github.com/facebook/react-native/blob/main/CHANGELOG.md).

## Traps

- `usesCleartextTraffic` is ignored on Android 7 and newer when a network security configuration exists. The configuration decides.
- `NSAllowsArbitraryLoads` is ignored when a narrower key such as `NSAllowsLocalNetworking` stands next to it.
- `allowBackup="false"` [does not stop every transfer to a new phone](https://developer.android.com/identity/data/autobackup) for apps that target 31 or higher.
- A mode suffix (`applinks:host?mode=developer`) works for development builds only.
- Apple reads [guideline 4.8](https://developer.apple.com/app-store/review/guidelines/) by what the login offers, not by its name: Sign in with Apple is the usual answer, another login that hides the mail address counts as well.
- `google-services.json` is no secret. The keystore, `key.properties`, and an App Store Connect `.p8` key are.

## Measured

24 December 2026, first run of the present rules on 18 public projects found by a topic search on GitHub (153 files): 7 HIGH in 5 of them, and the facts were right each time. 5 are `privacy-reason-missing`, one of them in an app that is in the App Store, so Apple's rule is stricter on paper than in every review. 2 were meant that way: a status provider that is open on purpose and only gives two values, and an old target SDK in a helper app that is not made for Google Play.

Older rules, same day: in the 12 projects used for tuning (211 files) one HIGH remains. Three runs on projects it had not seen: 8 (433 files) gave 10 HIGH, 2 false; 10 (121 files) gave 10 HIGH, 5 false; 7 small ones (21 files) gave 4. After the fixes 17 HIGH remain in these 25, and 14 of them are `privacy-reason-missing`, also in published apps.

## Limits

- Values that a build server or `app.config.js` sets are not visible; the report names them. Libraries are seen only when their files are in the repository: for the whole app, check the built `.aab`.
- Whether a host serves its link file, and whether the store listing, data safety form, and age rating are right, needs the network and a person.
- Android Lint knows far more Android rules, and Xcode's validation reads the real archive. Run them as well.

## Remember

> The store reads the project files too. Read them first, and look the date up again before you trust it.
