#!/usr/bin/env python3
"""Finds accessibility mistakes that can be proven from the source: HTML, JSX, TSX, Vue, Svelte, Angular, and CSS.

    check_a11y.py [paths ...]           files or folders (default: the current folder)
    check_a11y.py --base main           only tags and rules that this branch added or changed

Stays quiet where a spread, a component, or a run-time value could supply what is missing. Tests and
stories are left out unless --include-tests is given. Standard library only, no network, runs nothing.
Exit codes: 0 = nothing blocking, 1 = HIGH finding (or MEDIUM with --strict), 2 = something could not be checked.
"""

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import apei_report
import css_rules
import markup
import structure_rules
from elements import (SCREEN_READER_CLASS, Page, below, content, focusable, is_hidden, is_icon, may_have_name, not_shown, role)
from markup import Expr, Node

KINDS = {".html": "html", ".htm": "html", ".jsx": "jsx", ".tsx": "jsx", ".js": "jsx", ".mjs": "jsx", ".vue": "vue", ".svelte": "svelte", ".ts": "angular"}
STYLES = {".css", ".scss", ".less", ".pcss"}
UNREAD = {".astro", ".erb", ".php", ".hbs", ".ejs", ".twig", ".liquid", ".pug", ".haml", ".slim", ".cshtml", ".razor", ".heex", ".mdx"}
TESTS = re.compile(r"(?:^|/)(?:__tests?__|__mocks__|tests?|specs?|e2e|cypress|fixtures?|testdata|[\w-]+[_-]tests?)/|[.\-](?:test|spec|stories|story|bench)\.[a-z]+$|\.min\.(?:js|css)$")

ARIA = set("""activedescendant atomic autocomplete braillelabel brailleroledescription busy checked colcount colindex colindextext
colspan controls current describedby description details disabled dropeffect errormessage expanded flowto grabbed haspopup hidden
invalid keyshortcuts label labelledby level live modal multiline multiselectable orientation owns placeholder posinset pressed
readonly relevant required roledescription rowcount rowindex rowindextext rowspan selected setsize sort valuemax valuemin
valuenow valuetext""".split())
TRUE_FALSE = {"true", "false"}
VALUES = {"aria-hidden": TRUE_FALSE | {"undefined"}, "aria-expanded": TRUE_FALSE | {"undefined"}, "aria-disabled": TRUE_FALSE, "aria-modal": TRUE_FALSE,
          "aria-required": TRUE_FALSE, "aria-readonly": TRUE_FALSE, "aria-busy": TRUE_FALSE, "aria-atomic": TRUE_FALSE,
          "aria-multiline": TRUE_FALSE, "aria-multiselectable": TRUE_FALSE, "aria-selected": TRUE_FALSE | {"undefined"},
          "aria-checked": TRUE_FALSE | {"mixed", "undefined"}, "aria-pressed": TRUE_FALSE | {"mixed", "undefined"},
          "aria-live": {"off", "polite", "assertive"}, "aria-sort": {"none", "ascending", "descending", "other"},
          "aria-orientation": {"horizontal", "vertical", "undefined"},
          "aria-haspopup": TRUE_FALSE | {"menu", "listbox", "tree", "grid", "dialog"}}
CONTROL_ROLES = {"button", "link", "checkbox", "radio", "switch", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "option",
                 "slider", "spinbutton", "textbox", "searchbox", "combobox", "treeitem", "gridcell"}
NAMED_BY_CONTENT = {"button", "link", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "option", "switch", "checkbox", "radio", "treeitem"}
BACKDROP = re.compile(r"backdrop|overlay|scrim|background[A-Z(]|outside|modal|\bclose|[a-z]Close|dismiss", re.I)
KEYS = {"keydown", "keyup", "keypress"}
FOCUS_CLASS = re.compile(r"focus|\bring\b|ring-|peer-|group-|data-\[|\[&")
STOPS = re.compile(r"\(?\s*(\w*)[^)]*\)?\s*=>\s*\{?\s*(?:\1\??\.(?:stopPropagation|stopImmediatePropagation|preventDefault)\(\)[;,]?\s*)+\}?")
FILLS_TEXT = {"translate", "transloco", "v-t"}  # directives of ngx-translate, Transloco, vue-i18n: they write the text into the element
FOCUS_STYLE = re.compile(r"box-shadow|border|background|text-decoration|color|filter|transform|opacity|@apply|@include|@extend|--")


