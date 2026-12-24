"""Events that outlive the object that listens: `X.Changed += OnChanged` without `-=`, in Unity and in Godot with C#."""

import re

import apei_code

ENGINE = {"SceneManager": {"sceneLoaded", "sceneUnloaded", "activeSceneChanged"}, "Application": {"logMessageReceived", "logMessageReceivedThreaded", "lowMemory", "focusChanged", "quitting", "deepLinkActivated"},
          "Camera": {"onPreRender", "onPostRender", "onPreCull"}, "InputSystem": {"onDeviceChange", "onEvent", "onActionChange"}, "RenderPipelineManager": {"beginCameraRendering", "endCameraRendering"}}
ONCE = {"RuntimeInitializeOnLoadMethod", "InitializeOnLoad", "InitializeOnLoadMethod"}


def declared(sources):
    """{class: names of its static events} and {class: names of its Godot signals}."""
    static, signals = {}, {}
    for text in sources.values():
        if " event " not in text and " Action" not in text and "[Signal]" not in text and "UnityEvent" not in text:
            continue
        spans = [(m.start(), m.group(1)) for m in re.finditer(r"\b(?:class|struct|record)\s+(\w+)", text)]

        def owner(at):
            return next((name for start, name in reversed(spans) if start < at), "")
        for match in re.finditer(r"\bstatic\s+(?:readonly\s+)?(?:event\s+)?(?:[\w.]+(?:<[^;{}=]*>)?)\s+(\w+)\s*(?:;|=|\{)", text):
            if re.search(r"\b(event|Action|UnityAction|EventHandler|UnityEvent)\b", match.group()):
                static.setdefault(owner(match.start()), set()).add(match.group(1))
        for match in re.finditer(r"\[Signal\]\s*(?:public\s+)?delegate\s+void\s+(\w+)EventHandler", text):
            signals.setdefault(owner(match.start()), set()).add(match.group(1))
    return static, signals


def leaks(name, text, listener, static, lasting, report):
    """`listener` tells whether the class at a position can be destroyed. `lasting` = {class: events} of objects that live as long as the game."""
    if "+=" not in text:
        return
    tokens = apei_code.tokenize(text, "csharp")
    words = [t.text for t in tokens]
    removed = {words[i - 1] for i, w in enumerate(words) if w == "-=" and i}
    lines, shown = text.splitlines(), set()
    if ONCE & set(words) or "DontDestroyOnLoad" in words:
        return
    for i, word in enumerate(words):
        if word != "+=" or i < 3 or words[i - 2] != ".":
            continue
        event, path = words[i - 1], []
        at = i - 3
        while at >= 0 and (tokens[at].kind == "name" or words[at] == "."):
            path.append(words[at])
            at -= 1
        owner = path[-1] if path else ""
        first_is_type = owner in static or owner in ENGINE or owner in lasting
        known = event in static.get(owner, ()) or event in ENGINE.get(owner, ()) or event in lasting.get(owner, ()) and "Instance" in "".join(path)
        if not first_is_type or not known or event in removed or event in shown or not listener(i, tokens):
            continue
        if words[i + 1:i + 2] == ["static"] or i + 2 < len(words) and re.search(rf"\bstatic\s+(async\s+)?[\w<>]+\s+{re.escape(words[i + 1])}\s*\(", text):
            continue  # a static method holds no object
        shown.add(event)
        report.add("MEDIUM", "event-not-removed", name, tokens[i].line, f"`{owner}.{event}` lives as long as the game, and nothing here takes the handler off again. After the object is destroyed the event still calls it: errors about a destroyed object, double calls after the scene is loaded again, and memory that is never freed. "
                   f"Add `-=` in OnDisable or OnDestroy (Godot: `_ExitTree`), with a named method, because a lambda cannot be removed.", allow_in=lines)
