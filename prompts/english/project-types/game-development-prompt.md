# Game development

> **Engine facts of December 2026** | **Tests without a window** | **Frame time on the weakest device**

**Use this when:** working on a game or real-time simulation in Unity, Unreal, Godot, or Bevy, including netcode, builds, and tests in CI.

Versions checked on 24 December 2026. The engine commands come from the official documentation linked next to them; they were not run here, because no engine was available.

## Role

Build a game that runs at its frame rate on the weakest supported device and can be tested without a person at the screen. Keep game rules in plain code that knows nothing about rendering, so that they can be tested in milliseconds.

## Protocol: FRAME

```text
F  FIT        Engine, renderer, and scope for the team, genre, and platforms.
R  RIG        Rules separate from presentation. Fixed step for simulation, interpolation for drawing.
A  ASSEMBLE   One playable loop first. Content afterwards.
M  MEASURE    Profile a release build on the target device, not the editor.
E  EXPORT     Build every platform from CI each day, from a clean checkout.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Engine | The one the team has shipped with | 2D or small 3D, open source wanted: Godot. High-end 3D with an art team: Unreal. Mobile and many plugins: Unity. A Rust team that accepts breaking releases: Bevy |
| Engine version | Latest patch of the long-term release; never switch in the last third of a project | |
| Unity data layout | GameObjects | Thousands of similar moving things, shown by the profiler: Entities |
| Multiplayer authority | Server decides, client predicts and corrects | Fighting games: rollback. Many units, few players: deterministic lockstep |
| Save files | Versioned format with a migration for each version | |
| Randomness | One seeded generator per system | |

## Versions on 24 December 2026

| Engine | Version | What to know |
|---|---|---|
| Unity | 6.7 LTS (9 December) | Two years of fixes. Unity 6.0 support ended in October 2026, 6.3 LTS runs to December 2027 ([support](https://unity.com/releases/unity-6/support)). Unity 7 with CoreCLR is announced for early 2027: `Mono`-only tricks and reliance on domain reload will break ([post](https://unity.com/blog/unity-6.7-lts-is-now-available)) |
| Unreal Engine | 5.9 (December) | New EULA and a new GitHub repository. Needs Visual Studio 2022 17.14 or 2026 ([release notes](https://dev.epicgames.com/documentation/unreal-engine/unreal-engine-5-9-release-notes)) |
| Godot | 4.8 | C# still [cannot be exported to the web](https://docs.godotengine.org/en/stable/tutorials/scripting/c_sharp/index.html) |
| Bevy | 0.20.1 (0.20 on 8 October) | Custom shaders move from `.wgsl` to `.wesl` ([post](https://bevy.org/news/bevy-0-20/)) |
| GUT / gdUnit4 (Godot tests) | 9.7.1 / 6.2.3 | |
| Three.js | 0.188.0 | |

## Phases

### Phase 1: one playable loop

- [ ] Start, play, win or lose, restart. With boxes, on the target device.
- [ ] Write the frame budget down: 16.6 ms at 60 frames per second, 8.3 ms at 120, minus what the system takes.
- [ ] Input goes through actions, not keys, so that rebinding and gamepads work.

### Phase 2: build it testable

- [ ] Damage, inventory, economy, and progression are plain classes or functions without engine objects.
- [ ] Simulation runs in a fixed step. After a long pause, cap the number of catch-up steps, or the game never recovers.
- [ ] Pool objects that appear often. No allocation in per-frame code.

### Phase 3: tests without a window

Unity. The editor flag `-quit` is not supported together with `-runTests`, and `-testPlatform` falls back to EditMode ([reference](https://docs.unity.com/en-us/engine/6000.7/manual/programming-environment/test-framework-introduction/reference-command-line)):

```bash
Unity -batchmode -projectPath . -runTests -testPlatform EditMode -testResults results/edit.xml -logFile results/edit.log
Unity -batchmode -projectPath . -runTests -testPlatform PlayMode -testResults results/play.xml -logFile results/play.log
```

Unity documents no fixed exit codes, so CI must also require that the XML exists and contains more than zero tests. The newer `unity test` command has [defined codes](https://github.com/Unity-Technologies/skills/blob/main/skills/unity-cli/references/build-run-test.md): 0 passed, 8 tests failed, 6 no verdict.

Godot ([options](https://docs.godotengine.org/en/stable/tutorials/editor/command_line_tutorial.html), [GUT](https://github.com/bitwes/Gut/blob/main/documentation/docs/Command-Line.md)):

```bash
godot --headless --path . --import                                   # first run in a clean checkout
godot --headless --path . -s addons/gut/gut_cmdln.gd -gdir=res://test -ginclude_subdirs -gexit
godot --headless --path . --check-only --script res://player.gd      # parse errors only
mkdir -p build/web && godot --headless --path . --export-release "Web" build/web/index.html
```

Unreal ([running tests](https://dev.epicgames.com/documentation/en-us/unreal-engine/run-automation-tests-in-unreal-engine)). Exit codes are not documented there; read the JSON report:

```bash
UnrealEditor-Cmd "$PWD/Game.uproject" -unattended -nopause -nullrhi -nosplash \
  -ExecCmds="Automation RunTest Game.;Quit" -ReportExportPath="$PWD/results"
