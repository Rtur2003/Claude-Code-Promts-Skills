"""Rules for Unity: .meta files and GUIDs, script references in scenes and prefabs, editor code in builds, C# that runs every frame."""

import json
import re
from collections import defaultdict

import apei_code
import apei_report
import csharp_events
from unity_names import Settings, UnityNames, called_names

CHANGE_RULES = {"reference-to-deleted", "guid-changed"}
GUID = re.compile(r"(?m)^guid: ([0-9a-f]{32})\s*$")
REFERENCE = re.compile(r"guid: ([0-9a-f]{32})")
YAML_ASSETS = (".unity", ".prefab", ".asset", ".mat", ".controller", ".anim", ".overrideController", ".playable", ".spriteatlas", ".mask", ".physicMaterial", ".lighting", ".preset")
REFERENCED = (".cs", ".prefab", ".asset", ".mat", ".shader", ".shadergraph", ".unity", ".controller", ".anim", ".png", ".jpg", ".psd", ".tga", ".fbx", ".wav", ".ogg", ".mp3", ".ttf", ".otf", ".asmdef", ".dll", ".compute", ".inputactions", ".uxml", ".uss")
FRAME = {"Update", "LateUpdate", "FixedUpdate"}
FINDS = {"FindObjectOfType", "FindObjectsOfType", "FindFirstObjectByType", "FindAnyObjectByType", "FindObjectsByType", "FindGameObjectWithTag", "FindGameObjectsWithTag", "FindWithTag"}
COMPONENTS = {"GetComponentInChildren", "GetComponentsInChildren", "GetComponentInParent", "GetComponentsInParent", "GetComponents"}
LINQ = {"Where", "Select", "SelectMany", "ToList", "ToArray", "ToDictionary", "OrderBy", "OrderByDescending", "GroupBy", "FirstOrDefault", "Any", "All", "Distinct", "Sum", "Max", "Min", "Count", "First", "Last", "LastOrDefault"}
PRESSED = {"GetKeyDown", "GetKeyUp", "GetButtonDown", "GetButtonUp", "GetMouseButtonDown", "GetMouseButtonUp", "wasPressedThisFrame", "wasReleasedThisFrame", "WasPressedThisFrame", "WasReleasedThisFrame"}
ONCE = re.compile(r"(?i)down$|up$|pressed|released|triggered|^null$|timer|cooldown|elapsed|interval|initiali[sz]ed|dirty|changed|frameCount|^debug|ThisFrame|^is_?null|TryGet|nextTime|lastTime|^time$")


EDITOR_TYPES = {
    "EditorWindow", "AssetDatabase", "EditorUtility", "EditorApplication", "EditorGUILayout", "EditorGUI", "EditorGUIUtility", "Undo", "MenuItem", "CustomEditor", "CanEditMultipleObjects", "PrefabUtility", "SerializedObject",
    "SerializedProperty", "SceneView", "GenericMenu", "PropertyDrawer", "CustomPropertyDrawer", "BuildPipeline", "PlayerSettings", "AssetImporter", "ScriptableWizard", "EditorPrefs", "EditorSceneManager", "HandleUtility",
}


