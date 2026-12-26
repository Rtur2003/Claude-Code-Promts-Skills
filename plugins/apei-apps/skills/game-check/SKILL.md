---
name: game-check
description: Finds broken references and frame-rate bugs in Unity, Godot, and Unreal projects - missing .meta files, lost scripts, wrong scene or res:// paths, missing tags and input actions, signals never disconnected, garbage collection stutter. Use before building a game, after renaming assets, or when it stutters.
argument-hint: "[project folder | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_game.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_game.py" *)
---

# Game check

Scenes, prefabs, scripts, and settings refer to each other by GUID or path. Git merges the files and knows nothing of that, and an agent that renames a script outside the editor breaks a scene without an error. This script follows the references in the text files. It needs no engine and no license.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_game.py"                # every engine project below this folder
python3 "${CLAUDE_SKILL_DIR}/scripts/check_game.py" --base main    # what this branch changed, and references to assets it deleted
python3 "${CLAUDE_SKILL_DIR}/scripts/check_game.py" Assets/Scripts # one folder; references are looked up in the whole project
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, or there is no game project. A comment `apei-allow: reason` accepts a finding.

## What it reports

| Engine | HIGH | MEDIUM and LOW |
|---|---|---|
| Unity files | `meta-missing`, `guid-duplicate`, `script-missing`, `reference-to-deleted`, `guid-changed` | `meta-orphan`, `binary-scenes`, `cache-in-git`, `resources-large` |
| Unity code | `editor-code-in-build`, `behaviour-with-new`, `removed-api`, `message-never-called` (`onCollisionEnter`, wrong parameter) | `search-per-frame`, `allocation-per-frame`, `log-per-frame`, `event-not-removed`, `physics-in-update`, `input-in-fixed-update`, `velocity-times-delta`, `wrong-delta-time`, `frame-rate-movement` |
| Unity names in strings | `tag-missing`, `layer-missing`, `input-axis-missing`, `scene-not-in-build` | |
| Godot files | `path-missing` (scenes, resources, `load`, `change_scene_to_file`, also upper and lower case), `node-missing`, `signal-target-missing`, `input-action-missing`, `godot-3-syntax`, `export-secret` | `group-missing`, `cache-in-git` |
| Godot code | `save-in-res`: a save under `res://` works in the editor and fails in the exported game | `event-not-removed` (C#), `connect-per-frame`, `physics-in-process`, `moves-without-collision`, `velocity-times-delta`, `frame-rate-movement`, `lookup-per-frame` |
| Unreal | | `pointer-not-tracked`: an object pointer member without `UPROPERTY` |

## Act on the findings

1. References first, before anybody opens and saves the scene: saving writes the loss into the file.
2. `guid-changed` and `reference-to-deleted`: bring the old `.meta` back from git. Do not edit GUIDs in the scene by hand when the old file still exists.
3. Rename and move assets in the editor, or move the `.meta` with the file in one `git mv`.
4. A frame-rate bug is a wrong result, a slow line in Update is a guess. Fix the first at once, measure the second with the profiler before you make the code longer.
5. Code under `if (x == null)`, `GetKeyDown`, or a timer is not reported. Do not "optimize" it.

## Versions and changes (read on 24 December 2026)

- **Unity 6.7 LTS** came out on [9 December 2026, with two years of fixes](https://unity.com/blog/unity-6.7-lts-is-now-available). 6.3 LTS is supported [until December 2027; 6.0 LTS ended in October 2026](https://unity.com/releases/unity-6/support).
- **Unity 6.5** made [`GetInstanceID` and every int-based InstanceID function a compile error](https://docs.unity.com/en-us/engine/6000.6/manual/upgrade-guides/upgrade-guide-unity65.md). `EntityId` has 8 bytes: code that keeps it in an `int` loses half. Also gone: `GameObject.rigidbody` and similar, `Entities.ForEach`, and x86-64 on Android.
- **Unity 6.6** [removed dynamic batching and `UxmlFactory`/`UxmlTraits`](https://discussions.unity.com/t/planned-breaking-changes-in-unity-6-6/1715134). The Built-In Render Pipeline is [deprecated since 6.5 and supported through the 6.7 LTS lifecycle](https://docs.unity.com/en-us/engine/6000.7/manual/upgrade-guides/upgrade-guide-unity65).
- `FindObjectOfType` and `FindObjectsOfType` are [obsolete](https://github.com/Unity-Technologies/UnityCsReference/blob/6000.7/Runtime/Export/Scripting/UnityEngineObject.bindings.cs), and so is the `FindObjectsSortMode` parameter of the replacement. Write `FindObjectsByType<T>()`.
- **Godot 4.8** came out in December 2026. [4.8 and 4.7 are supported, 4.6 gets security fixes only](https://github.com/godotengine/godot-docs/blob/master/about/release_policy.rst), 4.5 and older nothing. 4.8 has [Alt+Enter for fullscreen built in](https://github.com/godotengine/godot-docs/blob/master/tutorials/migrating/upgrading_to_godot_4.8.rst): remove your own handler.
- **Unreal Engine 5.9** was [released on 10 December 2026](https://www.unrealengine.com/news/unreal-engine-5-9-is-now-available?lang=ja).

## Traps

- **`Time.deltaTime` in FixedUpdate is right.** Unity returns the fixed step there. Microsoft [switched its own rule against it off](https://github.com/microsoft/Microsoft.Unity.Analyzers/blob/main/doc/UNT0005.md). `Time.fixedDeltaTime` in Update is the mistake.
- In Godot 4 `move_and_slide()` takes no arguments and works with [a `velocity` in pixels per second](https://github.com/godotengine/godot-docs/blob/master/tutorials/physics/using_character_body_2d.rst). `velocity = dir * speed * delta` is wrong, `velocity.y += gravity * delta` is right.
- Mouse movement is already per frame. Multiplying it with the delta time makes the camera depend on the frame rate.
- `GetComponent<T>() ?? other` does not work in Unity: a missing component is not `null` for `??`. Use `TryGetComponent`.
- **Signals and events:** a GDScript connection ends when the receiving node is freed. In C# it does not for [custom signals and lambdas that capture variables](https://github.com/godotengine/godot-docs/blob/master/tutorials/scripting/c_sharp/c_sharp_signals.rst), and in Unity never for a static event such as `SceneManager.sceneLoaded`. Subscribe in `OnEnable` or `_EnterTree`, and unsubscribe in `OnDisable` or `_ExitTree`.
- **Stutter every few seconds** in Unity is usually the garbage collector. Text that is put together in Update, LINQ, `new List`, and calls that return arrays feed it. Sort the Profiler by "GC Alloc" in a development build of the game, not in the editor, which allocates on its own.
- `Camera.main` is cached inside the engine since Unity 2020.2. Caching it again is a matter of taste.
- An empty folder has a `.meta` too, and git does not keep the folder. That warning in the console is harmless.
- `load("res://Art/x.png")` for a file named `art/x.png` works in the editor on Windows and fails in the exported game.

## Measured

24 December 2026, first run of the present rules on 14 public Unity and Godot projects found by a topic search on GitHub (4,824 files): one HIGH, true, a component made with `new`. A script, its `.meta`, or a Godot script that was then removed from two of them on purpose was reported each time.

Older rules, same day: in the 21 projects used for tuning (10,182 files) 54 HIGH remain, most of them planted faults of a test project, and 15 missing tags in one game.

Three runs on projects it had not seen: 8 (6,953 files) gave 4 HIGH, all true, one missing texture; 13 (2,406 files) gave 108, of which 105 came from the author tools of one project, 2 more were false, and 1 was true: a renamed node in an official Godot demo; 13 small ones (3,913 files) gave one, false. After the fixes the 5 true ones were left.

## Limits

- Unity: a script reference to a GUID that the repository does not hold can belong to a package. It is not reported unless git shows that the file was here before. Binary scenes are not read.
- Godot: nodes added at run time and paths built from variables are not followed. In C# only the signals of autoloads are read.
- Names in strings are compared only when they are written out in the call. Add-ons are not judged.
- Unreal: `.uasset` files are binary, so Blueprints are not visible.
- For more code rules use [Microsoft.Unity.Analyzers](https://github.com/microsoft/Microsoft.Unity.Analyzers) and Unity's Project Auditor, for GDScript [gdlint](https://github.com/Scony/godot-gdscript-toolkit). Opening the project once without a window (`godot --headless --import`, Unity `-batchmode -quit`) finds what only the engine knows.

## Remember

> Move the asset and its .meta together, and look at the references before you save the scene.
