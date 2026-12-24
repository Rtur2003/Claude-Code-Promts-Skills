"""More Unity rules: names that have to exist in the project settings, messages that Unity never calls, and memory made in every frame."""

import re

BUILT_IN_TAGS = {"Untagged", "Respawn", "Finish", "EditorOnly", "MainCamera", "Player", "GameController"}
MESSAGES = {
    "Awake", "Start", "Update", "LateUpdate", "FixedUpdate", "OnEnable", "OnDisable", "OnDestroy", "OnTriggerEnter", "OnTriggerExit", "OnTriggerStay", "OnCollisionEnter", "OnCollisionExit", "OnCollisionStay",
    "OnTriggerEnter2D", "OnTriggerExit2D", "OnTriggerStay2D", "OnCollisionEnter2D", "OnCollisionExit2D", "OnCollisionStay2D", "OnMouseDown", "OnMouseUp", "OnMouseEnter", "OnMouseExit", "OnBecameVisible", "OnBecameInvisible",
    "OnApplicationPause", "OnApplicationFocus", "OnApplicationQuit", "OnValidate",
}
LOWER = {m.lower(): m for m in MESSAGES}
WANTS = {"OnTriggerEnter": "Collider", "OnTriggerExit": "Collider", "OnTriggerStay": "Collider", "OnTriggerEnter2D": "Collider2D", "OnTriggerExit2D": "Collider2D", "OnTriggerStay2D": "Collider2D",
         "OnCollisionEnter": "Collision", "OnCollisionExit": "Collision", "OnCollisionStay": "Collision", "OnCollisionEnter2D": "Collision2D", "OnCollisionExit2D": "Collision2D", "OnCollisionStay2D": "Collision2D"}
PHYSICS = {"Collider", "Collider2D", "Collision", "Collision2D", "GameObject", "Rigidbody", "Rigidbody2D"}
AXES = {"GetAxis", "GetAxisRaw", "GetButton", "GetButtonDown", "GetButtonUp"}
# Calls that give a new array or string each time, with what to use instead
COPIES = {"RaycastAll": "RaycastNonAlloc", "SphereCastAll": "SphereCastNonAlloc", "BoxCastAll": "BoxCastNonAlloc", "OverlapSphere": "OverlapSphereNonAlloc", "OverlapBox": "OverlapBoxNonAlloc", "OverlapCapsule": "OverlapCapsuleNonAlloc", "OverlapCircleAll": "OverlapCircle with a list",
          "OverlapBoxAll": "OverlapBox with a list"}


class Settings:
    """Tags, layers, input axes, and scenes of one project. None = not known."""

    def __init__(self, tree, root):
        def text(name):
            path = root + "ProjectSettings/" + name
            found = tree.text(path) if path in tree.known else None
            return found if found and found.startswith("%YAML") else None
        self.tags = self.layers = self.axes = self.scenes = None
        if tags := text("TagManager.asset"):
            block = re.search(r"(?ms)^  tags:(.*?)^  layers:(.*?)^  m_\w+:", tags + "\n  m_End:\n")
            if block:
                self.tags = BUILT_IN_TAGS | {clean(v) for v in re.findall(r"(?m)^  - (.+)$", block.group(1))}
                self.layers = {"Default", "TransparentFX", "Ignore Raycast", "Water", "UI"} | {clean(v) for v in re.findall(r"(?m)^  - (.+)$", block.group(2))}
        if axes := text("InputManager.asset"):
            self.axes = {clean(v) for v in re.findall(r"(?m)^    m_Name: (.+)$", axes)}
        if scenes := text("EditorBuildSettings.asset"):
            self.scenes = {path.strip().rsplit("/", 1)[-1][:-6] for on, path in re.findall(r"(?m)^  - enabled: (\d)\n    path: (.+)$", scenes) if on == "1"} or None


def clean(value):
    return value.strip().strip("'\"")


