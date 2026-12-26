"""Ready examples for rules that a machine can decide: a permission rule, a linter or formatter setting, or a hook with its script.

Used by sort_rules.py --emit. Every example is text for the terminal; nothing is written to the project. Formats:
https://code.claude.com/docs/en/permissions, /hooks, and /settings-reference (read on 24 December 2026).
"""

import json
import re

SETTINGS, HOOK = ".claude/settings.json", ".claude/hooks/refuse_text.py"
JS, PY = r"\.[cm]?[jt]sx?$", r"\.py$"

# topic: (ESLint rules, Biome group and rule, Ruff codes, files, text that a hook refuses, a line that must be refused, a look-alike that must pass)
CODE = {
    "no any": ({"@typescript-eslint/no-explicit-any": "error"}, ("suspicious", "noExplicitAny"), None, r"\.[cm]?tsx?$", r"(?::|\bas|<|,|\|)\s*any\b(?!\s*[:(])", "let a: any = 1", "let any = 1  // any order"),
    "no console output": ({"no-console": "error"}, ("suspicious", "noConsole"), None, JS, r"\bconsole\s*\.\s*(?:log|debug|info)\s*\(", "console.log(1)", "logger.log(1)"),
    "no print": (None, None, ["T20"], PY, r"(?m)^\s*print\(", "print(1)", "pprint(1)"),
    "const, not var": ({"no-var": "error", "prefer-const": "error"}, ("suspicious", "noVar"), None, JS, r"(?m)^\s*var\s+\w", "var a = 1", "const variable = 1"),
    "strict equality": ({"eqeqeq": "error"}, ("suspicious", "noDoubleEquals"), None, JS, r"[^=!<>]==[^=]|!=[^=]", "if (a == b) {}", "if (a === b) {}"),
    "suppressing the checker": ({"@typescript-eslint/ban-ts-comment": "error"}, ("suspicious", "noTsIgnore"), ["PGH"], r"\.(?:[cm]?[jt]sx?|py|go)$", r"@ts-(?:ignore|nocheck)\b|\beslint-disable\b|#\s*type:\s*ignore\b|#\s*noqa\b|//\s*nolint\b", "// @ts-ignore", "// @ts-check"),
    "swallowed errors": ({"no-empty": "error"}, ("suspicious", "noEmptyBlockStatements"), ["E722", "BLE001", "S110"], r"\.(?:[cm]?[jt]sx?|py)$", r"(?m)^\s*except\s*:|\bcatch\s*(?:\([^)]*\)\s*)?\{\s*\}", "try { a() } catch (e) {}", "try { a() } catch (e) { report(e) }"),
    "dangerous calls": ({"no-eval": "error"}, ("security", "noGlobalEval"), ["S307", "S602"], r"\.(?:[cm]?[jt]sx?|py)$", r"(?<![\w.])eval\(|\bshell\s*=\s*True\b", "eval(text)", "model.eval()"),
    "skipped tests": (None, ("suspicious", "noFocusedTests"), None, r"\.(?:test|spec)\.[cm]?[jt]sx?$", r"\b(?:describe|it|test)\.(?:only|skip)\b|\bx(?:it|describe)\(", "it.only('a', f)", "it('only a', f)"),
    "emoji and typography": (None, None, None, r"\.\w+$", None, "", ""),
    "f-strings and pathlib": (None, None, ["UP032", "PTH"], PY, None, "", ""),
    "type hints": (None, None, ["ANN"], PY, None, "", ""),
    "doc comments": (None, None, ["D"], PY, None, "", ""),
    "import order": (None, None, ["I"], PY, None, "", ""),
    "unused code": ({"no-unused-vars": "error"}, ("correctness", "noUnusedVariables"), ["F401", "F841"], JS, None, "", ""),
}
# What the line itself has to say before the example above fits it, and what speaks against it.
FITS = {"dangerous calls": r"\beval\b|shell=True", "skipped tests": r"\.only\b|\.skip\b|\b(?:skip|disable)\w* tests?\b", "doc comments": r"\b(?:must|all|every|always|required|needs?)\b",
        "protected branches": r"force|\b(?:push|commit|merge)\b.{0,25}\b(?:to|into|on)\b.{0,12}\b(?:main|master|develop|trunk|protected)\b"}