# ---- rules. Each yields (severity, rule, line, end line, message, evidence).

def check_image(node, page):
    kind = "img" if node.tag == "img" or (node.tag == "input" and node.static("type") == "image") or (node.tag == "area" and "href" in node.attrs) or node.tag in page.images else ""
    if not kind or "alt" in node.attrs or node.spread or may_have_name(node) or role(node) in ("presentation", "none", None) or is_hidden(node) or not_shown(node):
        return
    if any(is_hidden(a) or not_shown(a) for a in markup.ancestors(node)):
        return
    yield "HIGH", "img-alt", node.line, node.end_line, \
        f"This <{node.tag}> has no alt attribute, so a screen reader reads the file name or nothing. Describe what the picture tells the reader, or write alt=\"\" when it is decoration.", ""


def only_stops(name, page):
    """True for the name of a function in this file that only keeps the click from the link or card around it."""
    if not re.fullmatch(r"\w+", name):
        return False
    made = re.search(rf"\b(?:const|let|var)\s+{name}\s*=\s*([^\n]*(?:\n[^\n]*){{0,3}})|\bfunction\s+{name}\s*(\([^\n]*(?:\n[^\n]*){{0,3}})", "\n".join(page.lines))
    if not made:
        return False
    code = made.group(1) or re.sub(r"\)[^{)]*\{", ") => {", made.group(2), count=1)
    whole = STOPS.match(code)
    return bool(whole) and bool(re.search(r"\}\s*$" if "{" in whole.group() else r"(?:;\s*|\n\s*)$", whole.group() + ("\n" if whole.end() == len(code) else "")))


FORWARDS = re.compile(r"(?:\(?\s*\w*\s*\)?\s*=>\s*)?(?:(props|this\.props|\$props)\s*\??\.\s*)?(on[cC]lick)\s*(?:(?:\?\.)?\(\s*\w*\s*\))?;?|(?:\(?\s*\w*\s*\)?\s*=>\s*)?(\$?emit)\(\s*['\"]click['\"][^)]*\);?")


def handed_in(handler, line, page):
    """True when the click only goes on to the `onClick` that the caller of this component gave, so what it does is not known here."""
    match = FORWARDS.fullmatch(handler)
    if not match:
        return False
    if match.group(1) or match.group(3):
        return True
    code, name, given = "\n".join(page.lines[:line]), match.group(2), False
    for found in re.finditer(rf"\b(?:const|let|var|function)\s+{name}\b|(?<=[{{,])\s*{name}\b(?!\s*:)", code):  # the last one before the element counts
        if found.group().lstrip().startswith(("const", "let", "var", "function")):
            given = False
            continue
        depth, at = 1, found.end()
        while at < len(code) and depth:
            depth += (code[at] in "{([") - (code[at] in "})]")
            at += 1
        after = code[at:at + 400]
        given = given or not depth and bool(re.match(r"\s*(?::|=\s*(?:(?:this\.)?props\b|\$props\(|defineProps)|(?:=\s*\{\}\s*)?(?:,\s*\w+\s*(?::[^)]*)?)?\)\s*(?::[^={]*)?(?:=>|\{))", after))
    return given


