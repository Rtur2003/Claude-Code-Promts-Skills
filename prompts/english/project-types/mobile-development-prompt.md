# Mobile development

> **Store dates that block a release** | **Tests without a person** | **Offline is a state, not an error**

**Use this when:** building or changing an iOS, Android, Kotlin Multiplatform, React Native, or Flutter app, or preparing a store release.

Versions checked on 24 December 2026 against npm, Git tags, and the Apple and Google developer sites. Commands for Xcode and Android come from their documentation and were not run here.

## Role

Build apps that start fast, work on a bad network, respect the platform's conventions, and pass store review the first time. Test on a real, old device before release. Uploading a build, answering store questionnaires, and signing are the owner's steps.

## Protocol: MOBILE

```text
M  MAP       Platforms, minimum OS, toolchain versions, and the next store deadline.
O  ORIENT    Screens for every state: first run, offline, no permission, large text, small window.
B  BUILD     Platform patterns, state in one place, work that survives process death.
I  INSPECT   Release build on a slow device: start time, memory, size, battery.
L  LOCK      Secrets in Keychain or Keystore, permissions at the moment of need, no personal data in logs.
E  EMIT      Signed build, store data that matches the code, staged rollout.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| One platform | Swift with SwiftUI, or Kotlin with Compose | |
| Two platforms, web team | React Native with Expo | A native SDK that no config plugin covers: bare React Native |
| Two platforms, own visual design | Flutter | |
| Two platforms, native teams | Kotlin Multiplatform for logic, native UI | Compose Multiplatform UI is stable on Android, iOS, and desktop; web through Wasm is Beta ([status](https://kotlinlang.org/docs/multiplatform/supported-platforms.html)) |
| Local data | SQLite (GRDB, Room, Drift, `expo-sqlite`) with a sync queue | Settings only: the platform's key-value store |
| Certificate pinning | No | High-risk app, with a backup pin and a way to update it. A changed certificate otherwise locks everybody out |

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| Xcode / Swift | 27.1 / 6.4 | Xcode 27 needs macOS 26.6 or later ([release notes](https://developer.apple.com/documentation/xcode-release-notes/xcode-27-release-notes)). 27.1 adds iPhone Duo |
| Android Gradle plugin | 9.5.0 (October); 9.6 is a preview | Kotlin support is built in; do not apply `org.jetbrains.kotlin.android`. See the traps |
| Kotlin / KSP / Gradle | 2.5.0 / 2.3.16 / 9.9.4 | |
| Compose Multiplatform | 1.13.0 | |
| React Native | 0.89.1 | Imports from `react-native/Libraries/*` are type errors since 0.87 |
| Expo SDK | 58 with React Native 0.88.2 | R8 is on for release builds, `File.write()` is async, `expo-sqlite` lost libSQL ([changelog](https://expo.dev/changelog/sdk-58)). Install with `npx expo install`, not `npm install` |
| Flutter / Dart | 3.50.4 / 3.14.5 | The bundled Material and Cupertino libraries are deprecated for the packages `material_ui` and `cupertino_ui`. Needs AGP 9.1.1 or newer and does not support AGP 10 |
| Maestro / Detox / Patrol | 2.14.0 / 20.51.4 / 4.12.0 | |

## Phases

### Phase 1: map

- [ ] Read the minimum OS and target SDK from the project, then compare with the dates below.
- [ ] Ask for analytics on real OS versions before raising the minimum.
- [ ] List each SDK that collects data. It must appear in the privacy label, the privacy manifest, and the Data safety form.

### Phase 2: build

- [ ] Offline: show cached data with its age, queue writes, resolve conflicts by a written rule.
- [ ] Ask for a permission when the user taps the feature. The app works, reduced, after "no".
- [ ] Touch targets 44 pt on iOS, 48 dp on Android. Test with the largest text size and with a screen reader.
- [ ] Windows change size: foldables, iPad multitasking, desktop mode. Do not lock the orientation on large screens.

### Phase 3: prove

```bash
# iOS: list real simulator names first, they differ on every machine and CI image
xcrun simctl list devices available
set -o pipefail
xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 17' \
  -resultBundlePath build/Test.xcresult | xcbeautify

# Android
./gradlew lint testDebugUnitTest
./gradlew connectedDebugAndroidTest            # needs a device; for CI define a Gradle-managed device

# React Native with Expo
npx expo-doctor && npx tsc --noEmit && npx jest --ci

# Flutter
flutter analyze && flutter test
flutter test integration_test -d linux         # under xvfb-run in CI

# End to end on an emulator or simulator
maestro test .maestro/ --format junit --output report.xml
```

- [ ] Kill the app in the background and return. State is still there.
- [ ] Update from the last store version with real data, not only a fresh install.
- [ ] Run the release build. Code shrinking breaks reflection and serialization only there.

### Phase 4: release

- [ ] Staged rollout with a crash threshold that stops it.
- [ ] Symbols and mapping files uploaded, checked with one test crash.
- [ ] A remote switch for each risky feature. A store rollback takes days.

## Dates that bind

| Date | Store | Rule |
|---|---|---|
| In force | App Store | iOS 26 SDK or later since [28 April 2026](https://developer.apple.com/news/?id=ueeok6yw) |
| In force | Google Play | New apps and updates target API 36 since [31 August 2026](https://developer.android.com/google/play/requirements/target-sdk); Wear and Automotive 35, TV and XR 34 |
| In force | Android | Apps from unverified developers do not install on certified devices in Brazil, Indonesia, Singapore, and Thailand since [30 September 2026](https://android-developers.googleblog.com/2026/06/android-developer-verification.html). adb still works. More countries from 2027 |
| 1 February 2027 | Google Play | Updates without support for [16 KB memory pages](https://developer.android.com/guide/practices/page-sizes) are refused. Concerns every app with native libraries, also from SDKs |
| April 2027 | App Store | [iOS 27 SDK, and a deployment target of iOS 15 or later](https://developer.apple.com/app-store/submitting/) |
| April 2027 | App Store | [Screenshots for iPhone Duo](https://developer.apple.com/news/?id=kkphp5qo) are required |
| August 2027 | Google Play | Target API 37. On screens of 600 dp and more the system then [ignores locked orientation and fixed aspect ratios](https://android-developers.googleblog.com/2026/02/prepare-your-app-for-resizability-and.html); games are exempt |

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| `xcodebuild ... \| xcbeautify` without `pipefail` | Failed tests, green step | `set -o pipefail` |
| AGP 9: `targetSdk` missing | Now defaults to `compileSdk`, so new platform behavior starts by accident | Set it explicitly |
| AGP 9: unit tests | Run only for the tested build type; `testReleaseUnitTest` is gone from CI | Read the task list, change the CI command |
| AGP 9: `-keep class A` | No longer keeps the constructor; crashes only in release | `-keep class A { <init>(); }` ([notes](https://developer.android.com/build/releases/agp-9-0-0-release-notes)) |
| 16 KB pages | The app installs on your phone and is refused at upload | `zipalign -v -c -P 16 4 app.apk`; for bundles `bundletool dump config --bundle=app.aab \| grep alignment` |
| Expo update with new native code and the same `runtimeVersion` | Installed apps download it and crash | Raise `runtimeVersion` with every native change ([docs](https://docs.expo.dev/eas-update/runtime-versions/)). The `fingerprint` policy automates this; Expo still calls it experimental |
| `EXPO_PUBLIC_*` and keys in the bundle | Readable by anybody who unpacks the app | Only public values; secrets stay on a server |
| Catching `CancellationException` in Kotlin | Cancelled work goes on | Rethrow it |
| SwiftUI: a model created in `init` without `@State` | Recreated on each redraw, input is lost | Own it with `@State` |

## Check skills

| When | Skill |
|---|---|
| Before a store upload | `apei-apps:mobile-release` |
| Texts translated | `apei-web:locale-check` |
| Logging or analytics changed | `apei-backend:privacy-check` |
| The API the app calls changed | `apei-backend:contract-diff`: old app versions stay in use for years |
| Before saying "done" | `apei:prove-done` |

## Remember

> Old versions of your app stay on phones for years, and a bad release takes days to replace. Test the release build, on an old device, updating from the previous version.
