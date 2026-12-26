"""Rules for the JavaScript and TypeScript files of an Electron app. Works on tokens, so comments and strings do not count."""

import re

import apei_code

PREFERENCES = {
    ("nodeIntegration", "true"): ("HIGH", "node-integration", "The page gets `require`: one injected script can run programs and read files as the user. Remove it and offer single functions through a preload script with `contextBridge`."),
    ("contextIsolation", "false"): ("HIGH", "context-isolation-off", "The page and the preload script share one JavaScript world, so the page can change built-in functions and reach what the preload script can do. Remove the line and use `contextBridge`."),
    ("webSecurity", "false"): ("HIGH", "web-security-off", "The same-origin policy is off: any page in this window can read every other site and local files. Remove it; load local files through `protocol.handle` instead."),
    ("allowRunningInsecureContent", "true"): ("MEDIUM", "insecure-content", "An https page may load scripts over plain HTTP, where the network can change them."),
    ("sandbox", "false"): ("MEDIUM", "sandbox-off", "The renderer runs without the operating system sandbox, which is on by default since Electron 20. Usually the preload script needs a Node.js module; move that work into the main process behind IPC."),
    ("nodeIntegrationInSubFrames", "true"): ("MEDIUM", "node-integration", "Frames inside the page get the preload script too, also frames with foreign content."),
    ("nodeIntegrationInWorker", "true"): ("LOW", "node-integration", "Web workers get Node.js. An injected script can start a worker."),
    ("experimentalFeatures", "true"): ("LOW", "experimental-features", "Chromium features that are not finished are on for this window."),
}
SWITCHES = {
    "disable-web-security": ("HIGH", "web-security-off", "turns the same-origin policy off for the whole app"),
    "ignore-certificate-errors": ("HIGH", "certificate-check-off", "accepts any TLS certificate, so the network can read and change all traffic"),
    "no-sandbox": ("MEDIUM", "sandbox-off", "runs every renderer without the operating system sandbox"),
    "remote-debugging-port": ("MEDIUM", "debug-port", "lets every program on this computer control the app"),
}
DEVELOPMENT = re.compile(r"(?i)^(is_?dev\w*|dev|development|debug|is_?debug\w*|isPackaged|is_?test\w*|__DEV__|NODE_ENV|DEBUG\w*|\w*_DEV|e2e|is_?e2e\w*|playwright|headless|is_?ci)$|devserver")
CHECKED = re.compile(r"(?i)protocol|startsWith|^test$|^match$|\w*(valid|safe|allow|sanit|trusted|whitelist|permitted|verify|canOpen|isUrl|isHttp|isExternal|supported)\w*|(?-i:^URL$)|scheme|^includes$|^has$")
LINK_EVENTS = {"new-window", "will-navigate", "will-redirect", "will-frame-navigate"}


def find_line(text, needle):
    at = text.find(needle)
    return text.count("\n", 0, at) + 1 if at >= 0 else 0


def unquote(text):
    return text[1:-1] if len(text) > 1 and text[0] in "\"'`" else text