def check_click(node, page):
    if not node.native or "click" not in node.events or node.spread or is_hidden(node) or not_shown(node):
        return
    handler = node.events["click"] or ""
    if STOPS.fullmatch(handler.strip()) or only_stops(handler.strip(), page) or re.fullmatch(r"(?:\$event|event|e)\.(?:stopPropagation|preventDefault)\(\);?|undefined|null|(?:\(\w*\)|\w+)\s*=>\s*\{\s*\}|", handler.strip()):
        return
    if node.tag in ("button", "input", "select", "textarea", "option", "summary", "details", "label", "form", "dialog", "html", "body",
                    "video", "audio", "canvas", "iframe", "area", "embed", "object", "svg", "path", "g", "circle", "rect") or "contenteditable" in node.attrs:
        return
    wrapper = next(iter(markup.ancestors(node)), None)
    if wrapper is not None and not wrapper.native and any(k.lower() == "aschild" for k in wrapper.attrs):
        return  # <DropdownMenuItem asChild><div onClick>: Radix puts role, tabindex, and keys on this element
    if node.tag == "a":
        if "href" in node.attrs or "routerlink" in node.attrs or "tabindex" in node.attrs or role(node) is None:
            return
        yield "HIGH", "click-no-keyboard", node.line, node.end_line, \
            "An <a> without href cannot be reached with the keyboard, but it reacts to a click. Use <button type=\"button\"> for an action, or give it a real href.", ""
        return
    if "change" in node.events or "input" in node.events or any(k.lower() in ("dangerouslysetinnerhtml", "innerhtml") for k in node.attrs) \
            or any(isinstance(c, Expr) and c.raw.startswith("@html") for c in node.children):
        return  # listens to what bubbles up from the fields or links inside
    given = role(node)
    inside = list(below(node))
    has_key = bool(KEYS & set(node.events))
    if given is None or (given in ("presentation", "none") and "role" in node.attrs):
        return
    if any(isinstance(n, Node) and (n.tag in ("a", "button", "input", "select", "textarea") or not n.native and re.search(r"Button|Link|Trigger|Input|Checkbox|Switch", n.tag)) for n in inside):
        return  # a larger click target around a real control
    if not given:
        if has_key and "tabindex" in node.attrs:
            yield "MEDIUM", "click-no-role", node.line, node.end_line, \
                f"This <{node.tag}> works with mouse and keyboard but has no role, so a screen reader announces plain text. Use <button> if you can, else add the role that fits.", ""
            return
        text, _ = content(node.children, page)
        look = (node.attrs["class"].raw if "class" in node.attrs else "") + " " + handler
        if not node.children or (node.tag not in ("span", "i") and BACKDROP.search(look)) or any(n.static("role") in ("dialog", "alertdialog") or n.tag == "dialog" for n in inside):
            return  # usually a backdrop: a second way to close something
        small = len(inside) <= 6 and not any(n.tag == "slot" for n in inside) and not re.search(r"\bchildren\b|@render", " ".join(c.raw for c in node.children if isinstance(c, Expr)))
        passed_on = handed_in(handler.strip(), node.line, page)
        severity = "HIGH" if small and not passed_on and not has_key and "tabindex" not in node.attrs and node.tag in ("div", "span", "i", "p", "b", "em", "strong", "img") else "MEDIUM"
        yield severity, "click-no-keyboard", node.line, node.end_line, \
            f"This <{node.tag}> reacts to a click but not to the keyboard, and nothing tells a screen reader that it is a control. Use <button type=\"button\">; it brings focus, Enter, Space, and the role." \
            + (" The click comes from the caller: where every caller also has a button for the same action, say so with `apei-allow`." if passed_on else ""), text[:60]
    elif given in ("button", "link", "checkbox", "switch", "radio") and ("tabindex" not in node.attrs or not has_key):
        missing = " and ".join(x for x, gone in (("tabindex=\"0\"", "tabindex" not in node.attrs), ("a key handler for Enter and Space", not has_key)) if gone)
        yield "HIGH" if "tabindex" not in node.attrs else "MEDIUM", "click-no-keyboard", node.line, node.end_line, \
            f"role=\"{given}\" promises a control, but {missing} is missing. Use the native element instead of rebuilding it.", ""


def filled(node):
    """An attribute of this element writes its text. `translate="no"` is plain HTML and does not."""
    return any(k.lower() in ("dangerouslysetinnerhtml", "innerhtml", "textcontent") or k.lower() in FILLS_TEXT and a.value not in ("", "yes", "no") for k, a in node.attrs.items())


