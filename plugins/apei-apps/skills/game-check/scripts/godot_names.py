"""More Godot rules: scenes named in code, saves, input actions, node paths, groups, movement outside the physics step, and signals."""

import re

import apei_code
from unity_names import near

SCENE_CALLS = {"change_scene_to_file", "change_scene"}
EXISTS = {"exists", "file_exists", "dir_exists", "dir_exists_absolute", "is_action", "has_action", "begins_with", "trim_prefix"}
WRITERS = {"save", "save_encrypted", "save_encrypted_pass", "make_dir", "make_dir_absolute", "make_dir_recursive", "make_dir_recursive_absolute", "store_buffer", "save_png", "save_jpg", "save_webp"}
ACTIONS = {"is_action_pressed": 0, "is_action_just_pressed": 0, "is_action_just_released": 0, "is_action_released": 0, "get_action_strength": 0, "get_action_raw_strength": 0, "get_axis": (0, 1), "get_vector": (0, 1, 2, 3), "action_press": 0, "action_release": 0, "is_action": 0}
FILE = re.compile(r"^res://[^%{}*]+\.(tscn|scn|tres|res|gd|gdshader|png|jpg|webp|svg|ogg|wav|mp3|json|ttf|otf|glb|gltf)$")


class GodotNames:
    """Mixed into Godot, which gives `add`, `path_problem`, `scripts`, `scenes`, `classes`, and `tree`."""

    def names(self, project, own):
        """`own` are the scripts that belong to the game and not to an add-on."""
        self.actions, dynamic = self.input_actions(project), any("InputMap" in s.words for s in self.scripts.values())
        self.groups, group_known = self.known_groups(project)
        parents = {s.extends for s in self.scripts.values()} | {(s.extends or "").strip("\"'").rsplit("/", 1)[-1] for s in self.scripts.values()}
        scenes_of = {}
        for scene, nodes in self.scenes.items():
            for path, node in nodes.items():
                if node[0] and node[0] != "?":
                    scenes_of.setdefault(project.prefix + node[0][6:], []).append((scene, path))
        self.running = self.reached(project, scenes_of)
        for script in own:
            if apei_code.TEST_PATH.search(script.name):
                continue
            self.files_in_strings(project, script)
            self.saves(script)
            if self.actions is not None and not dynamic:
                self.input_names(script)
            if group_known:
                self.group_names(script)
            self.outside_physics(project, script)
            self.connections(script)
            if script.class_name not in parents and script.name.rsplit("/", 1)[-1] not in parents:
                self.node_paths(project, script, scenes_of.get(script.name, []))

    def reached(self, project, scenes_of):
        """Scripts that run in the game: in a scene, an autoload, or named by another script. The rest are tools of the author."""
        found = set(scenes_of) | {project.prefix + p for p in re.findall(r"(?m)^\w+=\"\*?res://([^\"]+\.gd)\"", project.text)}
        named = {n for s in self.scripts.values() for n in s.words}
        paths = {t.text.strip("\"'") for n, s in self.scripts.items() for t in s.tokens if t.kind == "string" and ".gd" in t.text and not t.text.strip("\"'").endswith("/" + n[len(project.prefix):])}
        return found | {n for n, s in self.scripts.items() if s.class_name in named and any(s.class_name in o.words for o in self.scripts.values() if o is not s) or "res://" + n[len(project.prefix):] in paths}

    @staticmethod
    def section(text, name):
        match = re.search(rf"(?ms)^\[{re.escape(name)}\][^\n]*\n(.*?)(?=^\[|\Z)", text)
        return match.group(1) if match else ""

    @staticmethod
    def argument(tokens, i):
        """[tokens] of each argument of the call whose name stands at i."""
        parts, depth, k = [[]], 0, i + 1
        while k < len(tokens):
            word = tokens[k].text if tokens[k].kind == "op" else ""
            depth += (word in ("(", "[", "{")) - (word in (")", "]", "}"))
            if not depth:
                break
            if word == "," and depth == 1:
                parts.append([])
            elif k > i + 1:
                parts[-1].append(tokens[k])
            k += 1
        return parts

    @staticmethod
    def callee(tokens, i):
        """The name of the call around position i."""
        depth, k = 0, i - 1
        while k > 0:
            word = tokens[k].text if tokens[k].kind == "op" else ""
            depth += (word in (")", "]", "}")) - (word in ("(", "[", "{"))
            if depth < 0:
                return tokens[k - 1].text if word == "(" else ""
            k -= 1
        return ""

    # --- files -----------------------------------------------------------------------------------------------------------------

    def files_in_strings(self, project, script):
        """Paths that a script keeps as text: change_scene_to_file("res://..."), or a constant that is loaded later."""
        tokens, checked = script.tokens, EXISTS & script.words
        for i, token in enumerate(tokens):
            if token.kind != "string" or not FILE.match(path := token.text.strip("\"'")):
                continue
            callee = self.callee(tokens, i)
            if callee in ("preload", "load") or callee in EXISTS or tokens[i - 1].text in ("==", "!=", "in", "+") or i + 1 < len(tokens) and tokens[i + 1].text in ("+", "==", "!=", "%"):
                continue
            problem = self.path_problem(project, path)
            if not problem or callee not in SCENE_CALLS and (checked or script.words & {"FileAccess", "DirAccess", "ResourceSaver", "ConfigFile", "File"}):
                continue
            goes = callee in SCENE_CALLS
            self.add(problem[0] if goes or "spelled" in problem[1] else "MEDIUM", "path-missing", script, token.line, problem[1] + (" The scene does not change, and only the log says why." if goes else ""))

    def saves(self, script):
        """res:// is read-only in an exported game."""
        if script.name not in self.running or re.search(r"(?i)(^|/)(tools?|dev|editor|ci|build|scripts/dev)/", script.name) or "@tool" in script.lines[:5] or "tool" in script.lines[:3] or script.words & {"EditorPlugin", "EditorScript", "EditorInterface", "EditorImportPlugin", "SceneTree", "GutTest"}:
            return
        tokens = script.tokens
        fixed = {tokens[k].text for k in range(len(tokens) - 3) if tokens[k - 1].text in ("const", "var") for j in range(k + 1, min(k + 5, len(tokens))) if tokens[j].text in ("=", ":=") and tokens[j + 1:j + 2] and tokens[j + 1].text[1:7] == "res://"}

        def inside(part):
            first = [t for t in part if t.kind in ("name", "string")][:1]
            return bool(first) and (first[0].text[1:7] == "res://" or first[0].text in fixed)
        for i, token in enumerate(tokens):
            if token.kind != "name" or i + 1 >= len(tokens) or tokens[i + 1].text != "(":
                continue
            before = tokens[i - 2].text if i > 1 and tokens[i - 1].text == "." else ""
            parts = self.argument(tokens, i)
            if token.text in ("open", "open_encrypted_with_pass", "open_encrypted", "open_compressed") and len(parts) > 1 and any(t.text in ("WRITE", "READ_WRITE", "WRITE_READ") for t in parts[1]):
                wrong = inside(parts[0])
            elif token.text in WRITERS and before:
                wrong = inside(parts[1] if before == "ResourceSaver" and len(parts) > 1 and not (parts[0] and parts[0][0].kind == "string") else parts[0])
            else:
                continue
            if wrong and not re.search(r"has_feature|is_editor_hint|is_debug_build", "\n".join(script.lines[max(0, token.line - 12):token.line])):
                self.add("HIGH", "save-in-res", script, token.line, "This writes into `res://`. In the editor that works; in the exported game the folder is packed and read-only, so nothing is saved and players lose their progress. Write to `user://`.")
                return

    # --- names that live in the project settings -----------------------------------------------------------------------------------

    def input_actions(self, project):
        block = self.section(project.text, "input")
        names = set(re.findall(r"(?m)^\"?([^\"\n={}]+?)\"?=\{", block))
        return names or None

    def input_names(self, script):
        shown = set()
        for i, token in enumerate(script.tokens[:-2]):
            if token.text not in ACTIONS or script.tokens[i + 1].text != "(" or script.tokens[i - 1].text != ".":
                continue
            wanted = ACTIONS[token.text]
            parts = self.argument(script.tokens, i)
            for k in wanted if isinstance(wanted, tuple) else (wanted,):
                part = parts[k] if k < len(parts) else []
                if len(part) != 1 or part[0].kind != "string":
                    continue
                name = part[0].text.strip("\"'")
                if name and not name.startswith("ui_") and name not in self.actions and name not in shown:
                    shown.add(name)
                    self.add("HIGH", "input-action-missing", script, token.line, f"The project settings have no input action `{name}`" + near(name, self.actions) + ". The key does nothing, and the log fills with errors. Add it to the input map or correct the name.")

    def known_groups(self, project):
        names = set(re.findall(r"(?m)^\"?(\w+)\"?=", self.section(project.text, "global_group")))
        for name in self.files:
            if name.endswith(".tscn"):
                for match in re.finditer(r"groups=\[([^\]]*)\]", self.tree.text(name) or ""):
                    names |= set(re.findall(r'"([^"]+)"', match.group(1)))
        sure = not any(n.endswith((".cs", ".scn")) for n in self.files)
        for script in self.scripts.values():
            for i, token in enumerate(script.tokens[:-2]):
                if token.text == "add_to_group" and script.tokens[i + 1].text == "(":
                    value = script.tokens[i + 2]
                    if value.kind == "string":
                        names.add(value.text.strip("\"'"))
                    else:
                        sure = False
        return names, sure

    def group_names(self, script):
        for i, token in enumerate(script.tokens[:-2]):
            if token.text in ("get_nodes_in_group", "get_first_node_in_group", "call_group", "is_in_group") and script.tokens[i + 1].text == "(" and script.tokens[i + 2].kind == "string":
                name = script.tokens[i + 2].text.strip("\"'")
                if name not in self.groups:
                    self.add("MEDIUM", "group-missing", script, token.line, f"No scene and no script puts a node into the group `{name}`, so this finds nothing and gives no error. Correct the name, or add the node to the group.")

    # --- movement and signals ----------------------------------------------------------------------------------------------------------

    def outside_physics(self, project, script):
        base = self.base_of(script)
        if base not in ("CharacterBody2D", "CharacterBody3D", "KinematicBody2D", "KinematicBody"):
            return
        slides = script.words & {"move_and_slide", "move_and_collide", "move_and_slide_with_snap"}
        if "_process" in script.functions and "set_physics_process" not in script.words:
            for number in script.functions["_process"][1][1:]:
                if any(t.text in ("move_and_slide", "move_and_collide") for t in script.rows[number]):
                    self.add("MEDIUM", "physics-in-process", script, number, "This moves a physics body in `_process`. The step then depends on the frame rate: on a slow computer the body jumps far at once and gets through thin walls. Move it to `_physics_process`.")
                    break
        for name in ("_process", "_physics_process"):
            for number in script.functions.get(name, (0, []))[1][1:]:
                line = [t.text for t in script.rows[number]]
                if not slides and line[0] in ("position", "global_position") and "+=" in line[1:4] and self.moves(line) and script.extends == base and "set_collision_mask_value" not in script.words:
                    return self.add("MEDIUM", "moves-without-collision", script, number, f"A {base} that changes its `{line[0]}` directly goes through walls: nothing asks for collisions. Set `velocity` and call `move_and_slide()`.")
        return None

    def connections(self, script):
        """A connection that is made in every frame. One that is made once ends when the node is freed; Godot does that by itself."""
        rows = [n for name in ("_process", "_physics_process") for n in script.functions.get(name, (0, []))[1][1:]]
        for i, token in enumerate(script.tokens[:-3]):
            if token.text != "connect" or script.tokens[i + 1].text != "(" or script.tokens[i - 1].text != ".":
                continue
            if token.line in rows and not re.search(r"is_connected|ONE_SHOT|Input|^\s*if\b", "\n".join(script.lines[max(0, token.line - 4):token.line])) and re.match(r"(\t| {2,4})\S", script.lines[token.line - 1]):
                self.add("MEDIUM", "connect-per-frame", script, token.line, "The signal is connected again in every frame, which gives an error each time, or calls the function more and more often. Connect it once in `_ready`.")

    # --- nodes ------------------------------------------------------------------------------------------------------------------------------

    def node_paths(self, project, script, places):
        """`@onready var x = $A/B` in every scene that uses the script."""
        if not places or len(places) > 20 or script.words & {"add_child", "add_sibling", "set_name", "reparent", "move_child"}:
            return
        for i, token in enumerate(script.tokens[:-1]):
            number = token.line
            text = script.lines[number - 1] if number <= len(script.lines) else ""
            if token.text != "$" or not re.match(r"@?onready\b", text) or (path := re.search(r"\$(\"[^\"]+\"|[A-Za-z_][\w/]*)", text)) is None:
                continue
            wanted = path.group(1).strip('"')
            if ".." in wanted or wanted.startswith(("/", "%")) or "%" in wanted:
                continue
            if all(self.node_there(project, self.scenes[scene], (at + "/" if at != "." else "") + wanted) is False for scene, at in places):
                where = places[0][0][len(project.prefix):] + (f" and {len(places) - 1} more" if len(places) > 1 else "")
                self.add("HIGH", "node-missing", script, number, f"`${wanted}` does not exist in {where}, so the variable is null and the first use of it stops the script. Correct the path, or drag the node into the script again.")

    def node_there(self, project, nodes, path, depth=0):
        """True, False, or None when a part of the scene cannot be read."""
        if path in nodes:
            return True
        parts = path.split("/")
        for cut in range(len(parts) - 1, -1, -1):
            head = "/".join(parts[:cut]) or "."
            node = nodes.get(head)
            if node and node[1]:  # an instance: the rest of the path is inside
                scene = project.prefix + node[1][6:]
                if depth > 6 or scene not in self.scenes:
                    return None
                return self.node_there(project, self.scenes[scene], "/".join(parts[cut:]), depth + 1)
        return False