class ElectronFile:
    def __init__(self, name, text, report, major):
        if name.endswith((".vue", ".svelte")):  # keep only the script blocks, on their own lines
            kept, at = [], 0
            for match in re.finditer(r"<script\b[^>]*>(.*?)</script>", text, re.S | re.I):
                kept += ["\n" * text.count("\n", at, match.start(1)), match.group(1)]
                at = match.end(1)
            text = "".join(kept)
        self.name, self.report, self.major, self.lines = name, report, major, text.splitlines()
        self.tokens = apei_code.tokenize(text, "ts")
        self.close = self.brackets()
        self.guards_navigation = self.loads_remote = False
        self.handlers = self.unchecked = self.windows = self.first_unchecked = self.first_window = 0

    def brackets(self):
        """{index of an opening bracket: index of its closing one}, and the reverse in self.open."""
        stack, result, self.open = [], {}, {}
        for index, token in enumerate(self.tokens):
            if token.kind == "op":
                if token.text in ("(", "[", "{"):
                    stack.append(index)
                elif token.text in (")", "]", "}") and stack:
                    result[stack[-1]] = index
                    self.open[index] = stack.pop()
        for index in stack:
            result[index] = len(self.tokens) - 1
        return result

    def text(self, index):
        return self.tokens[index].text if 0 <= index < len(self.tokens) else ""

    def add(self, severity, rule, index, message):
        self.report.add(severity, rule, self.name, self.tokens[index].line, message, allow_in=self.lines)

    def arguments(self, index):
        """[(start, stop)] of the arguments of the call whose `(` is at index."""
        end, parts, start, at = self.close.get(index, index), [], index + 1, index + 1
        while at < end:
            if at in self.close:
                at = self.close[at]
            elif self.text(at) == ",":
                parts.append((start, at))
                start = at + 1
            at += 1
        return parts + [(start, end)] if end > start else parts

    def enclosing(self, index):
        """The opening curly brackets around a token, from the inside out."""
        at, result = index - 1, []
        while at >= 0:
            if at in self.open:
                at = self.open[at]
            elif self.text(at) == "{":
                result.append(at)
            at -= 1
        return result

    def development_only(self, index):
        """True inside `if (isDev) { ... }`, or after `isDev && ...` or `isDev ? ...` on the same statement."""
        for opening in self.enclosing(index):
            if self.text(opening - 1) == ")":
                start = self.open.get(opening - 1, 0)
                if self.text(start - 1) == "if" and any(DEVELOPMENT.search(unquote(t.text)) for t in self.tokens[start:opening]):
                    return True
            if self.text(opening - 1) == "else" and self.text(opening - 2) == "}":
                before = self.open.get(opening - 2, 0)
                start = self.open.get(before - 1, 0)
                if self.text(start - 1) == "if" and any(t.text == "isPackaged" for t in self.tokens[start:before]):
                    return True
        line = self.tokens[index].line
        at = index - 1
        while at >= 0 and self.tokens[at].line >= line - 1 and self.text(at) not in (";", "{", "}"):
            if DEVELOPMENT.search(self.text(at)):
                return True
            at -= 1
        return False

    def run(self):
        tokens = self.tokens
        for i, token in enumerate(tokens):
            if token.kind != "name":
                if token.kind == "string" and unquote(token.text) in LINK_EVENTS and self.text(i - 1) == "(":
                    self.guards_navigation = True
                continue
            word, after = token.text, self.text(i + 1)
            if after == ":" and (word, self.text(i + 2)) in PREFERENCES and self.text(i + 3) in (",", "}", ""):
                severity, rule, message = PREFERENCES[word, self.text(i + 2)]
                if not self.development_only(i) and self.in_preferences(i):
                    self.add(severity, rule, i, f"`{word}: {self.text(i + 2)}`. {message}")
            elif word == "BrowserWindow" and self.text(i - 1) == "new":
                self.windows += 1
                self.first_window = self.first_window or token.line
            elif word == "setWindowOpenHandler":
                self.guards_navigation = True
            elif word == "loadURL" and after == "(":
                self.load_url(i)
            elif word == "appendSwitch" and after == "(" and unquote(self.text(i + 2)) in SWITCHES and not self.development_only(i):
                severity, rule, effect = SWITCHES[unquote(self.text(i + 2))]
                self.add(severity, rule, i, f"`{unquote(self.text(i + 2))}` {effect}. Remove it from the release build.")
            elif word == "openExternal" and after == "(" and self.text(i - 2) == "shell":  # another object is a wrapper that may check
                self.open_external(i)
            elif word == "ipcMain" and after == "." and self.text(i + 2) in ("on", "handle", "once", "handleOnce") and self.text(i + 3) == "(":
                self.handler(i)
            elif word == "exposeInMainWorld" and after == "(":
                self.bridge(i)
            elif word == "setCertificateVerifyProc" and after == "(" or word == "on" and after == "(" and unquote(self.text(i + 2)) == "certificate-error":
                self.certificates(i)
            elif word == "setFeedURL" and after == "(":
                for t in tokens[i + 2:self.close.get(i + 1, i + 2)]:
                    if t.kind == "string" and re.match(r"(?i)http://(?!localhost|127\.)", unquote(t.text)) and not self.development_only(i):
                        self.add("HIGH", "update-over-http", i, "Updates are fetched over plain HTTP. Someone on the same network can hold back a fix or offer another file. Use https.")
                        break
            elif word in ("encryptString", "decryptString", "isEncryptionAvailable") and self.text(i - 2) == "safeStorage" and self.major and self.major >= 45:
                self.add("LOW", "electron-deprecated", i, f"`safeStorage.{word}` is deprecated in Electron 45 and gone in 46. Use the Async method; it reads the old data.")
            elif word == "BrowserView" and self.text(i - 1) == "new":
                self.add("LOW", "electron-deprecated", i, "`BrowserView` is deprecated since Electron 30 and removed in 47. Use `WebContentsView`.")

    def in_preferences(self, index):
        """Only object literals that are web preferences: named so, or with two of its keys, or passed to a window."""
        around = self.enclosing(index)[:2]
        if not around:
            return False
        inner = around[0]
        named = [t.text for t in self.tokens[max(0, inner - 6):inner]]
        keys = {t.text for t in self.tokens[inner:self.close.get(inner, inner)] if t.kind == "name"}
        return any("webPreferences" in n or "Preferences" in n for n in named) or len(keys & {"nodeIntegration", "contextIsolation", "webSecurity", "preload", "sandbox"}) > 1

    def load_url(self, i):
        first = self.tokens[i + 2] if i + 2 < len(self.tokens) else None
        if first and first.kind == "string" and re.match(r"(?i)https?://(?!localhost|127\.|\[::1\]|\$\{)", unquote(first.text)):
            self.loads_remote = True
            if first.text[1:8].lower() == "http://" and not self.development_only(i):
                self.add("HIGH", "insecure-content", i, "This window loads a page over plain HTTP. The network can put its own script into the app. Use https.")

    def open_external(self, i):
        arguments = self.arguments(i + 1)
        if not arguments:
            return
        start, stop = arguments[0]
        part = self.tokens[start:stop]
        if not part or part[0].kind == "string" and (part[0].text[0] != "`" or not part[0].text.startswith("`${")):
            return
        names = [t.text for t in part if t.kind == "name"]
        if not names or all(n.isupper() or not n[0].islower() for n in names) or any(CHECKED.search(n) for n in names) or any(t.text in ("?", "|") for t in part):
            return
        if any(t.text == "(" for t in part) or names[0] in self.imported():  # built elsewhere: where it comes from cannot be told
            return
        around = self.enclosing(i)
        function = self.function_of(i, around, names[0])
        scope = self.tokens[function:i] if function is not None else self.tokens[around[0] if around else 0:i]
        if any(CHECKED.search(unquote(t.text)) or t.kind in ("string", "regex") and re.search(r"https?:?|mailto", t.text) for t in scope):
            return
        if any(scope[k].text == "if" and names[0] in [t.text for t in scope[k + 3:k + 9]] and scope[k + 3].text == "(" for k in range(len(scope) - 4)):
            return  # `if (shouldOpen(url))`: a function of the app decides
        if function is None and len(names) > 1:  # a member of some object: where it comes from cannot be told
            return
        foreign = function is not None and self.is_foreign(function)
        self.add("HIGH" if foreign else "MEDIUM", "open-external", i, f"`openExternal({' '.join(t.text for t in part)[:40]})` opens any address, also `file:` and schemes that start programs. "
                 + ("The value comes from the page. " if foreign else "") + "Parse it with `new URL()` and let only `https:` (and `mailto:`) through.")

    def imported(self):
        """Names that this file imports or sets to a literal: constants of the app itself."""
        if not hasattr(self, "_imported"):
            self._imported = set()
            for i, token in enumerate(self.tokens):
                if token.text == "import" and self.text(i + 1) != "(":
                    while i < len(self.tokens) and self.tokens[i].kind != "string":
                        self._imported.add(self.text(i))
                        i += 1
                elif token.text == "const" and self.text(i + 2) == "=" and i + 3 < len(self.tokens) and self.tokens[i + 3].kind == "string" and not self.text(i + 3).startswith("`${"):
                    self._imported.add(self.text(i + 1))
        return self._imported

    def function_of(self, index, around, name):
        """Where the parameters start of the innermost function around the token that has `name` as a parameter."""
        candidates = [index, *around]
        for opening in candidates:
            at = opening - 1
            if opening == index:  # (url) => shell.openExternal(url)
                while at > 0 and self.text(at) not in ("=>", ";", "{", "}"):
                    at -= 1
                if self.text(at) != "=>":
                    continue
            if self.text(at) == "=>":
                at -= 1
            if self.text(at) == name:
                return at
            while at > 0 and self.text(at) not in (")", ";", "{", "}"):  # a return type
                at -= 1
            if self.text(at) == ")":
                start = self.open.get(at, 0)
                if any(t.text == name for t in self.tokens[start:at]) and self.text(start - 1) not in ("if", "for", "while", "switch"):
                    return start
        return None

    def is_foreign(self, start):
        """The function is an argument of ipcMain.on/handle, setWindowOpenHandler, or a navigation event."""
        at = start - 1
        if self.text(at) == "async":
            at -= 1
        while at > 0 and self.text(at) in (",",) or self.tokens[at].kind == "string":
            if unquote(self.text(at)) in LINK_EVENTS:
                return True
            at -= 1
        return self.text(at) == "(" and (self.text(at - 1) == "setWindowOpenHandler" or self.text(at - 3) == "ipcMain")

    def received(self, i):
        """(names of the values that the page sends, start and stop of the body) of the function in ipcMain.handle(channel, function)."""
        parts = self.arguments(i + 3)
        if len(parts) < 2:
            return set(), 0, 0
        start, stop = parts[1]
        if self.text(start) in ("async", "function"):
            start += 1 + (self.text(start + 1) == "function")
        if self.text(start) != "(":
            return set(), 0, 0
        end = self.close.get(start, start)
        names = [t.text for k, t in enumerate(self.tokens[start + 1:end], start + 1) if t.kind == "name" and self.text(k - 1) in ("(", ",", "{") and t.text != "_"]
        return set(names[1:]), end + 1, stop

    def handler(self, i):
        self.handlers += 1
        self.page_values(i)
        body = self.tokens[i:self.close.get(i + 3, i)]
        if len(body) < 8 or not any(re.search(r"(?i)^(senderFrame|sender|origin)$|valid|trusted|allowed|verify|assert|guard", t.text) for t in body if t.kind == "name"):
            self.unchecked += 1
            self.first_unchecked = self.first_unchecked or self.tokens[i].line

    def page_values(self, i):
        """A value from the page that goes straight into a command, a program start, or a file path."""
        names, start, stop = self.received(i)
        body = self.tokens[start:stop]
        if not names or any(re.search(r"(?i)valid|allowed|trusted|sanit|whitelist|startsWith|includes|assert|resolve|normalize|basename|escape|^has$|schema|parse", t.text) for t in body if t.kind == "name"):
            return
        for k in range(start, stop):
            word = self.text(k)
            if word not in ("exec", "execSync", "openPath", "readFile", "readFileSync", "writeFile", "writeFileSync", "unlink", "unlinkSync", "rm", "rmSync") or self.text(k + 1) != "(":
                continue
            parts = self.arguments(k + 1)
            if not parts:
                continue
            first = self.tokens[parts[0][0]:parts[0][1]]
            direct = len(first) == 1 and first[0].text in names
            if word in ("exec", "execSync"):
                if self.text(k - 1) == "." and not re.search(r"(?i)child|cp|process", self.text(k - 2)):
                    continue  # a regular expression or a database
                mixed = any(t.kind == "string" and any(re.search(r"\$\{[^}]*\b" + re.escape(n) + r"\b", t.text) for n in names) or t.kind == "name" and t.text in names for t in first)
                if mixed:
                    self.add("HIGH", "ipc-command", k, f"A value from the page becomes part of a shell command (`{word}`). A script in the page can add `; anything` and run it on the computer. Use `execFile` with a fixed program and the value as one argument, and check it against a list.")
                    return
            elif direct and word == "openPath":
                self.add("HIGH", "ipc-command", k, "The page chooses the file that `shell.openPath` opens, and opening a program starts it. Build the path in the main process, or allow single folders and file types.")
                return
            elif direct and self.text(k - 1) == ".":
                self.add("MEDIUM", "ipc-any-file", k, f"The page chooses the path for `{word}`, so one injected script reaches every file of the user. Let the main process keep the paths, or check that the resolved path lies inside one folder.")
                return

    def bridge(self, i):
        arguments = self.arguments(i + 1)
        if len(arguments) < 2:
            return
        start, stop = arguments[1]
        for k in range(start, stop):
            token = self.tokens[k]
            if token.kind != "name" or token.text != "ipcRenderer":
                if token.text == "electronAPI" and stop - start == 1:
                    return self.add("MEDIUM", "ipc-exposed", k, "`electronAPI` of @electron-toolkit/preload hands the page `ipcRenderer.send`, `invoke`, and `on` for every channel. Expose one function per task instead.")
                continue
            before, after = self.text(k - 1), self.text(k + 1)
            if after in (",", "}", ")") and before in ("{", ",", ":", "(") or before == "..." or k + 1 >= stop:
                return self.add("HIGH", "ipc-exposed", k, "The page gets the whole `ipcRenderer`, so a script in it can call every handler of the main process with any value. Expose one function per task.")
            if after == "." and self.text(k + 3) == "(":
                channel = self.tokens[k + 4]
                opening = self.enclosing(k)[:3]
                scope = self.tokens[start:k] if not opening else self.tokens[max(start, opening[0] - 12):k]
                if channel.kind == "name" and re.match(r"[a-z]", channel.text) and self.text(k + 5) in (",", ")") and not any(re.search(r"(?i)includes|^has$|valid|allow|whitelist|startsWith|indexOf|assert", t.text) for t in scope) \
                        and any(t.text == channel.text for t in scope):
                    return self.add("MEDIUM", "ipc-exposed", k, f"The page chooses the channel (`{channel.text}`), so a script in it can call every handler of the main process. Expose one function per channel, or check a fixed list.")
            elif after == "." and self.text(k + 3) in (",", "}") and self.text(k + 2) in ("send", "invoke", "on", "sendSync", "postMessage"):
                return self.add("HIGH", "ipc-exposed", k, f"The page gets `ipcRenderer.{self.text(k + 2)}` itself and can call every handler of the main process. Expose one function per task.")
        return None

    def certificates(self, i):
        end = self.close.get(i + 1, i)
        body = self.tokens[i + 1:end]
        calls = [k for k in range(i + 1, end) if self.text(k) in ("callback", "cb", "done") and self.text(k + 1) == "("]
        accepts = [k for k in calls if self.text(k + 2) in ("0", "true")]
        if accepts and len(accepts) == len(calls) and not any(t.text in ("if", "?", "switch") for t in body) and not self.development_only(i):
            self.add("HIGH", "certificate-check-off", i, "Every TLS certificate is accepted, so anyone on the network can read and change the traffic. Remove the handler, or compare with the one certificate you expect.")