def check_name(node, page):
    given = role(node)
    if is_hidden(node) or not_shown(node) or any(is_hidden(a) or not_shown(a) for a in markup.ancestors(node)):
        return
    is_control = node.native and (node.tag == "button" or (node.tag == "a" and ("href" in node.attrs or "routerlink" in node.attrs)) or given in NAMED_BY_CONTENT)
    if is_control and given is not None and not node.spread and not may_have_name(node):
        if filled(node) or node.tag == "input":
            return
        wrapper = next(iter(markup.ancestors(node)), None)
        if wrapper is not None and re.search(r"tip|hint|pop", wrapper.tag, re.I) and any(re.search(r"label|title|tooltip|content|text", key, re.I) for key in wrapper.attrs):
            return  # <Tooltip title="Delete"> of MUI and others gives its text to the button as aria-label
        if node.tag == "button" and any(a.tag == "label" for a in markup.ancestors(node)) or node.static("id") in page.labelled and "id" in node.attrs:
            return
        text, certain = content(node.children, page)
        if certain and not text:
            if not node.children and (node.in_prop or (node.tag == "a" and page.kind != "html") or (node.static("tabindex") == "-1" and not node.events)):
                return  # filled by the component that receives it, or a placeholder
            what = "link" if node.tag == "a" or given == "link" else "control" if given and given != "button" else "button"
            yield "MEDIUM" if "is" in node.attrs else "HIGH", "control-name", node.line, node.end_line, \
                f"This {what} has no text and no label, so a screen reader announces only \"{what}\". Add visible text or an aria-label that says what it does.", ""
    elif node.tag in ("Button", "IconButton", "UiButton") and not node.spread and node.children:
        if may_have_name(node) or any(re.search(r"label|title|tooltip|name|text|aschild|as$|render|children", key, re.I) for key in node.attrs):
            return
        if any(re.search(r"label|title|tooltip|content", key, re.I) for a in markup.ancestors(node) if not a.native for key in a.attrs):
            return
        text, certain = content(node.children, page)
        if certain and not text:
            yield "MEDIUM", "control-name", node.line, node.end_line, \
                f"<{node.tag}> contains only an icon and gets no label here. Unless {node.tag} adds one itself, a screen reader announces only \"button\". Add aria-label or hidden text.", ""


def check_field(node, page):
    if node.tag not in ("input", "select", "textarea") or node.spread or "is" in node.attrs or is_hidden(node) or not_shown(node):
        return
    kind = node.attrs.get("type")
    if node.tag == "input" and kind and (kind.value is None or kind.value.lower() in ("hidden", "submit", "button", "reset", "image")):
        return
    if may_have_name(node) or role(node) in (None, "presentation", "none"):
        return
    around = list(markup.ancestors(node))
    if any(a.tag == "label" or is_hidden(a) or not_shown(a) for a in around) or any(not a.native and a.tag for a in around):
        return
    if "id" in node.attrs:
        if node.static("id") is None or node.static("id") in page.labelled or page.any_dynamic_label or not page.document:
            return
    elif not page.document and page.kind != "html":
        if not around or node.in_prop:
            return  # the label may be in the component that uses this one
    hint = node.attrs.get("placeholder")
    if hint and (hint.value is None or hint.value.strip()):
        yield "MEDIUM", "input-label", node.line, node.end_line, \
            f"The only label of this <{node.tag}> is its placeholder, which disappears as soon as someone types. Add a <label>, or an aria-label when the purpose is visible without one.", hint.value or ""
    else:
        yield "HIGH" if page.document else "MEDIUM", "input-label", node.line, node.end_line, \
            f"Nothing names this <{node.tag}>, so a screen reader cannot say what to enter. Connect a <label for=\"...\"> with its id, or wrap it in the label.", ""


def words_of(text):
    return re.sub(r"[^\w\s]", " ", text.casefold(), flags=re.UNICODE).split()


def check_label_in_name(node, page):
    label = node.static("aria-label")
    if not label or not label.strip() or node.spread:
        return
    control = node.native and (node.tag == "button" or node.tag == "a" and "href" in node.attrs or role(node) in NAMED_BY_CONTENT)
    if not control and node.tag not in ("Button", "Link", "NuxtLink", "RouterLink", "router-link", "a"):
        return
    text, certain = content(node.children, page, visible_only=True)
    shown, spoken = words_of(text), words_of(label)
    if not certain or sum(len(w) for w in shown) < 2 or not any(c.isalpha() for c in text) or len(text) > 60:
        return
    if f" {' '.join(shown)} " in f" {' '.join(spoken)} " or "".join(shown) in "".join(spoken):
        return
    yield "HIGH" if control else "MEDIUM", "label-in-name", node.line, node.end_line, \
        "The aria-label replaces the visible text and does not contain it, so someone who says the words on the screen to a voice control cannot press this. Remove the aria-label, or start it with the visible text.", \
        f"visible: {text} / aria-label: {label}"


