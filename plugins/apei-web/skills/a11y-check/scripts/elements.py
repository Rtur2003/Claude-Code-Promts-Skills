"""What the accessibility rules know about an element: its role, its name, whether it can take focus, and
whether it is on the screen at all. None means: decided at run time, so no rule may judge it.
Used by check_a11y.py and structure_rules.py. Standard library only."""

import re

import markup
from markup import Expr, Text

ROLES = set("""alert alertdialog application article banner blockquote button caption cell checkbox code columnheader combobox
comment complementary contentinfo definition deletion dialog directory document emphasis feed figure form generic grid gridcell
group heading image img insertion link list listbox listitem log main mark marquee math menu menubar menuitem menuitemcheckbox
menuitemradio meter navigation none note option paragraph presentation progressbar radio radiogroup region row rowgroup
rowheader scrollbar search searchbox sectionfooter sectionheader separator slider spinbutton status strong subscript suggestion
superscript switch tab table tablist tabpanel term text textbox time timer toolbar tooltip tree treegrid treeitem
graphics-document graphics-object graphics-symbol""".split())
ICONS = re.compile(r"^(?:lucide|react-icons|@tabler/icons|@heroicons|@phosphor-icons|phosphor|@radix-ui/react-icons|@mui/icons-material|"
                   r"@fortawesome|react-feather|@ant-design/icons|iconoir|@carbon/icons|@fluentui/react-icons|@remixicon|@hugeicons|bootstrap-icons|"
                   r"@primer/octicons|unplugin-icons|~icons|@iconify)")
IMAGES = re.compile(r"^(?:next/(?:legacy/|future/)?image|@unpic/\w+)$")
HIDDEN_CLASS = re.compile(r"(?:^|\s)(?:hidden|invisible|d-none|is-hidden)(?=\s|$)")
SHOWN_WIDE = re.compile(r":(?:block|flex|grid|inline[\w-]*|table[\w-]*|contents|visible)(?=\s|$)|d-\w+-(?:block|flex|inline)")  # "hidden md:block" shows it on wide screens
SCREEN_READER_CLASS = re.compile(r"(?:^|[\s_-])(?:sr-only|visually-?hidden|screen-reader(?:-text|-only)?|a11y-hidden)(?=\s|$|[_-])", re.I)
LIGATURE = re.compile(r"(?:^|\s)material-(?:icons|symbols)")  # the word inside is drawn as a picture
FILLED_LATER = re.compile(r"text|label|title|name|caption|content|value|count|message", re.I)


class Page:
    """One file: its tree plus what the rules look up more than once."""

    def __init__(self, path, text, kind, tree):
        self.path, self.kind, self.nodes = path, kind, list(markup.walk(tree.nodes))
        self.lines = text.splitlines()
        self.document = kind == "html" and any(n.tag == "body" for n in self.nodes) and any(n.tag == "html" for n in self.nodes)
        self.scripts = any(n.tag == "script" for n in self.nodes)
        self.icons = imported(text, ICONS)
        self.images = imported(text, IMAGES)
        self.labelled = {n.static("for") for n in self.nodes if n.static("for")}
        self.any_dynamic_label = any("for" in n.attrs and n.static("for") is None for n in self.nodes)


def imported(text, packages):
    """The names that a file imports from packages such as an icon set."""
    names = set()
    for match in re.finditer(r"\bimport\s+(?:type\s+)?([^;\"']*?)\s+from\s+[\"']([^\"']+)[\"']", text):
        if packages.match(match.group(2)):
            names |= {part.split(" as ")[-1].strip() for part in re.sub(r"[{}]", ",", match.group(1)).split(",") if part.strip()}
    return names


def role(node):
    """The first valid role that is written, "" when there is none, None when it is decided at run time."""
    if "role" not in node.attrs:
        return ""
    value = node.static("role")
    return None if value is None else next((r for r in value.lower().split() if r in ROLES or r.startswith("doc-")), "")


def is_hidden(node):
    return node.static("aria-hidden") == "true"


