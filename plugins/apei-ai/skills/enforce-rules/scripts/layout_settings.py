"""What the formatters and linters of a project really do about layout: indentation, quotes, semicolons, width, commas.

Used by sort_rules.py. A setting that is not written has the default of the tool, read on 24 December 2026 in the
documentation of each: github.com/prettier/prettier (docs/options.md, docs/configuration.md), biomejs/biome
(configuration_schema.json), astral-sh/ruff (options.rs), psf/black (docs/the_black_code_style/current_style.md),
rust-lang/rustfmt (Configurations.md), editorconfig/specification, eslint/eslint (docs/src/rules), pkg.go.dev/cmd/gofmt.
"""

import json
import re

WEB, PYTHON, GO, RUST = frozenset(("js", "css", "html", "json", "markdown", "yaml")), frozenset(("python",)), frozenset(("go",)), frozenset(("rust",))
SCRIPT = frozenset(("js",))
UNKNOWN = "?"
TOPICS = ("indentation", "quotes", "semicolons", "line length", "trailing commas", "default exports", "package manager")
GLOBS = (("js", r"\bm?[jt]sx?\b|\bvue\b|\bsvelte\b"), ("python", r"\bpy\b"), ("go", r"\bgo\b"), ("rust", r"\brs\b"), ("css", r"css\b|\bless\b"), ("html", r"\bhtml\b"), ("json", r"\bjson"), ("yaml", r"\bya?ml\b"), ("markdown", r"\bmdx?\b"),
         ("java", r"\bjava\b"), ("kotlin", r"\bkts?\b"), ("ruby", r"\brb\b"), ("php", r"\bphp\b"), ("swift", r"\bswift\b"), ("shell", r"\bsh\b"), ("c", r"\b(?:c|cpp|h|hpp|cc)\b"), ("sql", r"\bsql\b"))


class Setting:
    """One tool's word on one topic. `value` is "?" when the tool decides and the value could not be read."""

    def __init__(self, value, tool, where, languages, written=True, rewrites=True):
        self.value, self.tool, self.where, self.languages, self.written, self.rewrites = str(value), tool, where, frozenset(languages), written, rewrites

    def __repr__(self):
        return f"{self.tool} {self.value} {self.where} {'written' if self.written else 'default'}"


def place(name):
    """The folder that a configuration file speaks for."""
    return name.rsplit("/", 1)[0] if "/" in name else ""


def nearest(files, home):
    """The file of a tool that holds for this folder: the closest one above it."""
    above = [(name, text) for name, text in files if not place(name) or f"{home}/".startswith(f"{place(name)}/")]
    return max(above, key=lambda f: len(place(f[0])), default=None)


# ---------------------------------------------------------------- reading the files

def loose_json(text):
    """JSON with comments and trailing commas as Python data, or None."""
    text = re.sub(r'("(?:[^"\\\n]|\\.)*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    text = re.sub(r'("(?:[^"\\\n]|\\.)*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", text)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def scalar(text):
    text = text.strip().strip("\"'")
    return {"true": True, "false": False}.get(text.lower(), int(text) if re.fullmatch(r"\d{1,6}", text) else text)


def tables(text):
    """{section: {key: value}} of the plain values in a TOML, INI, or EditorConfig file."""
    found, section = {}, ""
    found[section] = {}
    for line in text.split("\n"):
        head = re.match(r"\s*\[\[?(.+?)\]\]?\s*(?:[#;].*)?$", line)
        if head:
            section = head.group(1).strip()
            found.setdefault(section, {})
            continue
        pair = re.match(r"""\s*["']?([\w.-]+)["']?\s*=\s*("[^"]*"|'[^']*'|[^#;\s]+)""", line)
        if pair:
            found[section][pair.group(1).lower()] = scalar(pair.group(2))
    return found


def options(name, text):
    """(options, complete) of a Prettier configuration in JSON, YAML, TOML, or JavaScript."""
    data = loose_json(text)
    if data is not None:
        return data, True
    if name.endswith(".toml"):
        return tables(text)[""], "[[overrides]]" not in text
    script = re.search(r"\.[cm]?[jt]s$", name)
    body = re.split(r"\boverrides\b", text)[0]
    body = re.sub(r"(?m)(?:^|\s)//.*$|/\*.*?\*/", "", body, flags=re.S) if script else body
    found = {key: scalar(value) for key, value in re.findall(r"""(?m)(?:^|[{,\s])["']?(useTabs|tabWidth|singleQuote|semi|printWidth|trailingComma)["']?\s*:\s*("[^"\n]*"|'[^'\n]*'|\w+)""", body)}
    whole = not re.search(r"\.\.\.|\brequire\(|(?m:^\s*import\b)|\bextends\b", text) if script else ":" in text
    return found, whole


# ---------------------------------------------------------------- one reader for each tool

