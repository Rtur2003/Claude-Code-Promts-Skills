"""Tests for plugins/apei-apps/skills/game-check. No engine is started; the projects are small text files."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mobile_release import AppCase, load_app  # noqa: E402
from test_scripts import write  # noqa: E402

tool = load_app("game-check", "check_game")
GUIDS = [f"{n:032x}" for n in range(0xa0, 0xb0)]
VERSION = {"ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.3.2f1\n"}


def meta(number, folder=False):
    return f"fileFormatVersion: 2\nguid: {GUIDS[number]}\n" + ("folderAsset: yes\n" if folder else "")


def scene(*scripts):
    return "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n" + "".join(f"--- !u!114 &{n}\nMonoBehaviour:\n  m_Script: {s}\n" for n, s in enumerate(scripts, 1))


class GameCase(AppCase):
    tool = tool

    def commit(self):
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")


class UnityFiles(GameCase):
    BASE = {**VERSION, "Assets/Player.cs": "class Player {}", "Assets/Player.cs.meta": meta(1), "Assets/Main.unity": scene(f"{{fileID: 11500000, guid: {GUIDS[1]}, type: 3}}"), "Assets/Main.unity.meta": meta(2)}

    def test_complete_project(self):
        self.assertEqual(self.check(self.BASE), 0)
        self.assertFalse(self.found)

    def test_missing_and_orphan_meta(self):
        self.check({**self.BASE, "Assets/Enemy.cs": "class Enemy {}", "Assets/Old.png.meta": meta(3)})
        self.assertEqual({("HIGH", "meta-missing"), ("MEDIUM", "meta-orphan")}, self.found)

    def test_files_that_need_no_meta(self):
        self.check({**self.BASE, "Assets/.hidden/x.cs": "", "Assets/Samples~/Demo.cs": "", "Assets/Gone.meta": meta(3, folder=True), "readme.md": "x"})
        self.assertFalse(self.found)

    def test_no_meta_at_all(self):
        self.check({**VERSION, "Assets/Player.cs": "class Player {}"})
        self.assertEqual({("HIGH", "meta-missing")}, self.found)

    def test_duplicate_guid(self):
        self.check({**self.BASE, "Assets/Copy.cs": "class Copy {}", "Assets/Copy.cs.meta": meta(1)})
        self.assertEqual({("HIGH", "guid-duplicate")}, self.found)

    def test_lost_script(self):
        self.check({**self.BASE, "Assets/Main.unity": scene("{fileID: 0}")})
        self.assertEqual({("HIGH", "script-missing")}, self.found)

    def test_deleted_asset_that_a_scene_uses(self):
        write(self.root, self.BASE)
        self.commit()
        (self.root / "Assets/Player.cs").unlink()
        (self.root / "Assets/Player.cs.meta").unlink()
        self.assertEqual(self.check({}, "--base", "main"), 1)
        self.assertEqual({("HIGH", "reference-to-deleted")}, self.found)
        self.check({"Assets/Player.cs": "class Player {}", "Assets/Player.cs.meta": meta(5)}, "--base", "main")
        self.assertEqual({("HIGH", "guid-changed")}, self.found)
        self.assertEqual(self.check({"Assets/Main.unity": scene(f"{{fileID: 11500000, guid: {GUIDS[5]}, type: 3}}")}, "--base", "main"), 0)

    def test_settings_and_cache(self):
        self.check({**self.BASE, "ProjectSettings/EditorSettings.asset": "%YAML 1.1\nEditorSettings:\n  m_SerializationMode: 1\n", "Library/a.info": "x"})
        self.assertEqual({("MEDIUM", "binary-scenes"), ("MEDIUM", "cache-in-git")}, self.found)


class UnityCode(GameCase):
    def code(self, text, path="Assets/A.cs", version="6000.3", **files):
        self.check({"ProjectSettings/ProjectVersion.txt": f"m_EditorVersion: {version}.2f1\n", path: text, path + ".meta": meta(1), **files})
        self.found = {f for f in self.found if f[1] != "meta-missing"}
        return self.found

    def method(self, body, name="Update", start=""):
        return self.code(f"using System.Linq;\nusing UnityEngine;\nclass A : MonoBehaviour {{\n{start}\n void {name}() {{\n{body}\n}}\n}}\n")

    def test_work_in_every_frame(self):
        for body, expected in (('var p = GameObject.Find("Player");', ("MEDIUM", "search-per-frame")), ("var r = GetComponent<Rigidbody>();", ("LOW", "search-per-frame")), ("var l = new List<int>();", ("MEDIUM", "allocation-per-frame")),
                               ("var n = enemies.Where(e => e.alive).ToList();", ("MEDIUM", "allocation-per-frame")), ("rb.AddForce(Vector3.up * power);", ("MEDIUM", "physics-in-update")), ("transform.position += transform.forward * speed;", ("MEDIUM", "frame-rate-movement")),
                               ("rb.linearVelocity = move * speed * Time.deltaTime;", ("MEDIUM", "velocity-times-delta")), ("x += speed * Time.fixedDeltaTime;", ("MEDIUM", "wrong-delta-time")), ('float x = Input.GetAxis("Mouse X") * speed * Time.deltaTime;', ("MEDIUM", "wrong-delta-time"))):
            with self.subTest(body):
                self.assertEqual({expected}, self.method(body))

    def test_ordinary_frame_code(self):
        for body in ('if (player == null) player = GameObject.Find("Player");', "if (Input.GetKeyDown(KeyCode.Space)) { var hits = new List<int>(); }", "rb.AddForce(Vector3.up * power, ForceMode.Impulse);", "transform.position += transform.forward * speed * Time.deltaTime;",
                     "transform.position += target - transform.position;", "rb.linearVelocity = move * speed;", "rb.velocity += Physics.gravity * Time.deltaTime;", 'x = "GameObject.Find(x)"; // new List<int>()', "var v = new Vector3(0, 1, 0);",
                     "Vector3 step = dir * Time.deltaTime; transform.position += step;", "timer += Time.deltaTime; if (timer > interval) { enemies.ToList(); }", "if (hit.collider.GetComponent<Enemy>() != null) score++;"):
            with self.subTest(body):
                self.assertFalse(self.method(body))
        self.assertFalse(self.method('player = GameObject.Find("Player"); list = new List<int>();', "Start"))

    def test_fixed_update(self):
        self.assertEqual({("MEDIUM", "input-in-fixed-update")}, self.method("if (Input.GetButtonDown(\"Jump\")) jump = true;", "FixedUpdate"))
        self.assertFalse(self.method("x += speed * Time.deltaTime; rb.AddForce(dir * Time.deltaTime);", "FixedUpdate"))  # deltaTime is the fixed step here

    def test_component_made_with_new(self):
        self.assertEqual({("HIGH", "behaviour-with-new")}, self.code("class B : MonoBehaviour {}\nclass C : B {}\nclass D { void F() { var c = new C(); } }"))
        self.assertFalse(self.code("class B {}\nclass C : B {}\nclass D { void F() { var c = new C(); } }"))

    def test_api_of_unity_6_5(self):
        text = "class A : MonoBehaviour { int F() { return gameObject.GetInstanceID(); } }"
        self.assertEqual({("HIGH", "removed-api")}, self.code(text, version="6000.5"))
        self.assertFalse(self.code("#if UNITY_6000_5_OR_NEWER\n#else\n" + text + "\n#endif\n", version="6000.5"))
        self.assertFalse(self.code(text))

    def test_editor_code_in_a_build(self):
        text = "using UnityEngine;\nusing UnityEditor;\nclass A { void F() { AssetDatabase.Refresh(); } }\n"
        self.assertEqual({("HIGH", "editor-code-in-build")}, self.code(text))
        self.assertFalse(self.code(text.replace("class A", "#if UNITY_EDITOR\nclass A") + "#endif\n"))
        self.assertFalse(self.code("using UnityEditor;\nclass A { }\n"))
        (self.root / "Assets/A.cs").unlink()
        (self.root / "Assets/A.cs.meta").unlink()
        self.assertFalse(self.code(text, "Assets/Editor/Tools.cs"))
        (self.root / "Assets/Editor/Tools.cs").unlink()
        (self.root / "Assets/Editor/Tools.cs.meta").unlink()
        self.assertFalse(self.code(text, "Assets/Tools/T.cs", **{"Assets/Tools/T.asmdef": json.dumps({"name": "T", "includePlatforms": ["Editor"]}), "Assets/Tools/T.asmdef.meta": meta(4)}))


class UnityNames(UnityCode):
    """Names that a script gives as text and that have to exist in the project settings."""
    TAGS = "%YAML 1.1\n--- !u!78 &1\nTagManager:\n  serializedVersion: 2\n  tags:\n  - Enemy\n  layers:\n  - Default\n  - \n  - Ground\n  m_SortingLayers:\n"
    AXES = "%YAML 1.1\nInputManager:\n  m_Axes:\n  - serializedVersion: 3\n    m_Name: Horizontal\n  - serializedVersion: 3\n    m_Name: Jump\n"
    SCENES = "%YAML 1.1\nEditorBuildSettings:\n  m_Scenes:\n  - enabled: 1\n    path: Assets/Scenes/Menu.unity\n    guid: a\n  - enabled: 0\n    path: Assets/Scenes/Boss.unity\n    guid: b\n"
    FILES = {"ProjectSettings/TagManager.asset": TAGS, "ProjectSettings/InputManager.asset": AXES, "ProjectSettings/EditorBuildSettings.asset": SCENES}

    def line(self, text, **files):
        return self.code("using UnityEngine;\nusing UnityEngine.SceneManagement;\nclass A : MonoBehaviour {\n void Go(Collider other) { " + text + " }\n}\n", **{**self.FILES, **files})

    def test_names(self):
        for text, rule in (('if (other.CompareTag("Enmy")) x = 1;', "tag-missing"), ('if (other.tag == "enemy") x = 1;', "tag-missing"), ('x = LayerMask.NameToLayer("Grund");', "layer-missing"), ('x = Input.GetAxis("Horizontl");', "input-axis-missing"),
                           ('SceneManager.LoadScene("Boss");', "scene-not-in-build"), ('SceneManager.LoadScene("Level9");', "scene-not-in-build")):
            with self.subTest(text):
                self.assertEqual({("HIGH", rule)}, self.line(text))
        self.assertIn("There is `Enemy`", (self.line('if (other.CompareTag("Enmy")) x = 1;'), self.output)[1])

    def test_right_names(self):
        for text in ('if (other.CompareTag("Enemy") || other.CompareTag("Player")) x = 1;', 'x = LayerMask.NameToLayer("Ground") + LayerMask.NameToLayer("UI");', 'x = Input.GetAxis("Horizontal");', 'SceneManager.LoadScene("menu");', 'SceneManager.LoadScene("Assets/Scenes/Menu.unity");',
                     'SceneManager.LoadScene("Level" + n);', 'SceneManager.LoadScene($"Level{n}");', 'if (shop.tag == "sale") x = 1;', '// other.CompareTag("Enmy")'):
            with self.subTest(text):
                self.assertFalse(self.line(text))
        self.assertFalse(self.line('x = Input.GetAxis("Fire9");', **{"ProjectSettings/InputManager.asset": "binary"}))

    def test_message_that_nobody_calls(self):
        for body in ("void update() { x = 1; }", "void Onenable() { x = 1; }", "void OnTriggerEnter2D(Collider c) { x = 1; }", "void OnCollisionEnter(Collision2D c) { x = 1; }"):
            with self.subTest(body):
                self.assertEqual({("HIGH", "message-never-called")}, self.code("class A : MonoBehaviour { %s }" % body))
        for text in ("class A : MonoBehaviour { void Update() { x = 1; } void OnTriggerEnter2D(Collider2D c) { x = 1; } }", "class A : MonoBehaviour { void start() { x = 1; } void Awake() { start(); } }", "class A { void update() { x = 1; } }",
                     'class A : MonoBehaviour { void start() { x = 1; } void Awake() { Invoke("start", 2f); } }'):
            with self.subTest(text):
                self.assertFalse(self.code(text))

    def test_garbage_in_every_frame(self):
        for body in ('label.text = "Score: " + score;', 'label.text = $"Score: {score}";', "label.text = score.ToString();", "var hits = Physics.OverlapSphere(p, 3f);", "foreach (var t in Input.touches) Move(t);"):
            with self.subTest(body):
                self.assertEqual({("MEDIUM", "allocation-per-frame")}, self.method(body))
        self.assertEqual({("MEDIUM", "log-per-frame")}, self.method('Debug.Log("here");'))
        for body in ('if (score != shown) { shown = score; label.text = "Score: " + score; }', "label.text = title;", "int n = Physics.OverlapSphereNonAlloc(p, 3f, buffer);", 'if (broken) Debug.Log("x");'):
            with self.subTest(body):
                self.assertFalse({f for f in self.method(body) if f[1] != "allocation-per-frame" or "changed" not in body and "shown" not in body})

    def test_garbage_in_a_helper(self):
        text = "using UnityEngine;\nclass A : MonoBehaviour {\n void Update() { %s }\n void Refresh() { var l = new List<int>(); }\n}\n"
        self.assertEqual({("MEDIUM", "allocation-per-frame")}, self.code(text % "Refresh();"))
        self.assertIn("through `Refresh`", self.output)
        self.assertFalse(self.code(text % "if (Input.GetKeyDown(KeyCode.R)) Refresh();"))

    def test_events_that_stay(self):
        text = "using UnityEngine;\npublic class Bus { public static event System.Action Hit; }\nclass A : MonoBehaviour {\n void OnEnable() { Bus.Hit += OnHit; }\n %s\n void OnHit() { x = 1; }\n}\n"
        self.assertEqual({("MEDIUM", "event-not-removed")}, self.code(text % ""))
        self.assertFalse(self.code(text % "void OnDisable() { Bus.Hit -= OnHit; }"))
        self.assertFalse(self.code((text % "").replace("Bus.Hit +=", "button.Hit +=")))  # an object of the same scene
        self.assertFalse(self.code((text % "").replace("class A : MonoBehaviour", "class A")))
        scene = "using UnityEngine.SceneManagement;\nclass A : MonoBehaviour { void Start() { SceneManager.sceneLoaded += OnLoad; } void OnLoad(Scene s, LoadSceneMode m) { x = 1; } }"
        self.assertEqual({("MEDIUM", "event-not-removed")}, self.code(scene))


GODOT = 'config_version=5\n\n[application]\nconfig/name="A"\nrun/main_scene="res://main.tscn"\n'
SCENE = '[gd_scene load_steps=2 format=3]\n\n[ext_resource type="Script" path="res://player.gd" id="1_a"]\n\n[node name="Main" type="Node2D"]\n\n[node name="Player" type="CharacterBody2D" parent="."]\nscript = ExtResource("1_a")\n\n[node name="Button" type="Button" parent="."]\n\n[connection signal="pressed" from="Button" to="Player" method="{}"]\n'


class Godot(GameCase):
    def project(self, script="extends CharacterBody2D\nfunc _on_pressed():\n\tpass\n", method="_on_pressed", **files):
        self.check({"project.godot": GODOT, "main.tscn": SCENE.format(method), "player.gd": script, **files})
        return self.found

    def test_complete_project(self):
        self.assertFalse(self.project())
        self.assertFalse(self.project(method="queue_free"))

    def test_signals(self):
        self.assertEqual({("HIGH", "signal-target-missing")}, self.project(method="_on_button_pressed"))
        base = {"base.gd": "class_name Base extends CharacterBody2D\nfunc _on_pressed():\n\tpass\n"}
        self.assertFalse(self.project("extends Base\n", **base))
        self.assertFalse(self.project('extends "res://base.gd"\n', **base))
        self.assertEqual({("HIGH", "signal-target-missing")}, self.project("extends Base\n", method="_on_other", **base))

    def test_missing_files(self):
        self.check({"project.godot": GODOT + '\n[autoload]\nState="*res://state.gd"\n', "main.tscn": SCENE.format("queue_free")})
        self.assertEqual({(f["path"], f["severity"]) for f in self.rule("path-missing")}, {("project.godot", "HIGH"), ("main.tscn", "HIGH")})
        self.assertEqual({("HIGH", "path-missing")}, self.project('extends Node\nvar a = preload("res://gone.tscn")\nfunc _on_pressed():\n\tpass\n', **{"project.godot": GODOT}))
        self.assertEqual({("MEDIUM", "path-missing")}, self.project('extends Node\nfunc _on_pressed():\n\tload("res://gone.tscn")\n'))
        self.assertFalse(self.project('extends Node\n# preload("res://gone.tscn")\nfunc _on_pressed():\n\tload("res://level_%d.tscn" % n)\n\tload("res://addons/gut/gut.gd")\n'))

    def test_scene_that_code_names(self):
        go = "extends Node\nfunc _on_pressed():\n\t{}\n"
        self.assertEqual({("HIGH", "path-missing")}, self.project(go.format('get_tree().change_scene_to_file("res://scenes/Lost.tscn")')))
        self.assertIn("scene does not change", self.output)
        self.assertEqual({("MEDIUM", "path-missing")}, self.project('extends Node\nconst NEXT := "res://scenes/Lost.tscn"\nfunc _on_pressed():\n\tgo(NEXT)\n'))
        for quiet in ('get_tree().change_scene_to_file("res://main.tscn")', 'get_tree().change_scene_to_file("res://level_%d.tscn" % n)', 'if ResourceLoader.exists("res://mods/a.tscn"): go()', '# change_scene_to_file("res://scenes/Lost.tscn")'):
            with self.subTest(quiet):
                self.assertFalse(self.project(go.format(quiet)))

    def test_file_that_git_ignores(self):
        write(self.root, {".gitignore": "bought/\n", "a.txt": "x"})
        self.commit()
        self.project('extends Node\nvar a = preload("res://bought/tree.tscn")\nfunc _on_pressed():\n\tpass\n')
        self.assertFalse(self.found)
        self.assertIn(".gitignore", self.output)

    def test_saves(self):
        go = 'extends Node\nconst SAVE_DIR := "{}"\nfunc _on_pressed():\n\t{}\n'
        for line in ('var f = FileAccess.open(SAVE_DIR + "/a.json", FileAccess.WRITE)', 'ResourceSaver.save(data, SAVE_DIR + "/a.tres")', "DirAccess.make_dir_absolute(SAVE_DIR)", 'config.save("res://settings.cfg")'):
            with self.subTest(line):
                self.assertEqual({("HIGH", "save-in-res")}, self.project(go.format("res://saves", line)))
        for line in ('var f = FileAccess.open(SAVE_DIR + "/a.json", FileAccess.READ)', 'var f = FileAccess.open("user://a.json", FileAccess.WRITE)', 'if OS.has_feature("editor"):\n\t\tDirAccess.make_dir_absolute(SAVE_DIR)'):
            with self.subTest(line):
                self.assertFalse(self.project(go.format("res://saves", line)))
        self.assertFalse(self.project(go.format("user://saves", "DirAccess.make_dir_absolute(SAVE_DIR)")))
        write(self.root, {"tools/bake.gd": 'extends Node\nfunc go():\n\tDirAccess.make_dir_absolute("res://baked")\n'})
        self.assertFalse(self.project())  # a tool of the author, in no scene
        self.assertFalse(self.project("@tool\n" + go.format("res://saves", "DirAccess.make_dir_absolute(SAVE_DIR)")))

    def test_input_actions_and_groups(self):
        settings = {"project.godot": GODOT + '\n[input]\n\njump={\n"deadzone": 0.5\n}\nmove_left={\n}\n'}
        go = "extends Node\nfunc _on_pressed():\n\t{}\n"
        self.assertEqual({("HIGH", "input-action-missing")}, self.project(go.format('if Input.is_action_pressed("jmp"): pass'), **settings))
        self.assertIn("There is `jump`", self.output)
        for quiet in ('if Input.is_action_pressed("jump"): pass', 'if event.is_action_pressed("ui_accept"): pass', "if Input.is_action_pressed(name): pass", 'InputMap.add_action("dash"); Input.is_action_pressed("dash")'):
            self.assertFalse(self.project(go.format(quiet), **settings), quiet)
        self.assertEqual({("MEDIUM", "group-missing")}, self.project(go.format('get_tree().call_group("enemis", "stop")')))
        self.assertFalse(self.project(go.format('add_to_group("enemies"); get_tree().call_group("enemies", "stop")')))

    def test_node_paths(self):
        go = "extends CharacterBody2D\n@onready var a = {}\nfunc _on_pressed():\n\tpass\n"
        self.assertEqual({("HIGH", "node-missing")}, self.project(go.format("$Sprite")))
        with_child = SCENE.format("_on_pressed").replace("[connection", '[node name="Sprite" type="Sprite2D" parent="Player"]\n\n[connection')
        self.assertFalse(self.project(go.format("$Sprite"), **{"main.tscn": with_child}))
        self.assertFalse(self.project(go.format('$"../Button"')))
        self.assertFalse(self.project(go.format("$Sprite") + "func _enter_tree():\n\tadd_child(make())\n"))

    def test_physics_step(self):
        go = "extends CharacterBody2D\nfunc _on_pressed():\n\tpass\nfunc {}(delta):\n\t{}\n"
        self.assertEqual({("MEDIUM", "physics-in-process")}, self.project(go.format("_process", "velocity.x = 9\n\tmove_and_slide()")))
        self.assertFalse(self.project(go.format("_physics_process", "velocity.x = 9\n\tmove_and_slide()")))
        self.assertEqual({("MEDIUM", "moves-without-collision")}, self.project(go.format("_physics_process", "position += direction * speed * delta")))
        self.assertFalse(self.project(go.format("_physics_process", "position += direction * speed * delta").replace("CharacterBody2D", "Node2D")))
        self.assertEqual({("MEDIUM", "connect-per-frame")}, self.project(go.format("_process", "button.pressed.connect(_on_pressed)")))
        self.assertFalse(self.project(go.format("_ready", "button.pressed.connect(_on_pressed)").replace("(delta)", "()")))

    def test_custom_signal_in_csharp(self):
        """Godot takes its own signals off a freed node, but not a custom signal of a C# class."""
        files = {"project.godot": GODOT + '\n[autoload]\nGame="*res://Game.cs"\n', "Game.cs": "public partial class Game : Node { public static Game Instance; [Signal] public delegate void ScoreChangedEventHandler(int n); }\n"}
        hud = "public partial class Hud : Label {{ public override void _Ready() {{ Game.Instance.ScoreChanged += Show; }} {} void Show(int n) {{ }} }}\n"
        self.assertEqual({("MEDIUM", "event-not-removed")}, self.project(**files, **{"Hud.cs": hud.format("")}))
        self.assertFalse(self.project(**files, **{"Hud.cs": hud.format("public override void _ExitTree() { Game.Instance.ScoreChanged -= Show; }")}))

    def test_upper_and_lower_case(self):
        self.project('extends Node\nvar a = preload("res://Art/Hero.tscn")\nfunc _on_pressed():\n\tpass\n', **{"art/hero.tscn": "[gd_scene format=3]\n"})
        self.assertEqual({("HIGH", "path-missing")}, self.found)
        self.assertIn("spelled art/hero.tscn", self.output)

    def test_godot_3_code(self):
        for line, new in (("onready var a = 1", "@onready"), ("export var a = 1", "@export"), ("var a setget b", "set"), ("tool", "@tool")):
            with self.subTest(line):
                self.assertEqual({("HIGH", "godot-3-syntax")}, self.project(f"{line}\nfunc _on_pressed():\n\tpass\n"))
                self.assertIn(new, self.output)
        for line in ('yield(get_tree(), "idle_frame")', 'button.connect("pressed", self, "_go")', "velocity = move_and_slide(velocity)", "var a = scene.instance()"):
            with self.subTest(line):
                self.assertEqual({("HIGH", "godot-3-syntax")}, self.project(f"extends Node\nfunc _on_pressed():\n\t{line}\n"))
        self.assertEqual({("HIGH", "godot-3-syntax")}, self.project("extends KinematicBody2D\nfunc _on_pressed():\n\tpass\n"))
        new = '@tool\nextends CharacterBody2D\n@onready var a = $"../Button"\n@export var b := 1\nfunc _on_pressed():\n\tawait get_tree().process_frame\n\tbutton.pressed.connect(_go)\n\tbutton.connect("pressed", _go)\n\tmove_and_slide()\n\tprint("yield(")\n\tremote.enabled = func(): var x = 1\n'
        self.assertFalse(self.project(new))
        old = 'extends KinematicBody2D\nonready var a = 1\nfunc _on_pressed():\n\tpass\n'
        self.assertFalse(self.project(old, **{"project.godot": GODOT.replace("=5", "=4")}))

    def test_every_frame(self):
        frame = "extends CharacterBody2D\nfunc _on_pressed():\n\tpass\nfunc {}(delta):\n\t{}\n"
        self.assertEqual({("MEDIUM", "frame-rate-movement"), ("MEDIUM", "moves-without-collision")}, self.project(frame.format("_process", "position.x += speed")))
        self.assertEqual({("MEDIUM", "velocity-times-delta")}, self.project(frame.format("_physics_process", "velocity = direction * speed * delta")))
        self.assertEqual({("LOW", "lookup-per-frame")}, self.project(frame.format("_process", '$Label.text = "x"')))
        for name, line in (("_process", "position.x += speed * delta"), ("_physics_process", "velocity.y += gravity * delta"), ("_physics_process", "velocity = direction * speed"), ("_physics_process", "velocity = velocity.lerp(target, 4 * delta)"), ("_process", "position += event.relative")):
            with self.subTest(line):
                self.assertFalse(self.project(frame.format(name, line).replace("CharacterBody2D", "Node2D")))

    def test_export_password(self):
        secret = "Kk7" + "zz-41x"
        self.project(**{"export_presets.cfg": f'[preset.0.options]\nkeystore/release_password="{secret}"\nkeystore/debug_password="android"\n'})
        self.assertEqual({("HIGH", "export-secret")}, self.found)
        self.assertNotIn(secret, self.output)


