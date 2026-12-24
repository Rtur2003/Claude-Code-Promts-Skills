"""Rules for Godot: paths and signals between scenes and scripts, Godot 3 code in Godot 4 projects, GDScript that runs every frame."""

import re

import apei_code
import apei_report
import csharp_events
from godot_names import GodotNames

TAG = re.compile(r'^\[(\w+)((?:[^\]"]|"(?:[^"\\]|\\.)*"|\[[^\]]*\])*)\]', re.M)
ATTRIBUTE = re.compile(r'(\w+)=(?:"((?:[^"\\]|\\.)*)"|ExtResource\(\s*"?([^")\s]+)"?\s*\)|(\d+))')
GENERATED = re.compile(r"res://(\.godot|\.import|\.mono)/|\.translation$|^res://(android|script_templates)/")
# https://github.com/godotengine/godot-docs/blob/master/tutorials/migrating/upgrading_to_godot_4.rst
RENAMED_CLASSES = {
    "KinematicBody": "CharacterBody3D", "KinematicBody2D": "CharacterBody2D", "Spatial": "Node3D", "RigidBody": "RigidBody3D", "StaticBody": "StaticBody3D", "Area": "Area3D", "Position2D": "Marker2D",
    "Position3D": "Marker3D", "RayCast": "RayCast3D", "Camera": "Camera3D", "MeshInstance": "MeshInstance3D", "CollisionShape": "CollisionShape3D", "Navigation2D": "Node2D", "ToolButton": "Button",
    "PoolStringArray": "PackedStringArray", "PoolByteArray": "PackedByteArray", "PoolIntArray": "PackedInt32Array", "PoolRealArray": "PackedFloat32Array", "PoolVector2Array": "PackedVector2Array", "PoolColorArray": "PackedColorArray",
    "VisibilityNotifier2D": "VisibleOnScreenNotifier2D", "Particles2D": "GPUParticles2D", "AnimatedSprite": "AnimatedSprite2D", "Sprite": "Sprite2D",
}
RENAMED_CALLS = {"deg2rad": "deg_to_rad", "rad2deg": "rad_to_deg", "rand_range": "randf_range", "linear2db": "linear_to_db", "db2linear": "db_to_linear", "stepify": "snapped", "range_lerp": "remap"}
STEP = re.compile(r"(?i)speed|velocity|gravity|direction|motion|^vector[23]$|^\d")


class Script:
    """A GDScript file: its functions with their bodies, read by indentation."""

    def __init__(self, name, text):
        self.name, self.lines = name, text.splitlines()
        self.tokens = apei_code.tokenize(text, "python")
        self.words = {t.text for t in self.tokens if t.kind == "name"}
        self.rows = {}
        for t in self.tokens:
            self.rows.setdefault(t.line, []).append(t)
        self.extends = self.class_name = None
        self.functions = {}
        order = sorted(self.rows)
        for position, number in enumerate(order):
            words = [t.text for t in self.rows[number]]
            top = not re.match(r"\s", self.lines[number - 1] if number <= len(self.lines) else "")
            if words[0] == "class_name" and len(words) > 1:
                self.class_name = words[1]
            if "extends" in words and top and self.extends is None and words[0] != "class" and words.index("extends") + 1 < len(words):
                self.extends = words[words.index("extends") + 1]
            if "func" in words and top:
                name_at = words.index("func") + 1
                if name_at < len(words):
                    end = position + 1
                    while end < len(order) and (re.match(r"\s", self.lines[order[end] - 1]) or self.lines[order[end] - 1].startswith(")")):
                        end += 1
                    self.functions[words[name_at]] = (number, order[position:end])


class Project:
    def __init__(self, prefix, name, text):
        self.prefix, self.name, self.text = prefix, name, text
        match = re.search(r"(?m)^config_version=(\d+)", text)
        self.major = 4 if match and int(match.group(1)) >= 5 else 3 if match else 0