def editorconfig(topic, where, text):
    """One setting for each kind of file that a section names."""
    keys = {"indentation": ("indent_style", "indent_size", "tab_width"), "line length": ("max_line_length",)}.get(topic)
    if not keys:
        return []
    found, base = [], {}
    for section, held in tables(text).items():
        values = {k: held[k] for k in keys if k in held}
        languages = {language for language, pattern in GLOBS if re.search(pattern, section)}
        if section == "*":
            base = values
        elif not languages or not values:
            continue
        merged = {**base, **values}
        value = merged.get("max_line_length") if topic == "line length" else "tab" if merged.get("indent_style") == "tab" else merged.get("indent_size", merged.get("tab_width"))
        value = {"tab": "tabs", "off": None, "unset": None}.get(value, value)
        if value is None and merged.get("indent_style") == "space":
            value = UNKNOWN
        if value is not None:
            found.append(Setting(value, "EditorConfig", where, languages, rewrites=False))
    return found


def prettier(topic, where, text, editor, old):
    data, whole = options(where, text)
    if set(data) <= {"$schema"} and not whole:
        return [Setting(UNKNOWN, "Prettier", where, WEB)]
    general = next((s for s in editor if not s.languages), None)
    if topic == "indentation":
        written = "useTabs" in data or "tabWidth" in data
        value = "tabs" if data.get("useTabs") is True else data.get("tabWidth")
        if value is None and general and "useTabs" not in data:
            return [Setting(general.value, "Prettier (from .editorconfig)", where, WEB)]
        return [Setting(value if value is not None else 2 if whole else UNKNOWN, "Prettier", where, WEB, written)]
    if topic == "line length":
        if "printWidth" not in data and general:
            return [Setting(general.value, "Prettier (from .editorconfig)", where, WEB)]
        return [Setting(data.get("printWidth", 80 if whole else UNKNOWN), "Prettier", where, WEB, "printWidth" in data)]
    key, names, default = {"quotes": ("singleQuote", ("single", "double"), False), "semicolons": ("semi", ("yes", "no"), True), "trailing commas": ("trailingComma", None, "es5" if old else "all")}[topic]
    value = data.get(key, default if whole else None)
    if value is None:
        return [Setting(UNKNOWN, "Prettier", where, SCRIPT, False)]
    return [Setting(("no" if value == "none" else "yes") if names is None else names[0] if value is True else names[1], "Prettier", where, SCRIPT, key in data)]


def biome(topic, where, text, editor):
    data = loose_json(text)
    if data is None:
        return [Setting(UNKNOWN, "Biome", where, WEB)]
    part = lambda *path: _dig(data, path)
    formatter, script = part("formatter"), part("javascript", "formatter")
    if formatter.get("enabled") is False or script.get("enabled") is False and topic not in ("indentation", "line length"):
        return []
    whole, languages = "extends" not in data, frozenset(("js", "css", "json"))
    if topic == "indentation":
        style = script.get("indentStyle", formatter.get("indentStyle"))
        width = script.get("indentWidth", formatter.get("indentWidth"))
        if style is None and formatter.get("useEditorconfig") is True:
            return [Setting(s.value, "Biome (from .editorconfig)", where, languages) for s in editor if not s.languages]
        value = UNKNOWN if style is None and not whole else "tabs" if style in (None, "tab") else width or (2 if whole else UNKNOWN)
        return [Setting(value, "Biome", where, languages, style is not None)]
    key, holder, default, names = {"line length": ("lineWidth", {**formatter, **script}, 80, {}), "quotes": ("quoteStyle", script, "double", {}), "semicolons": ("semicolons", script, "always", {"always": "yes", "asNeeded": "no"}),
                                   "trailing commas": ("trailingCommas", script, "all", {"all": "yes", "es5": "yes", "none": "no"})}[topic]
    value = holder.get(key, default if whole else UNKNOWN)
    return [Setting(names.get(value, value), "Biome", where, languages if topic == "line length" else SCRIPT, key in holder)]


def _dig(data, path):
    for key in path:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def eslint(topic, where, text):
    """Only rules that are written down: `"quotes": ["error", "single"]`, also with a plugin's name in front."""
    if topic == "default exports":
        pairs = (("no-default-export", "named"), ("prefer-default-export", "default"))
        return [Setting(value, f"ESLint `{rule}`", where, SCRIPT, rewrites=False) for rule, value in pairs if re.search(rf"{rule}[\"']?\s*:\s*\[?\s*(?:[\"'](?:error|warn)|[12]\b)", text)]
    rule = {"indentation": "indent", "quotes": "quotes", "semicolons": "semi", "line length": "max-len", "trailing commas": "comma-dangle"}[topic]
    match = re.search(rf"""["'](?:[@\w-]+/)*(?:[\w-]+/)?{rule}["']\s*:\s*(\[?)\s*(?:["'](error|warn|off)["']|([012])\b)\s*,?\s*(?:["']([\w-]+)["']|(\d+)|(\{{[^{{}}]*\}}))?""", text) or \
        re.search(rf"""(?m)(?:^|[{{,])\s*{rule}\s*:\s*(\[?)\s*["']?(?:(error|warn|off)|([012])\b)["']?\s*,?\s*(?:["']([\w-]+)["']|(\d+)|(\{{[^{{}}]*\}}))?""", text)
    if not match or match.group(2) == "off" or match.group(3) == "0":
        return []
    listed, _, _, word, number, extra = match.groups()
    word = word if listed else None
    if topic == "line length":
        inner = re.search(r"\bcode[\"']?\s*:\s*(\d+)", extra or "")
        value = number if listed and number else inner.group(1) if inner else 80
    elif topic == "indentation":
        value = "tabs" if word == "tab" else number if listed and number else 4
    elif topic == "quotes":
        value = {"backtick": UNKNOWN}.get(word, word or "double")
    elif topic == "semicolons":
        value = "no" if word == "never" else "yes"
    else:
        value = UNKNOWN if extra else "no" if word in (None, "never") else "yes"
    return [Setting(value, f"ESLint `{rule}`", where, SCRIPT)]


