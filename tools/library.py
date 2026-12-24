"""What the tools in this folder share: which plugins exist, what they contain, and writing generated files."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "shared"))

import apei_yaml  # noqa: E402


class Plugin:
    """One plugin folder. The core plugin lives in the repository root, the packs in plugins/."""

    def __init__(self, folder, root):
        self.folder, self.root = folder, root
        self.core = folder == root
        self.manifest = read_json(folder / ".claude-plugin/plugin.json")
        self.name = self.manifest.get("name", "")
        self.version = self.manifest.get("version", "")
        self.source = "./" if self.core else f"./plugins/{folder.name}"
        self.skills = [Component(path, "skill") for path in sorted(folder.glob("skills/*/SKILL.md"))]
        self.agents = [Component(path, "agent") for path in sorted(folder.glob("agents/*.md"))]

    @property
    def dependencies(self):
        return [item if isinstance(item, str) else item.get("name", "") for item in self.manifest.get("dependencies", [])]


class Component:
    """A skill or an agent, with its frontmatter. `problem` says why the frontmatter could not be read."""

    def __init__(self, path, kind):
        self.path, self.kind, self.problem, self.fields = path, kind, "", {}
        self.text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.folder = path.parent.name if kind == "skill" else path.stem
        match = re.match(r"---\n(.*?)\n---(?:\n|\Z)", self.text, re.S)
        try:
            fields = apei_yaml.load(match.group(1)) if match else None
        except apei_yaml.YamlError as error:
            self.problem = str(error)
            fields = None
        if isinstance(fields, dict):
            self.fields = fields
        elif not self.problem:
            self.problem = "no frontmatter"
        self.name = str(self.fields.get("name", self.folder))
        self.scripts = kind == "skill" and any((path.parent / "scripts").glob("*"))

    def field(self, name):
        value = self.fields.get(name)
        return "" if value is None else str(value)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def folders(root):
    """Plugin folders with a manifest, and pack folders that have none yet."""
    packs = sorted(path for path in (root / "plugins").glob("*") if path.is_dir() and not path.name.startswith("."))
    ready = [path for path in packs if (path / ".claude-plugin/plugin.json").is_file()]
    return ready, [path for path in packs if path not in ready]


def plugins(root=ROOT):
    return [Plugin(path, root) for path in [root, *folders(root)[0]]]


def to_json(value):
    """JSON the way this repository writes it: two spaces, short lists and small objects on one line."""
    text = json.dumps(value, indent=2, ensure_ascii=False)

    def fold(match):
        flat = re.sub(r"\s*\n\s*", " ", match.group(0)).replace("[ ", "[").replace(" ]", "]")
        return flat if len(flat) <= 100 else match.group(0)

    return re.sub(r"\[[^\[\]{}]*\]|\{[^\[\]{}]*\}", fold, text) + "\n"


def current(path):
    return path.read_text(encoding="utf-8") if path.is_file() else None


def put(path, text, check, stale, root=ROOT):
    """Write text when it differs. In check mode only note the file in `stale`."""
    if current(path) == text:
        return
    stale.append(path.relative_to(root).as_posix())
    if not check:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def between(text, marker, body):
    """Replace what stands between `<!-- marker:start -->` and `<!-- marker:end -->`."""
    start, end = f"<!-- {marker}:start -->", f"<!-- {marker}:end -->"
    if text.count(start) != 1 or text.count(end) != 1 or text.index(start) > text.index(end):
        raise ValueError(f"needs exactly one {start} and one {end}, in this order")
    before, after = text[:text.index(start)], text[text.index(end):]
    return f"{before}{start}\n\n{body.strip()}\n\n{after}"