class Unreal(GameCase):
    HEADER = "#pragma once\n#include \"X.generated.h\"\nUCLASS()\nclass AHero : public ACharacter\n{{\n\tGENERATED_BODY()\npublic:\n\tAHero();\n\t{}\n\tUMeshComponent* GetMesh() const;\nprivate:\n\tint32 Lives = 3;\n}};\n"

    def test_pointer_without_uproperty(self):
        self.check({"G.uproject": "{}", "Source/G/Hero.h": self.HEADER.format("UStaticMeshComponent* Mesh = nullptr;")})
        self.assertEqual({("MEDIUM", "pointer-not-tracked")}, self.found)
        for quiet in ("UPROPERTY(EditAnywhere)\n\tUStaticMeshComponent* Mesh;", "UPROPERTY()\n\tTObjectPtr<UMesh> Mesh;", "TWeakObjectPtr<AActor> Target;", "static UWorld* World;", "FTimerHandle Timer;", "// UObject* Old;"):
            with self.subTest(quiet):
                self.check({"Source/G/Hero.h": self.HEADER.format(quiet)})
                self.assertFalse(self.found)


class Runs(GameCase):
    def test_base_and_subfolder(self):
        frame = "extends Node2D\nfunc _process(delta):\n\tposition.x += speed\n"
        write(self.root, {"project.godot": GODOT.replace('run/main_scene="res://main.tscn"\n', ""), "a/old.gd": frame})
        self.commit()
        self.check({"b/new.gd": frame}, "--base", "main")
        self.assertEqual([f["path"] for f in self.data["findings"]], ["b/new.gd"])
        self.check({}, "a")
        self.assertEqual([f["path"] for f in self.data["findings"]], ["a/old.gd"])

    def test_nothing_here_and_odd_paths(self):
        self.assertEqual(self.check({"a.txt": "x"}), 2)
        self.assertEqual(self.check({}, "missing"), 2)
        self.assertEqual(self.check({"mein Spiel ü/project.godot": GODOT}, "mein Spiel ü"), 1)

    def test_reason_accepts_a_finding(self):
        self.assertEqual(self.check({"project.godot": "config_version=5\n", "a.gd": "extends Node2D\nfunc _process(delta):\n\t# apei-allow: a retro effect\n\tposition.x += speed\n"}, "--strict"), 0)
        self.assertEqual(len(self.data["allowed"]), 1)


if __name__ == "__main__":
    unittest.main()