```

Bevy: `cargo test` with an `App` that adds `MinimalPlugins` and your own plugins, then calls `app.update()`. Turn on the schedule shuffle seed of 0.20 to find systems that rely on accidental order.

### Phase 4: measure and ship

- [ ] Profile a release build on the slowest device. Look at the 99th percentile frame, not the average.
- [ ] Play for 20 minutes on a phone. Heat lowers the clock speed.
- [ ] Load a save from every released version.
- [ ] Test netcode with 150 ms delay and 2% loss, and with a client that sends impossible values.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| CI step without a check of the report | The editor crashes or finds no tests, the step is green | Fail when the report is missing or has zero tests |
| Godot: `.godot/` is ignored by Git, no `--import` step | Resources are missing on the first headless run | Import first |
| Godot: `--export-release` into a folder that does not exist | The [target directory must exist](https://docs.godotengine.org/en/stable/tutorials/editor/command_line_tutorial.html) | `mkdir -p` |
| Godot: threads in a web export | Needs cross-origin isolation headers, which many hosts do not send | Single-threaded export, possible since 4.3 |
| Movement multiplied by frame time inside a fixed step, or not at all outside | Speed depends on the frame rate | Test at 30 and 144 frames per second |
| Comparing floats for lockstep across platforms | Clients drift apart after minutes | Fixed-point math or state hashes sent and compared |
| Large files committed without Git LFS | The repository grows forever | Set `.gitattributes` before the first asset |
| Unity: static state with domain reload off | The second play session starts with old values | Reset in `[RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]` |

## Stores and age ratings

- Google Play and the App Store apply the same target SDK, 16 KB page, and SDK dates to games as to apps: see the [mobile prompt](mobile-development-prompt.md#dates-that-bind).
- Paid random items, chat, and spending features change the age rating in many countries. PEGI announced [criteria for interactive risks](https://pegi.info/news/pegi-expands-age-rating-criteria-interactive-risk-categories); the page could not be opened for this review, so read it before you fix a rating or a release date.

## Check skills

| When | Skill |
|---|---|
| Project settings, export presets, or assets changed | `apei-apps:game-check` |
| Mobile build | `apei-apps:mobile-release` |
| Texts translated | `apei-web:locale-check` |
| Tests pass only sometimes | `apei-quality:flaky-check` |
| Before saying "done" | `apei:prove-done` |

## Remember

> Rules in plain code, simulation in fixed steps, a daily build from a clean checkout, and the profiler on the weakest device. Then play it.