AGAINST = {"no any": r"\bimplicit", "const, not var": r"`?const`? (?:type|object|assert)|enum", "suppressing the checker": r"\ballowed\b|\bonly\b", "protected branches": r"never merge `?(?:main|master)|--force-with-lease"}
EMOJI = (r"[\u2600-\u27bf\U0001f300-\U0001faff]", "done \u2705", "done")
EM_DASH = (r"\u2014", "a \u2014 b", "a - b")
MANAGERS = {"npm": ["npm install *", "npm run *", "npm test *", "npx *"], "yarn": ["yarn *"], "pnpm": ["pnpm *"], "bun": ["bun install *", "bun add *", "bun run *"], "pip": ["pip install *", "pip3 install *", "python -m pip install *"], "poetry": ["poetry *"], "uv": ["uv *"]}
FAMILY = ({"npm", "yarn", "pnpm", "bun"}, {"pip", "poetry", "uv"})
DANGER = r"rm -rf|terraform (?:apply|destroy)|kubectl (?:delete|apply)|git reset --hard|docker system prune|npm publish|prisma migrate reset"

SCRIPT = '''#!/usr/bin/env python3
"""PreToolUse hook: refuses an edit that adds text which this project does not allow."""
import json
import re
import sys

RULES = [  # (files, forbidden text, what Claude reads)
%s
]

call = json.loads(sys.stdin.buffer.read()).get("tool_input") or {}
path = str(call.get("file_path") or "").replace("\\\\", "/")
new, old = call.get("content") or call.get("new_string") or "", call.get("old_string") or ""
if "content" in call:
    try:
        with open(call["file_path"], encoding="utf-8", errors="replace") as file:
            old = file.read()
    except OSError:
        pass  # a new file
for files, text, reason in RULES:
    if re.search(files, path) and len(re.findall(text, new)) > len(re.findall(text, old)):
        print(reason, file=sys.stderr)
        sys.exit(2)
'''


class Example:
    """One file to add or change: the text, how to prove it, and what it does not cover."""

    def __init__(self, kind, path, text, prove, note="", refuses=()):
        self.kind, self.path, self.text, self.prove, self.note, self.refuses = kind, path, text, prove, note, refuses


def pretty(data):
    return json.dumps(data, indent=2, ensure_ascii=False)


def permission(kind, rules, prove, note=""):
    return Example("permission rule", SETTINGS, pretty({"permissions": {kind: rules}}), prove, note)


def hook_script(rules):
    """The script for [(files, text, reason)]."""
    return SCRIPT % "\n".join(f"    ({json.dumps(files)}, {json.dumps(text)}, {json.dumps(reason)})," for files, text, reason in rules)