class Unity:
    def __init__(self, tree, report, base):
        self.tree, self.report, self.base, self.shown = tree, report, base, set()

    def run(self):
        names = self.tree.names
        versions = {n[:-len("ProjectSettings/ProjectVersion.txt")]: n for n in names if n.endswith("ProjectSettings/ProjectVersion.txt")}
        self.metas = {n for n in names if n.endswith(".meta")}
        if not versions and not self.metas:
            return
        self.version = (0, 0)
        for name in versions.values():
            if match := re.search(r"m_EditorVersion: (\d+)\.(\d+)", self.tree.text(name) or ""):
                self.version = max(self.version, (int(match.group(1)), int(match.group(2))))
        self.settings_at = {r: Settings(self.tree, r) for r in versions}
        roots = [r + "Assets/" for r in versions] or [""]
        self.assets = [n for n in names if any(n.startswith(r) for r in roots) or re.search(r"(^|(?<!ProjectSettings)/)Packages/[^/]+/", n)]
        if versions and self.metas:
            self.meta_files()
        elif versions and self.assets:
            self.report.add("HIGH", "meta-missing", next(iter(versions.values())), 0, "No .meta file is in the repository. They hold the GUIDs that scenes and prefabs point to, so another computer makes new ones and every reference breaks. "
                            "Commit them (Edit > Project Settings > Editor: visible meta files).")
        self.guids()
        self.settings(versions)
        self.code()

    # --- references --------------------------------------------------------------------------------------------------

    def hidden(self, name):
        return any(p.startswith(".") or p.endswith("~") or p.lower() == "cvs" for p in name.split("/")) or name.endswith(".tmp")

    def meta_files(self):
        folders, known, missing = set(), self.tree.known, defaultdict(list)
        for name in self.assets:
            if name.endswith(".meta") or self.hidden(name):
                continue
            inner = re.search(r"(?:^|/)(Assets|Packages/[^/]+)/", name)
            start = inner.end() if inner else 0
            for position in range(start, len(name)):
                if name[position] == "/":
                    folders.add(name[:position])
            if name + ".meta" not in known and "/" in name[start - 1 if start else 0:]:
                missing[name.rsplit("/", 1)[0]].append(name)
        for name in folders:
            if name + ".meta" not in known:
                missing[name.rsplit("/", 1)[0] if "/" in name else ""].append(name)
        for folder, files in sorted(missing.items()):
            if any(re.search(r"(^|/)(StreamingAssets|Plugins/[^/]+\.(bundle|framework|xcframework|androidlib))($|/)", f) for f in files):
                continue
            strong = any(f.lower().endswith(REFERENCED) for f in files)
            more = f" and {len(files) - 1} more in this folder" if len(files) > 1 else ""
            self.report.add("HIGH" if strong else "LOW", "meta-missing", files[0], 0, f"This asset{more} has no .meta file in the repository. Every computer then makes its own GUID, and what refers to it shows as missing. Commit the .meta that the editor made.")
        for name in sorted(self.metas):
            asset = name[:-5]
            if name in self.assets and asset not in known and asset not in folders and not self.hidden(asset) and not (self.tree.root / asset).exists():
                text = self.tree.text(name) or ""
                if "folderAsset: yes" not in text:
                    self.report.add("MEDIUM", "meta-orphan", name, 0, "The asset of this .meta file is not in the repository: it was deleted, renamed outside the editor, or never added. If it was renamed, rename the .meta too, or its references break.")

    def guids(self):
        self.guid_of, owners = {}, defaultdict(list)
        for name in self.metas:
            match = GUID.search(self.tree.text(name) or "")
            self.report.checked += 1
            if match:
                self.guid_of[name] = match.group(1)
                if not self.hidden(name):
                    owners[match.group(1)].append(name)
        for guid, names in sorted(owners.items()):
            if len(names) > 1:
                roots = {re.split(r"(?:^|/)Assets/|(?:^|/)Packages/|(?:^|/)Samples~/", n)[0] for n in names}
                if len(roots) < len(names):  # two projects in one repository may share a file
                    names = sorted(names)
                    self.report.add("HIGH", "guid-duplicate", names[1], 0, f"The GUID {guid} also belongs to {names[0]}, usually because the .meta was copied with the file. Unity gives one of them a new GUID on every computer, so references jump between the two. "
                                    "Delete the .meta of the copy and let the editor make a new one.")
        gone = self.deleted_guids()
        for name in self.assets:
            if not name.endswith((".unity", ".prefab", ".asset")) and not (gone and name.endswith(YAML_ASSETS)):
                continue
            text = self.tree.text(name)
            if not text or not text.startswith("%YAML"):
                continue
            self.report.checked += 1
            if name.endswith((".unity", ".prefab")):
                found = [m.start() for m in re.finditer(r"(?m)^  m_Script: \{fileID: 0\}", text)]
                if found:
                    self.report.add("HIGH", "script-missing", name, text.count("\n", 0, found[0]) + 1, f"{len(found)} component(s) in this file have lost their script (`m_Script: {{fileID: 0}}`). They do nothing, and their values are lost when someone saves. Assign the script again, or remove the component.")
            if gone:
                seen = set()
                for match in REFERENCE.finditer(text):
                    guid = match.group(1)
                    if guid in gone and guid not in seen:
                        seen.add(guid)
                        old, new = gone[guid]
                        rule, words = ("guid-changed", f"The GUID of {old} changed") if new else ("reference-to-deleted", f"{old} was deleted")
                        self.report.add("HIGH", rule, name, text.count("\n", 0, match.start()) + 1, f"{words}, but this file still points to it ({guid}). It shows as missing in the editor. "
                                        + ("Restore the old .meta file." if new else "Remove the reference, or bring the asset back with its .meta."))

    def deleted_guids(self):
        """{guid: (asset, still there)} of .meta files that were deleted or got another GUID since the base."""
        root = self.tree.root
        start = apei_report.merge_base(root, self.base) if self.base else "HEAD"
        changed = apei_report.git(root, "diff", "--name-only", "-z", "--no-renames", "--relative", "--diff-filter=DM", start, "--", "*.meta") if start else None
        result, current = {}, set(self.guid_of.values())
        for name in filter(None, (changed or "").split("\0")):
            match = GUID.search(apei_report.show(root, start, name) or "")
            if match and match.group(1) not in current:
                result[match.group(1)] = (name[:-5], name in self.metas)
        return result

    def settings(self, versions):
        for root in versions:
            name = root + "ProjectSettings/EditorSettings.asset"
            text = self.tree.text(name) if name in self.tree.known else None
            if text and (match := re.search(r"m_SerializationMode: ([01])\b", text)):
                self.report.add("MEDIUM", "binary-scenes", name, text.count("\n", 0, match.start()) + 1, "Scenes and prefabs may be saved as binary files, which git cannot merge and this check cannot read. Set asset serialization to Force Text.")
            tracked = [n for n in self.tree.names if n.startswith((root + "Library/", root + "Temp/", root + "obj/"))]
            if tracked:
                self.report.add("MEDIUM", "cache-in-git", tracked[0], 0, f"{len(tracked)} generated file(s) are not ignored. Unity makes Library, Temp, and obj again on every computer. Add them to .gitignore and run `git rm -r --cached`.")
            resources = [n for n in self.assets if "/Resources/" in n and not n.endswith((".meta", ".cs")) and "/Editor/" not in n and n.startswith(root)]
            if resources:
                size = sum((self.tree.root / n).stat().st_size for n in resources)
                if size > 50_000_000 or len(resources) > 300:
                    self.report.add("LOW", "resources-large", resources[0], 0, f"{len(resources)} files ({size // 1_000_000} MB) are in Resources folders. All of them go into every build, used or not, and slow down the start. Use references or Addressables.")

    # --- C# --------------------------------------------------------------------------------------------------------------

    def code(self):
        self.asmdefs = {}
        for name in self.tree.names:
            if name.endswith(".asmdef"):
                try:
                    data = json.loads(self.tree.text(name) or "")
                except (ValueError, RecursionError) as error:
                    self.report.skip(name, f"not readable JSON ({error})")
                    continue
                words = [*(data.get("includePlatforms") or []), *(data.get("defineConstraints") or []), *(data.get("optionalUnityReferences") or [])] if isinstance(data, dict) else []
                self.asmdefs[name.rsplit("/", 1)[0] if "/" in name else ""] = (data.get("includePlatforms") == ["Editor"] if isinstance(data, dict) else False) or bool({"UNITY_EDITOR", "UNITY_INCLUDE_TESTS", "TestAssemblies"} & set(words))
        scripts = [n for n in self.assets if n.endswith(".cs") and not self.hidden(n)]
        sources, self.behaviours = {}, {"MonoBehaviour"}
        for name in scripts:
            text = self.tree.text(name)
            if text is None:
                self.report.skip(name, "binary, too large, or unreadable")
                continue
            self.report.checked += 1
            sources[name] = text
        parents = defaultdict(set)
        for text in sources.values():
            for match in re.finditer(r"\bclass\s+(\w+)(?:<[^>{]*>)?\s*(?::\s*(?:[\w.]+\.)?(\w+))?", text):
                parents[match.group(1)].add(match.group(2) or "")
        for name in parents:
            chain, at = [], name  # a name that is declared twice with different bases stays out
            while at in parents and at not in chain and len(parents[at]) == 1:
                chain.append(at)
                at = next(iter(parents[at]))
            if at in ("MonoBehaviour", "NetworkBehaviour", "SerializedMonoBehaviour"):
                self.behaviours.update(chain)
        self.calls, self.parents = called_names(sources), parents
        static, _ = csharp_events.declared(sources)
        for name, text in sources.items():
            if apei_code.TEST_PATH.search(name) or apei_code.is_generated(name, text) or re.search(r"/(TextMesh ?Pro|Standard Assets|TutorialInfo)/", name):
                continue
            self.editor_code(name, text)
            if self.editor_only(name):
                continue
            CSharp(name, text, self).run()
            csharp_events.leaks(name, text, lambda i, tokens: self.in_behaviour_at(tokens, i), static, {}, self.report)

    def settings_of(self, name):
        """The settings of the project that a script belongs to. A package or a sample does not come with them."""
        found = [r for r in self.settings_at if name.startswith(r + "Assets/")]
        if not found or re.search(r"(?i)/(plugins?|third.?party|external|samples?|packages|standard assets|examples?|demos?)/", name):
            return None
        return self.settings_at[max(found, key=len)]

    def is_component(self, word):
        return bool(re.match(r"(?i)^(other|col|collision|collider|hit|gameObject|transform|target|\)|.*object|.*collider)$", word))

    def in_behaviour(self, source, i):
        return self.in_behaviour_at(source.tokens, i)

    def in_behaviour_at(self, tokens, i):
        """The class around a position is a component."""
        depth = 0
        for k in range(i, -1, -1):
            word = tokens[k].text if tokens[k].kind == "op" else ""
            depth += (word == "}") - (word == "{")
            if depth < 0:
                head = k - 1
                while head >= 0 and tokens[head].text not in (";", "{", "}"):
                    head -= 1
                words = [t.text for t in tokens[head + 1:k]]
                if "class" in words and words.index("class") + 1 < len(words):
                    return words[words.index("class") + 1] in self.behaviours
                depth = 0
        return False

    def editor_only(self, name):
        parts = name.split("/")
        if any(p in ("Editor", "Tests", "Editor Default Resources", "Gizmos") or p.endswith("~") for p in parts[:-1]):
            return True
        for depth in range(len(parts) - 1, -1, -1):
            if (folder := "/".join(parts[:depth])) in self.asmdefs:
                return self.asmdefs[folder]
        return False

    def editor_code(self, name, text):
        if "UnityEditor" not in text or self.editor_only(name):
            return
        depth, guarded = [], set()
        for number, line in enumerate(text.splitlines(), 1):
            if match := re.match(r"\s*#\s*(if|elif|else|endif)\b(.*)", line):
                word, rest = match.groups()
                inside = "UNITY_EDITOR" in rest and "!UNITY_EDITOR" not in rest.replace(" ", "")
                if word == "if":
                    depth.append(inside)
                elif depth and word == "endif":
                    depth.pop()
                elif depth:
                    depth[-1] = word == "elif" and inside
            elif any(depth):
                guarded.add(number)
        tokens = apei_code.tokenize(text, "csharp")
        for i, token in enumerate(tokens):
            before = tokens[i - 1].text if i else ""
            after = tokens[i + 1].text if i + 1 < len(tokens) else ""
            if token.kind != "name" or token.line in guarded:
                continue
            base = before == ":" and token.text in (*EDITOR_TYPES, "Editor") and after == "{"
            if base or token.text in EDITOR_TYPES and (before != "." or tokens[i - 2].text == "UnityEditor") and before not in ("class", "struct", "enum", "interface") and after in (".", "(", ")", "]", ">", ",", "{"):
                # A lone `using UnityEditor;` is no proof: well-known packages ship with it.
                return self.report.add("HIGH", "editor-code-in-build", name, token.line, f"`{token.text}` from UnityEditor does not exist in a player build, so the build fails although everything works in the editor. Move the file into an Editor folder, or put this code between `#if UNITY_EDITOR` and `#endif`.",
                                       allow_in=text.splitlines())
        return None