class UnityNames:
    """Mixed into CSharp, which gives `text`, `tokens`, `close`, `add`, `rare`, and `unity`."""

    def settings_names(self, methods):
        settings = self.unity.settings_of(self.name)
        if not settings:
            return
        for i, token in enumerate(self.tokens[:-3]):
            word = token.text
            if token.kind != "name" or self.text(i + 1) != "(" or self.tokens[i + 2].kind != "string" or not re.fullmatch(r'"[^"\\{}]+"', self.text(i + 2)):
                if token.kind == "name" and word == "tag" and self.text(i + 1) == "==" and self.tokens[i + 2].kind == "string" and settings.tags and self.text(i - 1) == "." and clean(self.text(i + 2)) not in settings.tags and self.unity.is_component(self.text(i - 2)):
                    self.missing_tag(i, clean(self.text(i + 2)), settings, "is never true")
                continue
            value, alone = clean(self.text(i + 2)), self.text(i + 3) in (")", ",")
            if not alone or self.text(self.close.get(i + 1, i) - 1) == "+":
                continue
            if word in AXES and self.text(i - 2) == "Input" and settings.axes and value not in settings.axes:
                self.add("HIGH", "input-axis-missing", i, f"The Input Manager has no axis or button `{value}`, so this line throws an ArgumentException each time it runs{near(value, settings.axes)}.")
            elif word in ("CompareTag", "FindWithTag", "FindGameObjectWithTag", "FindGameObjectsWithTag") and settings.tags and value not in settings.tags:
                self.missing_tag(i, value, settings, "throws an exception")
            elif word == "NameToLayer" and settings.layers and value not in settings.layers:
                self.add("HIGH", "layer-missing", i, f"The project has no layer `{value}`, so this gives -1, and the object or the ray gets a wrong layer without an error{near(value, settings.layers)}.")
            elif word in ("LoadScene", "LoadSceneAsync") and self.text(i - 2) == "SceneManager" and settings.scenes and "Addressables" not in {t.text for t in self.tokens}:
                short = value.rsplit("/", 1)[-1].removesuffix(".unity")
                if short.lower() not in {s.lower() for s in settings.scenes}:  # Unity ignores the case here
                    self.add("HIGH", "scene-not-in-build", i, f"The scene `{value}` is not in the build settings or is switched off there, so it does not load in the built game{near(short, settings.scenes)}. Add it under Build Profiles.")

    def missing_tag(self, i, value, settings, effect):
        if ("tag", value) in self.unity.shown:  # once per project
            return
        self.unity.shown.add(("tag", value))
        self.add("HIGH", "tag-missing", i, f"The project has no tag `{value}`, so this {effect}{near(value, settings.tags)}.")

    def messages(self, methods, all_calls):
        """A method that looks like a Unity message but is never called."""
        for name, (i, _, _) in methods.items():
            end = self.close.get(i + 1, i + 1)
            if self.text(i - 1) not in ("void", "IEnumerator") or not self.unity.in_behaviour(self, i):
                continue
            right = LOWER.get(name.lower())
            if right and right != name and end == i + 2 and name not in all_calls and self.text(i - 2) not in ("override", "abstract"):
                self.add("HIGH", "message-never-called", i, f"Unity calls `{right}`, not `{name}`: upper and lower case count. This code never runs. Rename it.")
            elif name in WANTS and end > i + 2 and self.text(i + 2) in PHYSICS and self.text(i + 2) != WANTS[name] and self.text(i + 4) == ")":
                self.add("HIGH", "message-never-called", i, f"`{name}` gets a {WANTS[name]}, not a {self.text(i + 2)}, so Unity reports an error and never calls it. Change the parameter" + (", or use the 2D or 3D version that fits." if "2D" in name + self.text(i + 2) else "."))

    def garbage(self, method, start, end, via=""):
        """Memory that is made anew in every frame; the collector then stops the game for a moment."""
        where = f"every {method}" + (f" (through `{via}`)" if via else "")
        for i in range(start, end):
            token = self.tokens[i]
            word = token.text
            if token.kind == "name" and word in COPIES and self.text(i - 2) in ("Physics", "Physics2D") and self.text(i + 1) == "(" and not self.rare(i, start):
                self.add("MEDIUM", "allocation-per-frame", i, f"`{word}` makes a new array in {where}. Use `{COPIES[word]}` with an array that you keep.")
            elif token.kind == "name" and word == "touches" and self.text(i - 2) == "Input" and not self.rare(i, start):
                self.add("MEDIUM", "allocation-per-frame", i, f"`Input.touches` makes a new array in {where}. Use `Input.touchCount` and `Input.GetTouch(i)`.")
            elif token.kind == "name" and word == "text" and self.text(i - 1) == "." and self.text(i + 1) == "=" and not self.rare(i, start):
                last = self.statement_end(i)
                value = self.tokens[i + 2:last]
                made = any(t.kind == "string" and t.text.startswith("$") for t in value) or any(t.kind == "string" for t in value) and any(t.text == "+" for t in value) or any(t.text in ("ToString", "Format") for t in value)
                if made:
                    self.add("MEDIUM", "allocation-per-frame", i, f"A new string in {where}, and the text is laid out again each time, also when nothing changed. Set it only when the value changes" + (", or use `SetText` with a format." if "TMP" in "".join(self.lines[:400]) or "TextMeshPro" in "".join(self.lines[:400]) else "."))
            elif token.kind == "name" and word in ("Log", "LogFormat", "print") and (self.text(i - 2) == "Debug" or word == "print" and self.text(i - 1) in (";", "{", "}")) and self.text(i + 1) == "(" and not self.conditional(i, start):
                self.add("MEDIUM", "log-per-frame", i, f"A log line in {where}: each one builds a string and a stack trace, also in the built game. Remove it, or put it under `[Conditional(\"UNITY_EDITOR\")]`.")

    def conditional(self, i, start):
        """Inside any if, loop, or other block of its own."""
        at = i - 1
        while at > start:
            if at in self.open:
                at = self.open[at]
            elif self.text(at) in ("{", "=>"):
                return True
            elif self.text(at) in ("if", "else"):
                return True
            elif self.text(at) in (";", "}"):
                return any(self.text(k) in ("return", "break") for k in range(start, at)) or self.inside_block(i, start)
            at -= 1
        return False

    def inside_block(self, i, start):
        return any(self.text(a) == "{" and a > start and a < i < b for a, b in self.close.items())


def near(value, known):
    """A name that differs by one or two letters."""
    for other in sorted(known):
        if other.lower() == value.lower() or abs(len(other) - len(value)) < 2 and len(value) > 2 and close(value, other):
            return f". There is `{other}`"
    return ""


def close(a, b):
    """One letter changed, missing, or too many, or two swapped."""
    if len(a) == len(b):
        wrong = [k for k in range(len(a)) if a[k] != b[k]]
        return len(wrong) < 2 or len(wrong) == 2 and a[wrong[0]] == b[wrong[1]] and a[wrong[1]] == b[wrong[0]]
    short, long = sorted((a, b), key=len)
    return any(long[:k] + long[k + 1:] == short for k in range(len(long)))


def called_names(sources):
    """Every name that stands before a bracket or in quotes somewhere: a method that somebody calls is no lost message."""
    found = set()
    for text in sources.values():
        found |= set(re.findall(r"(?<!void )\b(\w+)\s*\(", re.sub(r"\bvoid\s+\w+\s*\(", "", text))) | set(re.findall(r'"(\w+)"', text)) | set(re.findall(r"[=(,]\s*(\w+)\s*[;),]", text))
    return found