def ruff(topic, where, text, formats):
    held, prefix = tables(text), "tool.ruff." if "pyproject" in where or "[tool.ruff" in text else ""
    top, form = held.get(prefix.rstrip("."), {}) if prefix else held[""], held.get(f"{prefix}format", {})
    whole = "extend" not in top
    if topic == "line length":
        return [Setting(top.get("line-length", 88 if whole else UNKNOWN), "Ruff", where, PYTHON, "line-length" in top)] if formats or "line-length" in top else []
    if not formats:
        return []
    if topic == "indentation":
        value = "tabs" if form.get("indent-style") == "tab" else top.get("indent-width", 4 if whole else UNKNOWN)
        return [Setting(value, "Ruff", where, PYTHON, "indent-style" in form or "indent-width" in top)]
    if topic == "quotes":
        value = form.get("quote-style", "double" if whole else UNKNOWN)
        return [Setting(value, "Ruff", where, PYTHON, "quote-style" in form)] if value != "preserve" else []
    return [Setting("yes", "Ruff", where, PYTHON, False)] if topic == "trailing commas" else []


def black(topic, where, text):
    held = tables(text).get("tool.black", {})
    if topic == "quotes" and held.get("skip-string-normalization") is True:
        return []
    value = {"line length": held.get("line-length", 88), "indentation": 4, "quotes": "double", "trailing commas": "yes"}.get(topic)
    return [Setting(value, "Black", where, PYTHON, topic == "line length" and "line-length" in held)] if value else []


def rustfmt(topic, where, text):
    held = tables(text)[""] if "rustfmt" in where else {}
    if topic == "indentation":
        return [Setting("tabs" if held.get("hard_tabs") is True else held.get("tab_spaces", 4), "rustfmt", where, RUST, "hard_tabs" in held or "tab_spaces" in held)]
    return [Setting(held.get("max_width", 100), "rustfmt", where, RUST, "max_width" in held)] if topic == "line length" else []


def settings(project, topic, home):
    """Every setting that holds in this folder. Tools without a reader give a setting with the value "?"."""
    found, of = [], lambda tool: nearest(project.texts.get(tool, []), home)
    if topic == "package manager":
        entry = of("package")
        match = re.search(r'"packageManager"\s*:\s*"(\w+)@|only-allow (\w+)', entry[1]) if entry else None
        return [Setting(match.group(1) or match.group(2), "`packageManager`" if match.group(1) else "`only-allow`", entry[0], (), rewrites=False)] if match else []
    entry = of("eslint")
    if entry:
        found += eslint(topic, *entry)
    if topic == "default exports":
        return found
    editor = editorconfig(topic, *of("editorconfig")) if of("editorconfig") else []
    entry, package = of("prettier"), of("package")
    if not entry and package and re.search(r"\bprettier (?:-|\.|[\w\"'])", package[1]):
        entry = package[0], "{}"  # it runs without a configuration, so everything is the default
    if entry:
        old = re.search(r'"prettier"\s*:\s*"[\^~>=v ]*([12])\.', package[1]) if package else None
        found += prettier(topic, *entry, editor, old)
    entry = of("biome")
    if entry:
        found += biome(topic, *entry, editor)
    formats = project.one("ruff-format", "", home)
    entry = of("ruff")
    if entry or formats:
        found += ruff(topic, *(entry or (formats[1], "")), bool(formats))
    entry = of("black")
    if entry:
        found += black(topic, *entry)
    entry = of("gofmt") if topic == "indentation" else None
    if entry:
        found.append(Setting("tabs", "gofmt", entry[0], GO, False))
    entries = [e for e in project.texts.get("rustfmt", []) if not place(e[0]) or f"{home}/".startswith(f"{place(e[0])}/")]
    if entries and topic in ("indentation", "line length"):
        found += rustfmt(topic, *max(entries, key=lambda e: ("rustfmt" in e[0], len(place(e[0])))))
    for tool, languages in (("dprint", WEB), ("ktlint", ("kotlin",)), ("php-cs-fixer", ("php",)), ("swiftformat", ("swift",)), ("clang-format", ("c",))):
        entry = of(tool) if topic != "trailing commas" else None
        if entry:
            found.append(Setting(UNKNOWN, tool, entry[0], languages))
    covered = {language for s in found for language in s.languages}
    return found + [s for s in editor if not s.languages or not s.languages <= covered]