def check_aria(node, page):
    if node.native:
        value = node.static("role")
        if value and value.strip() and role(node) == "":
            yield "HIGH", "aria-role", node.attrs["role"].line, node.end_line, \
                f"\"{value}\" is not an ARIA role, so browsers ignore it. Use a native element, or a role from the ARIA list.", ""
    for name, attr in node.attrs.items():
        wrong = ""
        if name.startswith("aria-") and name[5:] not in ARIA:
            wrong = f"{name} does not exist, so it does nothing."
        elif node.native and re.match(r"aria[A-Z]", attr.written) and page.kind == "jsx":
            wrong = f"{attr.written} on a DOM element does nothing; the attribute is written aria-{attr.written[4:].lower()}."
        if wrong:
            near = {"labeledby": "labelledby", "labeled-by": "labelledby", "labelled-by": "labelledby", "described-by": "describedby", "has-popup": "haspopup", "role": "roledescription"}.get(name[5:])
            yield "HIGH", "aria-attribute", attr.line, node.end_line, wrong + (f" You probably mean aria-{near}." if near and near != "roledescription" else " Check the spelling, or remove it."), ""
        elif node.native and name in VALUES and attr.value is not None and attr.value.strip().lower() not in VALUES[name] and (attr.value.strip() or page.kind == "jsx"):
            yield "MEDIUM", "aria-attribute", attr.line, node.end_line, \
                f"{name}=\"{attr.value}\" is not an allowed value ({', '.join(sorted(VALUES[name] - {'undefined'}))}), so browsers fall back to the default.", ""
    tabindex = node.static("tabindex")
    if node.native and tabindex and tabindex.strip().isdigit() and int(tabindex) > 0:
        yield "MEDIUM", "tabindex-positive", node.attrs["tabindex"].line, node.end_line, \
            f"tabindex=\"{tabindex}\" pulls this element to the front of the tab order of the whole page. Use 0 and put the element where it belongs in the source.", ""


def check_hidden_focus(node, page):
    if not is_hidden(node) or not node.native or not_shown(node):
        return
    if any(is_hidden(a) or not_shown(a) for a in markup.ancestors(node)):
        return
    if focusable(node):
        yield "HIGH", "hidden-focusable", node.line, node.end_line, \
            f"This <{node.tag}> has aria-hidden=\"true\" but can still get keyboard focus: the focus lands on something a screen reader says nothing about. Remove aria-hidden, or also take it out of the tab order.", ""
        return
    if role(node) in ("dialog", "alertdialog", "menu", "listbox", "tooltip") or re.search(r"modal|dialog|offcanvas|drawer|collapse|popup|dropdown|overlay", node.static("class") or "", re.I):
        return  # closed widgets are aria-hidden and hidden by CSS as well
    for child in below(node):
        if child.native and focusable(child) and not not_shown(child) and not any(not_shown(a) or not a.native for a in markup.ancestors(child) if a is not node and a in list(below(node))):
            yield "MEDIUM", "hidden-focusable", child.line, child.end_line, \
                f"This <{child.tag}> can get keyboard focus, but the element around it (line {node.line}) is aria-hidden. Use `inert` on the wrapper, or tabindex=\"-1\" here.", ""


def check_page(node, page):
    if node.tag == "html" and not node.spread:
        lang = node.attrs.get("lang")
        if not lang or lang.value == "":
            if not (page.kind == "html" and not page.document):
                yield "HIGH", "html-lang", node.line, node.end_line, \
                    "<html> has no lang attribute, so a screen reader reads the page with the pronunciation rules of the user's own language. Write the language of the content, such as lang=\"en\".", ""
        elif lang.value and not re.fullmatch(r"\s*[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{1,8})*\s*", lang.value) and not re.match(r"[%{]|i-|x-", lang.value):
            yield "MEDIUM", "html-lang", lang.line, node.end_line, f"lang=\"{lang.value}\" is not a language tag. Use a code such as en, tr, or pt-BR.", ""
    if node.tag == "meta" and (node.static("name") or "").lower() == "viewport":
        yield from viewport(node.static("content") or "", node.line, node.end_line)
    if node.tag in ("video", "audio") and "autoplay" in node.attrs and not node.spread and node.static("autoplay") != "false":
        dynamic = node.static("autoplay") is None
        muted = "muted" in node.attrs and node.static("muted") != "false"
        if node.tag == "audio" or not muted:
            if not dynamic:
                yield "MEDIUM", "autoplay", node.line, node.end_line, \
                    f"This <{node.tag}> starts with sound on its own, which talks over a screen reader; most browsers block it too. Let people start it, or add muted.", ""
        elif node.tag == "video" and "controls" not in node.attrs and not dynamic:
            yield "LOW", "autoplay", node.line, node.end_line, \
                "This video moves on its own and shows no way to stop it. If it runs longer than five seconds, add a pause button, and do not start it for people who ask for reduced motion.", ""