class Godot(GodotNames):
    def __init__(self, tree, report):
        self.tree, self.report, self.ignored = tree, report, {}

    def run(self):
        markers = [n for n in self.tree.names if n.rsplit("/", 1)[-1] == "project.godot"]
        if not markers:
            return
        prefixes = [m[:-len("project.godot")] for m in markers]
        ignored = [n[:-len(".gdignore")] for n in self.tree.names if n.endswith("/.gdignore")]
        for prefix, marker in zip(prefixes, markers):
            project = Project(prefix, marker, self.tree.text(marker) or "")
            nested = [p for p in prefixes if p != prefix and p.startswith(prefix)] + ignored
            self.files = [n for n in self.tree.names if n.startswith(prefix) and not any(n.startswith(p) for p in nested)]
            self.report.checked += 1
            self.project(project)
        gone = [n for n, left_out in self.ignored.items() if left_out]
        if gone:
            self.report.note(f"{len(gone)} file(s) that scenes or scripts name are missing here and are listed in .gitignore, such as {gone[0]}. A fresh clone or a build server does not have them.")

    def project(self, project):
        self.known = set(self.files)
        self.lower = {n.lower(): n for n in self.files}
        self.scripts, self.scenes, self.classes = {}, {}, {}
        self.uids = self.known_uids()
        for name in self.files:
            if name.endswith(".gd"):
                text = self.tree.text(name)
                if text is None:
                    self.report.skip(name, "binary, too large, or unreadable")
                    continue
                self.report.checked += 1
                self.scripts[name] = Script(name, text)
                if self.scripts[name].class_name:
                    self.classes[self.scripts[name].class_name] = name
        self.settings(project)
        for name in self.files:
            if name.endswith((".tscn", ".tres")):
                self.scene(project, name)
        self.lookups, own = [], []
        for name, script in self.scripts.items():
            addon = "/addons/" in "/" + name[len(project.prefix):]
            self.script_paths(project, script)
            if project.major == 4 and not addon:
                self.old_syntax(script)
            if not addon:
                self.per_frame(project, script)
                own.append(script)
        self.names(project, own)
        self.csharp(project)

    def csharp(self, project):
        """Godot does not take a custom C# signal off a freed node. An autoload lives as long as the game."""
        sources = {n: self.tree.text(n) or "" for n in self.files if n.endswith(".cs") and "/addons/" not in "/" + n[len(project.prefix):]}
        static, signals = csharp_events.declared(sources)
        always = {p.rsplit("/", 1)[-1][:-3] for p in re.findall(r"(?m)^\w+=\"\*?res://([^\"]+\.cs)\"", self.section(project.text, "autoload"))}
        lasting = {name: signals[name] for name in always if name in signals}
        for name, text in sources.items():
            self.report.checked += 1
            if re.search(r":\s*(Godot\.)?(Node|Control|CharacterBody|Area|Sprite|Label|Button|Panel|Canvas|Rigid)\w*", text) and name.rsplit("/", 1)[-1][:-3] not in always:
                csharp_events.leaks(name, text, lambda i, tokens: True, static, lasting, self.report)
        if self.lookups:
            first, count = self.lookups[0], len(self.lookups)
            self.add("LOW", "lookup-per-frame", *first, ("This function looks up a node by path in every frame" if count == 1 else f"{count} scripts look up nodes by path in every frame; this is the first")
                     + ". Keep the node in a variable: " + ("`@onready var label = $Label`." if project.major == 4 else "`onready var label = $Label`."))

    def known_uids(self):
        found = {}
        for name in self.files:
            if name.endswith((".uid", ".import")):
                if match := re.search(r"uid://\w+", (self.tree.text(name) or "")[:3000]):
                    found[match.group()] = name.rsplit(".", 1)[0]
        return found

    # --- paths ---------------------------------------------------------------------------------------------------------

    def path_problem(self, project, path, uid=None):
        """(severity, what is wrong) for a res:// path, or None."""
        path = path.split("::")[0]
        if not path.startswith("res://") or GENERATED.search(path) or path == "res://" or "%" in path or "{" in path:
            return None
        name = project.prefix + re.sub(r"/+", "/", path[6:])
        if name in self.known or (self.tree.root / name).is_file() and self.exact(name):
            return None
        other = self.lower.get(name.lower())
        if other:
            return "HIGH", f"`{path}` is spelled {other[len(project.prefix):]} on disk. Windows and macOS find it, but the exported game and Linux do not."
        if (self.tree.root / name).is_dir() or name.endswith("/"):
            return None
        addon = re.match(r"res://addons/([^/]+)", path)
        if addon and not any(n.startswith(f"{project.prefix}addons/{addon.group(1)}/") for n in self.files):
            return None  # an add-on that is installed and not committed
        if uid and uid in self.uids:
            return "LOW", f"`{path}` does not exist; Godot finds the file through its UID ({self.uids[uid]}). Save the scene again to store the new path."
        if self.left_out(name):
            return None
        return "HIGH", f"`{path}` does not exist."

    def left_out(self, name):
        """The file is in .gitignore: its absence here is a decision, and the author has it."""
        if name not in self.ignored:
            self.ignored[name] = apei_report.git(self.tree.root, "check-ignore", "-q", "--no-index", "--", name) is not None
        return self.ignored[name]

    def exact(self, name):
        try:
            return name.rsplit("/", 1)[-1] in {p.name for p in (self.tree.root / name).parent.iterdir()}
        except OSError:
            return False

    def settings(self, project):
        lines, section = project.text.splitlines(), ""
        for number, line in enumerate(lines, 1):
            if match := re.match(r"\[(\w+)\]", line):
                section = match.group(1)
            elif match := re.match(r'(?:run/main_scene|config/icon|[\w/]+)="\*?(res://[^"]+)"', line):
                main, auto = line.startswith("run/main_scene"), section == "autoload"
                problem = self.path_problem(project, match.group(1)) if main or auto else None
                if problem:
                    self.report.add(problem[0], "path-missing", project.name, number, problem[1] + (" It is the main scene, so the game does not start." if main else " It is an autoload."))
        for name in self.files:
            if name.endswith("export_presets.cfg"):
                for number, line in enumerate((self.tree.text(name) or "").splitlines(), 1):
                    match = re.match(r'([\w/]*(?:password|script_encryption_key|encryption_key|api_key)[\w/]*)="([^"]{4,})"', line)
                    if match and "debug" not in match.group(1):
                        self.report.add("HIGH", "export-secret", name, number, f"`{match.group(1)}` is stored in the repository. Godot 4 keeps passwords in .godot/export_credentials.cfg, which stays out of git. Remove the value and change it.")
            elif re.search(r"(^|/)\.godot/", name):
                self.report.add("MEDIUM", "cache-in-git", name, 0, "The .godot folder is in the repository. Godot makes it again, and it can hold export passwords. Ignore it and run `git rm -r --cached .godot`.")
                break

    def scene(self, project, name):
        text = self.tree.text(name)
        if text is None:
            return self.report.skip(name, "too large or unreadable")
        self.report.checked += 1
        resources, nodes, connections = {}, {}, []
        lines = None
        for match in TAG.finditer(text):
            kind = match.group(1)
            if kind not in ("ext_resource", "node", "connection"):
                continue
            values = {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) or m.group(4) for m in ATTRIBUTE.finditer(match.group(2))}
            line = text.count("\n", 0, match.start()) + 1
            if kind == "ext_resource":
                resources[values.get("id")] = values.get("path", "")
                problem = self.path_problem(project, values.get("path", ""), values.get("uid"))
                if problem:
                    lines = lines or text.splitlines()
                    self.report.add(problem[0], "path-missing", name, line, problem[1] + (" The scene loads without it, or not at all." if problem[0] == "HIGH" and "does not exist" in problem[1] else ""))
            elif kind == "node":
                parent = values.get("parent")
                path = "." if parent is None else values.get("name", "") if parent == "." else f"{parent}/{values.get('name', '')}"
                end = text.find("\n[", match.end())
                body = text[match.end():end if end >= 0 else len(text)]
                script = re.search(r'(?m)^script = ExtResource\(\s*"?([^")\s]+)', body)
                off = re.search(r"(?m)^script = null", body)
                if re.search(r"(?m)^script = SubResource", body):
                    nodes[path] = ("?", None)  # written inside the scene
                    continue
                nodes[path] = (resources.get(script.group(1)) if script else "" if off else None, resources.get(values.get("instance")) if values.get("instance") else None)
            else:
                connections.append((values, line))
        self.scenes[name] = nodes
        for values, line in connections:
            self.connection(project, name, nodes, values, line)
        return None

    def script_of(self, project, nodes, path, depth=0):
        """The script file of a node: its own, or that of the root of the scene it is an instance of. None = not known, "" = none."""
        node = nodes.get(path)
        if node is None or depth > 8:
            return None
        if node[0] is not None:
            return node[0]
        if node[1] is None:
            return ""
        scene = project.prefix + node[1][6:]
        if not scene.endswith(".tscn") or scene not in self.known:
            return None
        if scene not in self.scenes:
            text = self.tree.text(scene) or ""
            resources = {}
            for match in TAG.finditer(text):
                values = {m.group(1): m.group(2) if m.group(2) is not None else m.group(3) or m.group(4) for m in ATTRIBUTE.finditer(match.group(2))}
                if match.group(1) == "ext_resource":
                    resources[values.get("id")] = values.get("path", "")
                elif match.group(1) == "node":
                    end = text.find("\n[", match.end())
                    script = re.search(r'(?m)^script = ExtResource\(\s*"?([^")\s]+)', text[match.end():end if end >= 0 else len(text)])
                    return self.script_of(project, {".": (resources.get(script.group(1)) if script else None, resources.get(values.get("instance")) if values.get("instance") else None)}, ".", depth + 1)
            return None
        return self.script_of(project, self.scenes[scene], ".", depth + 1)

    def connection(self, project, name, nodes, values, line):
        if "/addons/" in "/" + name[len(project.prefix):]:
            return  # somebody else's scene
        method, target = values.get("method", ""), values.get("to", ".")
        script = self.script_of(project, nodes, target)
        if script in (None, "?") or not method:
            return
        if script == "":
            if method.startswith("_on_"):
                self.report.add("HIGH", "signal-target-missing", name, line, f"The signal `{values.get('signal')}` calls `{method}` on the node `{target}`, which has no script. Nothing happens but an error in the log. Remove the connection or add the script.")
            return
        found = self.has_method(project, project.prefix + script[6:], method)
        if found is False:
            self.report.add("HIGH", "signal-target-missing", name, line, f"The signal `{values.get('signal')}` calls `{method}`, but {script} has no such function. Nothing happens but an error in the log. Rename one of them, or remove the connection.")

    def has_method(self, project, file, method, depth=0):
        """True, False, or None when a base class or another language hides the answer."""
        script = self.scripts.get(file)
        if not script or depth > 10:
            return None
        if method in script.functions:
            return True
        base = script.extends or "RefCounted"
        if base.startswith(("\"", "'")):
            path = base[1:-1]
            return self.has_method(project, project.prefix + path[6:] if path.startswith("res://") else file.rsplit("/", 1)[0] + "/" + path, method, depth + 1)
        if base in self.classes:
            return self.has_method(project, self.classes[base], method, depth + 1)
        return False if method.startswith("_") else None  # a built-in method such as queue_free is fine

    # --- GDScript --------------------------------------------------------------------------------------------------------

    def script_paths(self, project, script):
        tokens = script.tokens
        for i, token in enumerate(tokens[:-3]):
            if token.text in ("preload", "load") and tokens[i + 1].text == "(" and tokens[i + 2].kind == "string" and tokens[i + 3].text in (")", ",") and (i == 0 or tokens[i - 1].text != "."):
                path = tokens[i + 2].text.strip("\"'")
                problem = self.path_problem(project, path)
                if problem:
                    severity = problem[0] if token.text == "preload" or "spelled" in problem[1] else "MEDIUM"
                    self.report.add(severity, "path-missing", script.name, token.line, problem[1] + (" The script does not compile." if token.text == "preload" and "does not exist" in problem[1] else ""), allow_in=script.lines)

    def add(self, severity, rule, script, line, message):
        self.report.add(severity, rule, script.name, line, message, allow_in=script.lines)

    def old_syntax(self, script):
        shown = set()

        def once(line, what, message):
            if what not in shown:
                shown.add(what)
                self.add("HIGH", "godot-3-syntax", script, line, message)
        for number in sorted(script.rows):
            row = script.rows[number]
            words = [t.text for t in row]
            first = words[0]
            if first in ("onready", "export", "puppet", "remotesync", "master", "remote", "puppetsync") and (words[1:2] in (["var"], ["func"]) and words[1:3] != ["func", "("] or first == "export" and words[1:2] == ["("] and "var" in words):
                new = {"onready": "@onready var", "export": "@export var"}.get(first, "@rpc")
                once(number, first, f"`{first}` without @ is Godot 3; the script does not compile in Godot 4. Write `{new}`" + (" with a type instead of a hint in brackets." if first == "export" else "."))
            elif words == ["tool"]:
                once(number, "tool", "`tool` is Godot 3; write `@tool`.")
            elif "setget" in words[1:] and "var" in words:
                once(number, "setget", "`setget` is gone in Godot 4. Write `var x: set = set_x, get = get_x`, or the functions in the declaration.")
            elif first == "extends" and len(words) > 1 and words[1] in RENAMED_CLASSES and words[1] not in self.classes:
                once(number, words[1], f"`{words[1]}` is called `{RENAMED_CLASSES[words[1]]}` in Godot 4.")
            for i, word in enumerate(words):
                follows, before = words[i + 1] if i + 1 < len(words) else "", words[i - 1] if i else ""
                if row[i].kind == "string":
                    continue
                if word == "yield" and follows == "(" and before not in (".", "func"):
                    once(number, "yield", "`yield` is gone in Godot 4. Write `await object.signal`.")
                elif word in RENAMED_CALLS and follows == "(" and before not in (".", "func") and word not in script.functions:
                    once(number, word, f"`{word}` is called `{RENAMED_CALLS[word]}` in Godot 4.")
                elif word == "instance" and follows == "(" and words[i + 2:i + 3] == [")"] and before == ".":
                    once(number, "instance", "`PackedScene.instance()` is called `instantiate()` in Godot 4.")
                elif word == "File" and words[i + 1:i + 3] == [".", "new"]:
                    once(number, "File", "The class `File` is gone in Godot 4. Use `FileAccess.open(path, FileAccess.READ)`.")
                elif word in ("move_and_slide", "move_and_slide_with_snap") and follows == "(" and words[i + 2:i + 3] != [")"] and before not in ("func", ".") and i + 2 < len(words) and word not in script.functions:
                    once(number, word, "`move_and_slide` takes no arguments in Godot 4. Set the property `velocity` of CharacterBody and call `move_and_slide()`.")
                elif word == "connect" and follows == "(" and before not in ("func",) and re.match(r"^[\"'][\w ]+[\"']$", "".join(words[i + 2:i + 3])) and self.old_connect(words[i + 1:]):
                    once(number, "connect", "`connect(\"signal\", object, \"method\")` is Godot 3. Write `object.signal.connect(method)`.")

    @staticmethod
    def old_connect(words):
        depth, parts = 0, [[]]
        for w in words:
            depth += (w in "([{") - (w in ")]}")
            if depth == 0:
                break
            if w == "," and depth == 1:
                parts.append([])
            elif not (w == "(" and depth == 1 and parts == [[]]):
                parts[-1].append(w)
        return len(parts) >= 3 and len(parts[2]) == 1 and parts[2][0][:1] in "\"'"

    def per_frame(self, project, script):
        body_class = self.base_of(script)
        for name in ("_process", "_physics_process"):
            if name not in script.functions:
                continue
            start, rows = script.functions[name]
            words = [t.text for number in rows for t in script.rows[number]]
            header = [t.text for t in script.rows[start]]
            delta = header[header.index("(") + 1] if "(" in header and header.index("(") + 1 < len(header) else ""
            uses_delta = words.count(delta) > 1 or "get_process_delta_time" in words or "get_physics_process_delta_time" in words
            looked = False
            for number in rows[1:]:
                row = script.rows[number]
                line = [t.text for t in row]
                if not looked and not re.match(r"\s*(if|elif|while|return)\b", script.lines[number - 1]) and self.looks_up(row):
                    looked = True
                    if not self.lookups or self.lookups[-1][0] is not script:
                        self.lookups.append((script, number))
                if len(line) > 2 and body_class.startswith("CharacterBody") and line[0] == "velocity" and self.scaled(line, delta):
                    self.add("MEDIUM", "velocity-times-delta", script, number, "`move_and_slide()` already multiplies `velocity` with the delta time. Twice makes the body almost stand still and depend on the frame rate. Remove `delta` here (a change of velocity, such as gravity, still needs it).")
                if name == "_process" and not uses_delta and self.moves(line):
                    self.add("MEDIUM", "frame-rate-movement", script, number, f"This moves by a fixed step per frame, so it runs faster on a faster computer. Multiply with `{delta.lstrip('_') or 'delta'}`.")

    def base_of(self, script, depth=0):
        base = script.extends or ""
        if base in self.classes and depth < 10 and self.classes[base] != script.name:
            return self.base_of(self.scripts[self.classes[base]], depth + 1)
        return base

    @staticmethod
    def looks_up(row):
        for i, token in enumerate(row):
            if token.text == "$" and i + 1 < len(row) or token.text == "get_node" and i + 2 < len(row) and row[i + 2].kind == "string" and (i == 0 or row[i - 1].text != "."):
                return True
        return False

    @staticmethod
    def scaled(line, delta):
        """`velocity = direction * speed * delta`, but not `velocity = velocity + gravity * delta` or a call that takes delta."""
        at = 1 if line[1] in ("=",) else 3 if line[1] == "." and len(line) > 4 and line[3] == "=" else 0
        if not at or not delta:
            return False
        depth, factor = 0, False
        for i in range(at + 1, len(line)):
            depth += (line[i] in "([{") - (line[i] in ")]}")
            if line[i] in ("velocity", "+", "-", "/") and depth == 0:
                return False
            if line[i] == delta and depth == 0 and line[i - 1] == "*":
                factor = True
        return factor

    @staticmethod
    def moves(line):
        if len(line) < 3:
            return False
        if line[0] in ("position", "global_position", "rotation", "rotation_degrees") and ("+=" in line[1:4] or "-=" in line[1:4]):
            at = line.index("+=") if "+=" in line else line.index("-=")
            return any(STEP.search(w) for w in line[at + 1:]) and not any(w in ("relative", "lerp", "event") for w in line)
        return line[0] in ("translate", "rotate", "rotate_y", "rotate_x", "rotate_z", "translate_object_local") and line[1] == "(" and any(STEP.search(w) for w in line[2:])