class CSharp(UnityNames):
    def __init__(self, name, text, unity):
        self.name, self.unity, self.report, self.lines = name, unity, unity.report, text.splitlines()
        self.tokens = apei_code.tokenize(text, "csharp")
        self.by_version, depth = set(), []  # lines inside an #if that asks for the Unity version
        for number, line in enumerate(self.lines, 1):
            if match := re.match(r"\s*#\s*(if|endif)\b(.*)", line):
                if match.group(1) == "if":
                    depth.append("UNITY_6" in match.group(2))
                elif depth:
                    depth.pop()
            elif any(depth):
                self.by_version.add(number)
        self.linq, self.done = "System.Linq" in text, set()
        self.close, stack = {}, []
        for i, t in enumerate(self.tokens):
            if t.kind == "op":
                if t.text in ("(", "{", "["):
                    stack.append(i)
                elif t.text in (")", "}", "]") and stack:
                    self.close[stack.pop()] = i
        for i in stack:
            self.close[i] = len(self.tokens) - 1
        self.open = {v: k for k, v in self.close.items()}

    def text(self, i):
        return self.tokens[i].text if 0 <= i < len(self.tokens) else ""

    def add(self, severity, rule, i, message):
        self.report.add(severity, rule, self.name, self.tokens[i].line, message, allow_in=self.lines)

    def run(self):
        methods = {}
        for i, token in enumerate(self.tokens):
            if token.kind != "name":
                continue
            if self.text(i + 1) == "(" and self.text(self.close.get(i + 1, i) + 1) in ("{", "=>") and self.tokens[i - 1].kind == "name" and self.text(i - 1) not in ("new", "return", "else", "await", "yield"):
                body = self.close[i + 1] + 1
                methods.setdefault(token.text, (i, body, self.close.get(body, body) if self.text(body) == "{" else self.statement_end(body)))
            elif token.text == "new" and self.text(i + 1) in self.unity.behaviours and self.text(i + 2) == "(":
                self.add("HIGH", "behaviour-with-new", i, f"`new {self.text(i + 1)}()` makes a component without a game object: no Update, no transform, and it compares equal to null. Use `gameObject.AddComponent<{self.text(i + 1)}>()`.")
            elif token.text == "GetInstanceID" and self.text(i + 1) == "(" and self.unity.version >= (6000, 5) and token.line not in self.by_version and self.text(i - 1) in (".", "=", "(", "return", ","):
                self.add("HIGH", "removed-api", i, "`GetInstanceID` is a compile error since Unity 6.5. Use `GetEntityId()`; its type `EntityId` has 8 bytes and does not fit into an int.")
        self.settings_names(methods)
        self.messages(methods, self.unity.calls)
        for method in FRAME:
            if method in methods and self.text(methods[method][0] - 1) == "void" and self.close.get(methods[method][0] + 1) == methods[method][0] + 2:
                self.frame(method, *methods[method][1:])
                self.garbage(method, *methods[method][1:])
                self.helpers(method, methods)

    def helpers(self, method, methods):
        """Methods of the same class that a frame method calls each time."""
        _, start, end = methods[method]
        for i in range(start, end):
            name = self.text(i)
            if self.tokens[i].kind == "name" and self.text(i + 1) == "(" and self.text(i - 1) in (";", "{", "}") and name in methods and name not in FRAME and not self.conditional(i, start) and (name, "seen") not in self.done:
                self.done.add((name, "seen"))
                body = methods[name]
                self.frame(method, *body[1:], via=name)
                self.garbage(method, *body[1:], via=name)

    def statement_end(self, i):
        while i < len(self.tokens) and self.text(i) != ";":
            i = self.close.get(i, i) + 1
        return i

    def statement(self, i, start):
        """(first, last) token of the statement around a position."""
        first = i
        while first > start and self.text(first - 1) not in (";", "{", "}"):
            first = self.open.get(first - 1, first - 1)
        return first, self.statement_end(i)

    def rare(self, i, start):
        """The code runs only once in a while: under `if (x == null)`, `if (GetKeyDown(...))`, or a timer."""
        at = i - 1
        while at > start:
            if at in self.open:
                at = self.open[at]
                if self.text(at) == "(" and self.text(at - 1) == "if":
                    end = self.close[at]
                    inside = self.text(end + 1) == "{" and end < i < self.close.get(end + 1, 0) or self.text(end + 1) != "{" and i <= self.statement_end(end + 1)
                    words = [t.text for t in self.tokens[at:end] if t.kind == "name"]
                    if inside and any(ONCE.search(w) for w in words):
                        return True
                    after = self.text(end + 1) == "return" or self.text(end + 1) == "{" and self.text(self.close.get(end + 1, 0) - 2) == "return"
                    if after and any(ONCE.search(w) for w in words):
                        return True
            elif self.text(at) == "{":
                before = at - 1
                if self.text(before) == ")" and self.text(self.open.get(before, 0) - 1) in ("if", "while"):
                    if any(ONCE.search(t.text) for t in self.tokens[self.open[before]:before] if t.kind == "name"):
                        return True
                elif self.text(before) == "=>":
                    return True
            elif self.text(at) == "=>" and self.text(at + 1) != "{":
                return True
            at -= 1
        return False

    def frame(self, method, start, end, via=""):
        body = self.tokens[start:end]
        words = {t.text for t in body if t.kind == "name"}
        seen = set()

        def once(severity, rule, i, message):
            if via:
                if rule not in ("search-per-frame", "allocation-per-frame"):
                    return
                message = message.replace(f"every {method}", f"every {method} (through `{via}`)")
            if (rule, self.tokens[i].line) not in seen:
                seen.add((rule, self.tokens[i].line))
                self.add(severity, rule, i, message)
        for i in range(start, end):
            token = self.tokens[i]
            if token.kind == "string":
                continue
            word, after = token.text, self.text(i + 1)
            if token.kind != "name":
                continue
            call = after == "(" or after == "<" and self.generic_call(i + 1)
            if (word in FINDS or word == "Find" and self.text(i - 2) == "GameObject") and call and not self.rare(i, start):
                once("MEDIUM", "search-per-frame", i, f"`{word}` walks through the scene in every {method}. Look it up once in Awake or Start and keep it in a field.")
            elif word in COMPONENTS and call and not self.rare(i, start):
                once("MEDIUM", "search-per-frame", i, f"`{word}` walks through a hierarchy in every {method}" + (" and makes a new array" if "Components" in word else "") + ". Look it up once and keep it in a field.")
            elif word == "GetComponent" and call and not self.rare(i, start) and self.text(i - 1) != "." or word == "GetComponent" and call and self.text(i - 2) in ("gameObject", "transform", "this") and not self.rare(i, start):
                once("LOW", "search-per-frame", i, f"`GetComponent` on the same object in every {method}. Keep the component in a field.")
            elif word == "Load" and self.text(i - 2) == "Resources" and call and not self.rare(i, start):
                once("MEDIUM", "search-per-frame", i, f"`Resources.Load` in every {method}. Load it once.")
            elif word == "new" and re.match(r"^(List|Dictionary|HashSet|Queue|Stack|StringBuilder)$", after) and not self.rare(i, start):
                once("MEDIUM", "allocation-per-frame", i, f"A new {after} in every {method} fills the heap, and the garbage collector stops the game for a moment. Keep one in a field and call Clear.")
            elif word == "new" and self.text(i + 2) == "[" and not self.rare(i, start):
                once("MEDIUM", "allocation-per-frame", i, f"A new array in every {method} fills the heap, and the garbage collector stops the game for a moment. Keep one in a field.")
            elif self.linq and word in LINQ and self.text(i - 1) == "." and call and self.text(i - 2) not in ("Mathf", "Math", "Enumerable") and not (word in ("Count", "Any", "Max", "Min") and self.close.get(i + 1) == i + 2 and word == "Count") and not self.rare(i, start):
                if word in ("Select", "All", "Any", "Sum", "Where", "First", "FirstOrDefault", "ToList", "ToArray", "OrderBy", "OrderByDescending", "GroupBy", "Distinct", "SelectMany", "ToDictionary"):
                    once("MEDIUM", "allocation-per-frame", i, f"LINQ (`{word}`) allocates in every {method}. Use a loop over a list you keep.")
            elif word in PRESSED and method == "FixedUpdate":
                once("MEDIUM", "input-in-fixed-update", i, f"`{word}` is true for one rendered frame, and FixedUpdate does not run in every frame, so presses get lost. Read it in Update and keep it in a field.")
            elif word == "fixedDeltaTime" and method != "FixedUpdate" and self.text(i - 2) == "Time" and not {"timeScale"} & {t.text for t in self.tokens[slice(*self.statement(i, start))]} and self.text(i + 1) != "=":
                once("MEDIUM", "wrong-delta-time", i, f"`Time.fixedDeltaTime` in {method} is a constant, while the frames are not, so the speed depends on the frame rate. Use `Time.deltaTime`.")
            elif word == "AddForce" and after == "(" and method != "FixedUpdate" and not self.rare(i, start):
                inside = {t.text for t in self.tokens[i + 1:self.close[i + 1]]}
                if not inside & {"Impulse", "VelocityChange"}:
                    once("MEDIUM", "physics-in-update", i, f"A continuous force in {method} is applied once per rendered frame, so a fast computer pushes harder. Move it to FixedUpdate.")
            elif word in ("velocity", "linearVelocity") and self.text(i - 1) == "." and after == "=" and self.text(i + 2) != "=":
                last = self.statement_end(i)
                here = [t.text for t in self.tokens[i + 2:last]]
                if any(w in ("deltaTime", "fixedDeltaTime") for w in here) and "velocity" not in here and "linearVelocity" not in here and "/" not in here and "(" not in here[:max((k for k, w in enumerate(here) if "eltaTime" in w), default=0)]:
                    once("MEDIUM", "velocity-times-delta", i, "A velocity is already per second. Multiplied with the delta time it gets very small and depends on the frame rate. Remove the delta time.")
            elif word == "Translate" and after == "(" and self.text(i - 2) == "transform" or word in ("position", "localPosition") and self.text(i - 2) == "transform" and after in ("+=", "-="):
                here = [t.text for t in self.tokens[i:self.statement_end(i)]]
                if not {"deltaTime", "fixedDeltaTime", "unscaledDeltaTime", "smoothDeltaTime"} & words and method != "FixedUpdate" and not self.rare(i, start) and not {"touch", "mousePosition", "delta", "Lerp", "SmoothDamp"} & set(here) and self.moves(here):
                    once("MEDIUM", "frame-rate-movement", i, f"This moves by a fixed step per frame, so the game runs faster on a faster computer. Multiply with `Time.deltaTime`.")
            elif word == "GetAxis" and i + 2 < end and self.text(i + 2) in ('"Mouse X"', '"Mouse Y"'):
                first, last = self.statement(i, start)
                if "deltaTime" in {t.text for t in self.tokens[first:last]}:
                    once("MEDIUM", "wrong-delta-time", i, "The mouse axis is already the movement since the last frame. Multiplied with the delta time, the camera turns slower at a high frame rate. Remove the delta time.")

    @staticmethod
    def moves(words):
        """A speed is in the statement: `transform.forward * speed`, `new Vector3(0, 1, 0)`; not the difference of two positions."""
        return any(re.search(r"(?i)speed|forward|right|up$|direction|Vector[23]$|^move", w) for w in words) and "-" not in words

    def generic_call(self, i):
        """`<T>(`: a generic call and no comparison."""
        depth = 0
        for k in range(i, min(i + 20, len(self.tokens))):
            depth += (self.text(k) == "<") - (self.text(k) == ">") - 2 * (self.text(k) == ">>")
            if depth <= 0:
                return self.text(k + 1) == "("
        return False