def viewport(value, line, end):
    scale = re.search(r"maximum-scale\s*=\s*([\d.]+)", value)
    if re.search(r"user-scalable\s*=\s*(?:no|0)\b", value) or (scale and float(scale.group(1).strip(".") or 9) < 2):
        yield "HIGH", "viewport-zoom", line, end, \
            "This viewport stops people from enlarging the page. Remove user-scalable=no and maximum-scale. To stop iOS from zooming into a field, give inputs a font size of at least 16px.", value


def check_headings(page):
    """Only for whole documents; a component cannot know its place in the page."""
    if not page.document:
        return
    last = 0
    for node in page.nodes:
        level = int(node.tag[1]) if re.fullmatch(r"h[1-6]", node.tag) else 0
        if not level or not_shown(node) or is_hidden(node) or any(a.tag == "dialog" or not_shown(a) for a in markup.ancestors(node)):
            continue
        if last and level > last + 1:
            yield "LOW", "heading-jump", node.line, node.end_line, \
                f"The headings go from h{last} to h{level}. People who move from heading to heading look for the missing level. Choose the level by structure and the size with CSS.", ""
        last = level


def check_class_focus(node, page):
    classes = node.static("class")
    style = node.attrs.get("style")
    if not node.native or not (node.tag in ("button", "a", "input", "textarea", "select", "summary") or node.static("tabindex") == "0") or node.spread:
        return
    if node.tag == "textarea" or (node.tag == "input" and node.static("type") not in ("checkbox", "radio", "range", "color", "file", "button", "submit", "reset", "image")):
        return  # the text cursor shows the focus (Understanding 2.4.7)
    outline = re.search(r"(?:^|\s)((?:focus(?:-visible)?:)?!?outline-(?:none|hidden|0))!?(?=\s|$)", classes or "")
    if outline and not FOCUS_CLASS.search((classes or "").replace(outline.group(1), "")) and "caret" not in classes and not_shown(node) is False:
        if node.tag == "input" and any("focus" in (a.static("class") or "focus") for a in list(markup.ancestors(node))[:3] if "class" in a.attrs):
            return
        yield "MEDIUM", "focus-outline", node.line, node.end_line, \
            f"`{outline.group(1)}` removes the focus ring and no focus style replaces it, so keyboard users cannot see where they are. Add focus-visible:outline-2 or a focus-visible:ring.", ""
    elif style and style.raw and re.search(r"\boutline\s*:\s*[\"']?(?:none|0)\b", style.raw) and not FOCUS_CLASS.search(classes or ("focus" if "class" in node.attrs else "")):
        yield "MEDIUM", "focus-outline", node.line, node.end_line, \
            "The inline style removes the focus ring, and an inline style cannot react to focus. Move it to CSS with a :focus-visible style.", ""