def not_shown(node):
    """Never on screen: hidden attribute, inert, a hiding class, or display:none."""
    classes = node.static("class") or ""
    return "hidden" in node.attrs or "inert" in node.attrs or bool(HIDDEN_CLASS.search(classes) and not SHOWN_WIDE.search(classes)) \
        or bool(re.search(r"display\s*:\s*[\"']?none", node.attrs["style"].raw or "" if "style" in node.attrs else ""))


def is_icon(node, page):
    if node.tag in ("mat-icon", "fa-icon", "ng-icon", "svg-icon", "i-bs", "i-feather", "lucide-icon", "i-lucide", "i-tabler"):
        return True  # Angular: mat-icon hides its ligature text from screen readers by default
    return node.tag.split(".")[0] in page.icons or (not node.native and bool(re.match(r"(?:Icon\w*|\w+Icon|\w+Svg|Svg\w*|[a-z-]*-icon)$", node.tag)) and not node.children)


def may_have_name(attrs_node):
    """An attribute that names an element is written, even when its value is only known at run time."""
    for name in ("aria-label", "aria-labelledby", "title"):
        attr = attrs_node.attrs.get(name)
        if attr and (attr.value is None or attr.value.strip()):
            return True
    return False


def content(items, page, visible_only=False):
    """(text, certain): the text that names an element, and whether nothing in it depends on run time."""
    words, certain = [], True
    for item in items:
        if isinstance(item, Text):
            words.append(item.text)
        elif isinstance(item, Expr):
            if re.fullmatch(r"(?:[^\0]*\?\s*)?\(?\s*\0\s*\)?(?:\s*:\s*\(?\s*\0\s*\)?)?|[^\0|?:]*&&\s*\(?\s*\0\s*\)?", item.shape) and not re.search(r"\.map\b|=>", item.shape):
                inner = content(item.nodes, page, visible_only)
                words.append(inner[0])
                certain = certain and inner[1] and not visible_only
            else:
                certain = False
        elif is_hidden(item) or item.tag in ("script", "style", "noscript") or (visible_only and (
                item.tag in ("title", "desc") or  # of an svg: read aloud, not drawn
                LIGATURE.search(item.static("class") or "") or SCREEN_READER_CLASS.search(item.static("class") or "") or re.search("VisuallyHidden|ScreenReader", item.tag))):
            continue
        elif item.tag == "":
            inner = content(item.children, page, visible_only)
            words.append(inner[0])
            certain = certain and inner[1]
        elif not item.native:
            if not is_icon(item, page):
                certain = False
            elif not visible_only and (may_have_name(item) or item.spread):
                certain = False
        else:
            if not visible_only and (may_have_name(item) or item.spread):
                certain = False
            if "aria-hidden" in item.attrs and item.static("aria-hidden") is None or "class" in item.attrs and item.static("class") is None and visible_only:
                certain = False
            if item.tag in ("img", "input"):
                alt = item.attrs.get("alt") or item.attrs.get("value")
                if alt and not visible_only:
                    words.append(alt.value or "")
                    certain = certain and alt.value is not None
                continue
            if not item.children and ("id" in item.attrs or FILLED_LATER.search(item.static("class") or "")):
                certain = False  # <span class="submitText"></span>: a script writes into it
            if item.tag in ("iframe", "object", "video", "canvas", "textarea", "select") or any(k.lower() in ("dangerouslysetinnerhtml", "innerhtml", "textcontent") for k in item.attrs):
                certain = False
            inner = content(item.children, page, visible_only)
            words.append(inner[0])
            certain = certain and inner[1]
    return " ".join(" ".join(words).split()), certain


def focusable(node):
    """True, False, or None when it depends on run time."""
    if node.spread:
        return None
    tabindex = node.attrs.get("tabindex")
    if tabindex:
        if tabindex.value is None:
            return None
        if tabindex.value.lstrip("-").isdigit():
            return int(tabindex.value) >= 0
    if "disabled" in node.attrs:
        return False if node.static("disabled") is not None else None
    if node.tag in ("button", "select", "textarea", "summary", "iframe"):
        return True
    if node.tag == "input":
        return node.static("type") != "hidden" if "type" not in node.attrs or node.static("type") is not None else None
    if node.tag in ("a", "area"):
        return "href" in node.attrs
    return "contenteditable" in node.attrs and node.static("contenteditable") != "false"


def below(node):
    return markup.walk(node.children)