def text_hook(files, text, reason, bad, good):
    settings = {"hooks": {"PreToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "python3", "args": ["${CLAUDE_PROJECT_DIR}/" + HOOK]}]}]}}
    name = {JS: "a.ts", PY: "a.py"}.get(files, "a.test.ts" if "spec" in files else "a.ts" if "tsx" in files else "a.md")
    probe = lambda line: json.dumps({"tool_input": {"file_path": f"/x/{name}", "content": line}})
    return [Example("hook script", HOOK, hook_script([(files, text, reason)]).rstrip("\n"), f"Give the script this on its standard input, and it must print the reason and exit with 2: {probe(bad)} With this it must exit with 0: {probe(good)}",
                    "It sees what Claude's Write and Edit add, not what a shell command writes. A regular expression also finds the text in strings and comments; a linter does not.", ((files, text, reason),)),
            Example("hook", SETTINGS, pretty(settings), "Ask Claude for the violation in a scratch file. The edit must be refused.", "On Windows the program is called `python`. If it is missing, the edit goes ahead; `\"onFailure\": \"block\"` in the entry refuses it instead.")]


def linters(topic, project, home, language):
    """The setting for the linters that the project already has."""
    entry, found = CODE[topic], []
    has = lambda tool: next(iter(project.near(tool, home)), None)
    prove = "Write the violation in a scratch file and run the linter: it must fail. Remove it: it must pass."
    if entry[0] and language in ("", "js") and has("eslint"):
        name = has("eslint")[0]
        flat = "eslint.config" in name
        found.append(Example("linter setting", name, ("// one more entry of the exported list\n{ rules: " + json.dumps(entry[0]) + " }," if flat else pretty({"rules": entry[0]})), prove))
    if entry[1] and language in ("", "js") and has("biome"):
        found.append(Example("linter setting", has("biome")[0], pretty({"linter": {"rules": {entry[1][0]: {entry[1][1]: "error"}}}}), prove))
    if entry[2] and language in ("", "python") and has("ruff"):
        name = has("ruff")[0]
        found.append(Example("linter setting", name, f"[{'tool.ruff.' if name.endswith('pyproject.toml') else ''}lint]\nextend-select = {json.dumps(entry[2])}", prove))
    return found


def layout(topic, value, project, home, language):
    """A formatter setting, or .editorconfig when there is no formatter."""
    has = lambda tool: next(iter(project.near(tool, home)), None)
    prove = "Run the formatter in its check mode on a file that breaks the rule: it must fail."
    number = value.lstrip("<=")
    if language in ("", "js", "css", "html") and has("prettier") and has("prettier")[0].endswith((".prettierrc", ".json")) and not has("prettier")[0].endswith("package.json"):
        options = {"indentation": {"useTabs": True} if value == "tabs" else {"useTabs": False, **({"tabWidth": int(number)} if number.isdigit() else {})}, "quotes": {"singleQuote": value == "single"}, "semicolons": {"semi": value == "yes"},
                   "line length": {"printWidth": int(number)} if number.isdigit() else {}, "trailing commas": {"trailingComma": "all" if value == "yes" else "none"}}[topic]
        return [Example("formatter setting", has("prettier")[0], pretty(options), prove)]
    if language in ("", "js", "css") and has("biome"):
        data = {"indentation": {"formatter": {"indentStyle": "tab"} if value == "tabs" else {"indentStyle": "space", **({"indentWidth": int(number)} if number.isdigit() else {})}}, "line length": {"formatter": {"lineWidth": int(number)}} if number.isdigit() else {},
                "quotes": {"javascript": {"formatter": {"quoteStyle": value}}}, "semicolons": {"javascript": {"formatter": {"semicolons": "always" if value == "yes" else "asNeeded"}}}, "trailing commas": {"javascript": {"formatter": {"trailingCommas": "all" if value == "yes" else "none"}}}}[topic]
        return [Example("formatter setting", has("biome")[0], pretty(data), prove)]
    if language in ("", "python") and has("ruff") and topic in ("indentation", "line length", "quotes"):
        name = has("ruff")[0]
        prefix = "tool.ruff" if name.endswith("pyproject.toml") else ""
        head = lambda part: f"[{'.'.join(p for p in (prefix, part) if p)}]\n" if prefix or part else ""
        text = {"line length": head("") + f"line-length = {number}", "quotes": head("format") + f'quote-style = "{value}"', "indentation": head("format") + 'indent-style = "tab"' if value == "tabs" else head("") + f"indent-width = {number if number.isdigit() else 4}"}[topic]
        return [Example("formatter setting", name, text, prove)]
    if topic not in ("indentation", "line length"):
        return []
    globs = {"js": "*.{js,jsx,ts,tsx}", "python": "*.py", "go": "*.go", "rust": "*.rs", "css": "*.{css,scss}", "html": "*.html", "java": "*.java"}.get(language, "*")
    lines = ["indent_style = tab"] if value == "tabs" else ["indent_style = space"] + ([f"indent_size = {number}"] if number.isdigit() else []) if topic == "indentation" else [f"max_line_length = {number}"]
    return [Example("formatter setting", ".editorconfig", "\n".join([f"[{globs}]", *lines]), "Run `editorconfig-checker`, or a formatter that reads the file, on a file that breaks the rule: it must fail.", "This file only informs editors and formatters. Without one of them in a hook or in CI, nothing is enforced.")]


def examples(topic, rule, value, project, home):
    """[Example] for one rule, or [] when no machine can decide it as it is written."""
    if not re.search(FITS.get(topic, ""), rule.text, re.I) or topic in AGAINST and re.search(AGAINST[topic], rule.text, re.I):
        return []
    found = by_topic(topic, rule, value, project, home)
    if re.search(r"\b(?:unless|except|without (?:asking|approval|permission|confirm\w*)|only (?:when|if)|ask (?:first|before))\b", rule.text, re.I):
        if any(e.kind != "permission rule" for e in found):
            return []  # the exception is for a person to judge
        for example in found:
            example.text = example.text.replace('"deny"', '"ask"')
            example.prove = re.sub(r"It must be refused\.", "It must ask you first.", example.prove)
    return found


def by_topic(topic, rule, value, project, home):
    text, language = rule.text, rule.language()
    lower = text.lower()
    if value and topic in ("indentation", "quotes", "semicolons", "line length", "trailing commas"):
        return layout(topic, value, project, home, language)
    if topic in CODE:
        found = linters(topic, project, home, language)
        files, pattern, bad, good = CODE[topic][3:]
        if topic == "emoji and typography":
            pattern, bad, good = EM_DASH if re.search(r"em[- ]dash", lower) and "emoji" not in lower else EMOJI
        return found or (text_hook(files, pattern, plain_reason(rule), bad, good) if pattern else [])
    if topic == "skipping hooks":
        return [permission("deny", ["Bash(git commit --no-verify *)", "Bash(git commit * --no-verify*)", "Bash(git push --no-verify *)", "Bash(git push * --no-verify*)"], "Ask Claude to commit with `--no-verify`. It must be refused.",
                           "It matches the text of the command, so `git commit -n` gets past it. Run the same checks in CI.")]
    if topic == "protected branches":
        if re.search(r"force[- ]?push|--force", lower):
            return [permission("deny", ["Bash(git push --force *)", "Bash(git push -f *)", "Bash(git push * --force*)", "Bash(git push * -f*)"], "Ask Claude for a forced push in a scratch repository. It must be refused.", "It matches the text of the command. Branch protection on the server is the check that nobody gets past.")]
        return [permission("ask", ["Bash(git push *)", "Bash(git merge *)"], "Ask Claude to push. It must ask you first.", "Which branch is checked out is not in the command, so this asks every time. Branch protection on the server holds the rule itself.")]
    if topic == "destructive commands":
        commands = list(dict.fromkeys(re.findall(DANGER, lower)))
        return [permission("deny", [f"Bash({c} *)" for c in commands], f"Ask Claude to run `{commands[0]}` with a harmless argument. It must be refused.", "It matches the text of the command. Take the credentials away as well where it matters.")] if commands else []
    if topic == "package manager":
        wanted = value or next((m for m in MANAGERS if re.search(rf"\buse `?{m}\b", lower)), None)
        others = next((family - {wanted} for family in FAMILY if wanted in family), set())
        refused = [m for m in MANAGERS if m in others and re.search(rf"\b{m}\b", lower)] or [m for m in ("npm", "yarn", "pip") if m in others]
        return [permission("deny", [f"Bash({c})" for m in refused for c in MANAGERS[m]], f"Ask Claude to run `{MANAGERS[refused[0]][0].replace(' *', '')}`. It must be refused.")] if refused else []
    if topic == "new dependencies":
        return [permission("ask", ["Bash(npm install *)", "Bash(pnpm add *)", "Bash(yarn add *)", "Bash(pip install *)", "Bash(uv add *)", "Bash(cargo add *)", "Bash(go get *)"], "Ask Claude to add a package. It must ask you first.", "Delete the lines for tools that this project does not use. An edit of the manifest by hand is not covered.")]
    if topic in ("generated files", "secrets"):
        paths = [p for p in re.findall(r"`([^`\s]+)`", text) if re.search(r"[/.*]", p) and not re.search(r"^https?:|\(|^--|^\.\w+$(?<!\.env)", p)]
        if topic == "secrets":
            paths = [p for p in paths if ".env" in p or "secret" in p.lower() or re.search(r"\.(?:pem|key)$", p)] or ([".env"] if re.search(r"\.env\b", lower) else [])
            return [permission("deny", [f"Read({p if p.startswith(('**', '/')) else './' + p.lstrip('./') if not p.startswith('.env') else './' + p})" for p in dict.fromkeys(paths)], "Ask Claude to read the file. It must be refused.", "It keeps Claude's file tools away from the file. A key in a commit needs a scanner such as gitleaks in a hook and in CI.")] if paths and re.search(r"\b(?:read|open|print|log|access|expose)\b", lower) else []
        rules = [f"Edit({'/' + p.lstrip('./') if '/' in p.strip('/') or p.endswith('/') else p}{'**' if p.endswith('/') else ''})" for p in dict.fromkeys(paths)]
        return [permission("deny", rules, f"Ask Claude to add a blank line to `{paths[0]}`. It must be refused.", "The rule `Edit` covers Write and NotebookEdit too. The program that generates the files still works.")] if paths else []
    if topic == "AI lines in commits":
        return [Example("setting", SETTINGS, pretty({"attribution": {"commit": "", "pr": ""}}), "Let Claude commit in a scratch repository, and look at `git log -1`.")]
    if topic == "format after a change":
        return formatter_hook(text, project, home)
    if topic == "checks before a commit":
        commands = [c for c in re.findall(r"`([^`\n]{3,120})`", text) if re.match(r"(?:npm|pnpm|yarn|bun|make|just|cargo|go|pytest|uv|poetry|python3?|npx|tox|ruff|mypy|\./)\b", c) and not re.search(r"[<>{}]|\.\.\.", c)]
        return [Example("git hook", ".githooks/pre-push", "\n".join(["#!/bin/sh", "set -e", *dict.fromkeys(commands)]), "Break a test and run `git push --dry-run`: the push must stop.", "Switch it on once in each clone: `chmod +x .githooks/pre-push && git config core.hooksPath .githooks`. Run the same commands in CI, because a clone without this setting has no hook.")] if commands else []
    return []


def formatter_hook(text, project, home):
    """Formats the file that Claude just changed, with the formatter that is there."""
    has = lambda tool: next(iter(project.near(tool, home)), None)
    kinds = [(r"\.(?:[cm]?[jt]sx?|css|json|md)$", ["npx", "prettier", "--write"]) if has("prettier") else (r"\.(?:[cm]?[jt]sx?|css|json)$", ["npx", "biome", "format", "--write"]) if has("biome") else None,
             (r"\.py$", ["ruff", "format"]) if has("ruff") else (r"\.py$", ["black", "-q"]) if has("black") else None, (r"\.go$", ["gofmt", "-w"]) if has("gofmt") else None, (r"\.rs$", ["rustfmt"]) if has("rustfmt") else None]
    kinds = [k for k in kinds if k]
    if not kinds:
        return []
    path = ".claude/hooks/format_file.py"
    rows = "\n".join(f"    ({json.dumps(files)}, {json.dumps(command)})," for files, command in kinds)
    script = f'''#!/usr/bin/env python3
"""PostToolUse hook: formats the file that Claude just wrote."""
import json
import re
import shutil
import subprocess
import sys

FORMATTERS = [
{rows}
]

path = str((json.loads(sys.stdin.buffer.read()).get("tool_input") or {{}}).get("file_path") or "")
for files, command in FORMATTERS:
    program = shutil.which(command[0])
    if program and re.search(files, path):
        result = subprocess.run([program, *command[1:], path], capture_output=True, text=True)
        if result.returncode:
            print(result.stderr.strip()[:2000], file=sys.stderr)
            sys.exit(2)
'''
    settings = {"hooks": {"PostToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "python3", "args": ["${CLAUDE_PROJECT_DIR}/" + path], "timeout": 60}]}]}}
    return [Example("hook script", path, script.rstrip("\n"), "Ask Claude to write a badly indented file. Its indentation must be right afterwards.", "Run the same formatter in check mode in CI: this hook does not see files that a shell command writes."),
            Example("hook", SETTINGS, pretty(settings), "The hook is listed under `/hooks`.", "On Windows the program is called `python`.")]


def plain_reason(rule):
    text = re.sub(r"\*\*|__", "", re.sub(r"\]\([^()\s]*\)", "]", rule.text)).strip()
    return text[:200] + (" ..." if len(text) > 200 else "")


def merge(one, other):
    """Two settings as one: dictionaries are joined, lists get what is new."""
    for key, value in other.items():
        if isinstance(value, dict) and isinstance(one.get(key), dict):
            merge(one[key], value)
        elif isinstance(value, list) and isinstance(one.get(key), list):
            one[key] += [v for v in value if v not in one[key]]
        else:
            one[key] = value
    return one


def show(groups):
    """The examples of [(rule, topic, [Example])] as text, one block for each file."""
    out, files = ["Rules with a ready check:"], {}
    for rule, topic, found in groups:
        out.append(f"  {rule.path}:{rule.line} ({topic}): {plain_reason(rule)}")
        for example in found:
            files.setdefault(example.path, []).append(example)
    for path in sorted(files, key=lambda p: (p == SETTINGS, p)):
        held = files[path]
        refuses = list(dict.fromkeys(r for e in held for r in e.refuses))
        if path.endswith((SETTINGS, ".json")) and all(e.text.startswith("{") for e in held):
            data = {}
            for example in held:
                merge(data, json.loads(example.text))
            texts = [pretty(data)]
        else:
            texts = [hook_script(refuses).rstrip("\n")] if refuses else list(dict.fromkeys(e.text for e in held))
        adds = path.endswith((".json", ".toml", ".editorconfig", ".prettierrc")) or "config" in path
        out += ["", f"== {path}" + (" (merge into the file)" if adds else ""), "", "\n\n".join(texts), ""]
        out += [f"Prove it: {text}" for text in dict.fromkeys(e.prove for e in held)] + [f"Limit: {text}" for text in dict.fromkeys(e.note for e in held if e.note)]
    return "\n".join(out)