def check_styles(css, first):
    """outline: none without another focus style in the same stylesheet."""
    rules = css_rules.parse(css)
    visible = []
    for rule in rules:
        focus = [s for s in rule.selectors if ":focus" in s]
        if focus and any((FOCUS_STYLE.match(name) or name.startswith("outline")) and not removes(name, value) for name, value, _ in rule.declarations):
            visible += [base_of(s) for s in focus]
    everywhere = any(v in ("", "*") for v in visible) or {"a", "button"} <= set(visible)  # a reset for all, and a ring for the controls by name
    for rule in rules:
        cut = next((d for d in rule.declarations if removes(d[0], d[1])), None)
        if not cut or any("print" in c or "keyframes" in c for c in rule.context):
            continue
        styled = any(FOCUS_STYLE.match(name) and not re.fullmatch(r"0|none|transparent|inherit", value) for name, value, _ in rule.declarations)
        blocks = [s for s in rule.selectors if strips_focus(s, styled)]
        blocks = [s for s in blocks if not everywhere and not any(related(base_of(s), v) for v in visible)]
        if blocks:
            broad = any(base_of(s) in ("", "*") for s in blocks)
            yield "HIGH" if broad else "MEDIUM", "focus-outline", first + cut[2] - 1, first + cut[2] - 1, \
                ("This removes the focus ring from every element" if broad else f"This removes the focus ring from {blocks[0][:60]}") \
                + ", and no :focus-visible style in this file replaces it. Keyboard users lose their place. Add `:focus-visible { outline: 2px solid ... }`.", ""


def removes(name, value):
    return name in ("outline", "outline-style", "outline-width") and bool(re.fullmatch(r"(?:0(?:px)?|none)(?:\s+none|\s+0)?(?:\s*!important)?", value.strip()))


def base_of(selector):
    """The selector without its focus part: `a.x:focus-visible` gives `a.x`."""
    return re.sub(r":focus(?:-visible|-within)?|::?-moz-focus[\w-]*|:not\([^)]*\)|:where\(|:is\(|\)", "", selector).strip()


def strips_focus(selector, styled):
    if ":not(:focus-visible)" in selector or re.search(r"tabindex=.?-1|:focus-within|\bmain\b|dialog|::", selector) or styled:
        return False
    last = re.split(r"[\s>+~]+", selector.strip())[-1]
    if ":focus" in last:
        return not re.match(r"(?:h[1-6]|section|article|body|html|div|input|textarea)\b", last)  # in a text field the cursor shows the focus
    return bool(re.match(r"(?:\*|a|button|select|summary)(?=$|[:\[])", last)) and ":disabled" not in last


def related(blocked, styled):
    """The styled selector reaches the elements that the blocked one names."""
    last, other = (re.split(r"[\s>+~]+", s)[-1] if s else "*" for s in (blocked, styled))
    return other in ("*", last) or (last != "*" and (last.startswith(other) or other.startswith(last)))


def language_is_set_by_code(folder, names):
    """True when a script writes the language onto <html> at run time."""
    pattern = re.compile(r"documentElement\.(?:lang\b|setAttribute\(\s*[\"']lang)|querySelector\(\s*[\"']html[\"']\s*\)[^\n]{0,40}lang|htmlAttrs|transformPageChunk")
    for name in names:
        if name.endswith((".js", ".ts", ".tsx", ".jsx", ".vue", ".svelte", ".mjs")) and not TESTS.search(name):
            text = apei_report.read_text(folder / name, 1_000_000)
            if text and pattern.search(text):
                return True
    return False


NODE_RULES = (check_image, check_click, check_name, check_field, check_label_in_name, check_aria, check_hidden_focus, check_page, check_class_focus, *structure_rules.NODE_RULES)
PAGE_RULES = (check_headings, *structure_rules.PAGE_RULES)
PICTURE_LIBRARY = re.compile(r"""\bfrom\s+["'](?:next/og|next/server["'][^\n]*ImageResponse|@vercel/og|satori|workers-og|@cloudflare/pages-plugin-vercel-og)|\bImageResponse\b[^;]*\bfrom\s+["']next/server""")
ANGULAR = re.compile(r"""\*ng[A-Z]\w+=|\s\[[\w.-]+\]="|\s\(\w+(?:\.\w+)*\)="|<ng-(?:container|template|content)|@(?:if|for|switch|defer)\s*\([^\n]*\)\s*\{""")


def angular_template(text):
    """The inline template of an Angular component in a .ts file at its own line, or ""."""
    match = re.search(r"@Component\s*\(\s*\{(?:(?!@Component).)*?\btemplate\s*:\s*`((?:[^`\\]|\\.)*)`", text, re.S)
    return "\n" * text.count("\n", 0, match.start(1)) + match.group(1) if match else ""


def check_markup(path, text, kind, report, emit):
    if kind == "jsx" and PICTURE_LIBRARY.search(text):
        return False  # this JSX becomes a PNG; alt and roles have no effect there
    if kind == "html" and ANGULAR.search(text) and not re.search(r"<html\b", text, re.I):
        kind = "angular"
    tree = markup.read(text, kind)
    for line, problem in tree.problems:
        report.skip(f"{path}:{line}", problem)
    page = Page(path, text, kind, tree)
    if not page.nodes and kind == "jsx":
        return False
    for node in page.nodes:
        for rule in NODE_RULES:
            for finding in rule(node, page):
                emit(page.lines, *finding)
    for rule in PAGE_RULES:
        for finding in rule(page):
            emit(page.lines, *finding)
    for css, first in tree.styles:
        for finding in check_styles(css, first):
            emit(page.lines, *finding)
    match = re.search(r"export\s+const\s+viewport\b[^=\n]*=\s*(\{[^}]*\})", text) if kind == "jsx" else None
    if match:
        value = " ".join(re.sub(r"[A-Z]", lambda c: "-" + c.group().lower(), re.sub(r"//[^\n]*", "", match.group(1))).split()).replace(": ", "=").replace("=false", "=no")
        line = text.count("\n", 0, match.start()) + 1
        for finding in viewport(value, line, line + match.group().count("\n")):
            emit(page.lines, *finding)
    return True


def main():
    parser = argparse.ArgumentParser(description="Finds accessibility mistakes that can be proven from HTML, JSX, TSX, Vue, Svelte, Angular, and CSS source.")
    parser.add_argument("paths", nargs="*", default=["."], help="files or folders (default: the current folder)")
    parser.add_argument("--base", metavar="REF", help="only report tags and rules on lines added since the merge base with REF")
    parser.add_argument("--include-tests", action="store_true", help="also read tests, stories, and fixtures")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("a11y-check")
    unread = {}
    for given in args.paths:
        root = Path(given)
        if not root.exists():
            report.skip(given, "does not exist")
            continue
        folder = root if root.is_dir() else root.parent
        names = apei_report.walk(root, args.exclude) if root.is_dir() else [root.name]
        added = apei_report.added_lines(folder, args.base) if args.base else None
        language_by_code = None
        if args.base and added is None:
            report.skip(given, f"git cannot compare with {args.base}")
            continue
        for name in names:
            suffix = Path(name).suffix.lower()
            if suffix in UNREAD:
                unread[suffix] = unread.get(suffix, 0) + 1
            if suffix not in KINDS and suffix not in STYLES or (root.is_dir() and not args.include_tests and TESTS.search(name)):
                continue
            if added is not None and name not in added:
                continue
            path = folder / name
            shown = name if given == "." else path.as_posix()
            text = apei_report.read_text(path, 3_000_000)
            if text is None:
                report.skip(shown, "not readable as text, or larger than 3 MB")
                continue
            if suffix == ".ts":
                text = angular_template(text) if "@Component" in text else ""
                if not text:
                    continue
            if suffix in (".js", ".mjs") and not re.search(r"</[A-Za-z>]|/>", text):
                continue

            def emit(lines, severity, rule, line, end, message, evidence="", name=name, shown=shown):
                nonlocal language_by_code
                if rule == "html-lang" and severity == "HIGH" and root.is_dir():
                    if language_by_code is None:
                        language_by_code = language_is_set_by_code(folder, names)
                    if language_by_code:
                        return
                if added is None or any(number in added[name] for number in range(line, end + 1)):
                    report.add(severity, rule, shown, line, message, evidence, lines)
            try:
                if suffix in STYLES:
                    lines = text.splitlines()
                    for finding in check_styles(text, 1):
                        emit(lines, *finding)
                    report.checked += 1
                else:
                    report.checked += check_markup(shown, text, KINDS[suffix], report, emit)
            except markup.MarkupError as error:
                if suffix not in (".js", ".mjs"):
                    report.skip(shown, f"could not be read as {suffix[1:]}: {error}")
            except RecursionError:
                report.skip(shown, "nested too deeply")
    if unread:
        report.note("Not read: " + ", ".join(f"{count} {suffix}" for suffix, count in sorted(unread.items())) + " (no reader for these templates; check the pages they produce)")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
