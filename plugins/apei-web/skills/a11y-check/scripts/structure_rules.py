"""Rules about how elements belong together: labels and their fields, tables, lists, links and the sentence
around them, controls inside controls, roles and the state they need, sign-in fields, and the page as a whole.

Each rule yields (severity, rule, line, end line, message, evidence), as in check_a11y.py. Standard library only.
"""

import re

import markup
from elements import below, content, is_hidden, may_have_name, not_shown, role
from markup import Expr, Node, Text

FIELDS = {"input", "select", "textarea"}
NOT_LABELABLE = {"div", "span", "p", "ul", "ol", "li", "table", "form", "fieldset", "section", "article", "a", "img", "h1", "h2", "h3", "h4", "h5", "h6", "label", "td", "iframe", "svg"}
WRAPPERS = {"", "Fragment", "React.Fragment", "template", "ng-container", "Transition", "TransitionGroup"}
LINKS = {"Link", "NextLink", "NavLink", "NuxtLink", "RouterLink", "router-link", "nuxt-link", "NuxtLinkLocale"}
FILE_NAME = re.compile(r"[\w ()%.-]+\.(?:png|jpe?g|gif|svg|webp|avif|bmp|ico)|(?:IMG|DSC|DSCN|DCIM|PXL|Screenshot)[_ -]?\d[\w-]*", re.I)
NO_ALT = {"image", "img", "photo", "picture", "image description", "alt", "alt text", "alttext", "image alt", "description", "placeholder", "untitled", "null", "undefined", "todo"}
# Words that name no destination: English, Turkish, German, French, Spanish, Portuguese, Italian.
POINTERS = {"click here", "here", "this link", "tıklayın", "tıklayınız", "buraya tıklayın", "buraya tıklayınız", "buradan", "hier", "hier klicken", "ici", "cliquez ici",
            "aquí", "haga clic aquí", "haz clic aquí", "aqui", "clique aqui", "qui", "clicca qui"}
MORE = {"read more", "learn more", "more info", "more information", "see more", "view more", "find out more", "continue reading", "devamı", "devamını oku", "daha fazla", "daha fazla bilgi",
        "mehr", "mehr erfahren", "mehr lesen", "weiterlesen", "en savoir plus", "lire la suite", "leer más", "más información", "ver más", "saiba mais", "leia mais", "scopri di più", "leggi tutto"}
# https://html.spec.whatwg.org/multipage/form-control-infrastructure.html#autofill
PURPOSES = set("""name honorific-prefix given-name additional-name family-name honorific-suffix nickname username new-password current-password
one-time-code organization-title organization street-address address-line1 address-line2 address-line3 address-level4 address-level3
address-level2 address-level1 country country-name postal-code cc-name cc-given-name cc-additional-name cc-family-name cc-number cc-exp
cc-exp-month cc-exp-year cc-csc cc-type transaction-currency transaction-amount language bday bday-day bday-month bday-year sex url photo
tel tel-country-code tel-national tel-area-code tel-local tel-local-prefix tel-local-suffix tel-extension email impp on off""".split())
PURPOSE_EXTRAS = {"shipping", "billing", "home", "work", "mobile", "fax", "pager", "webauthn"}
STATE_OF = {"checkbox": "aria-checked", "switch": "aria-checked", "radio": "aria-checked", "menuitemcheckbox": "aria-checked", "menuitemradio": "aria-checked",
            "slider": "aria-valuenow", "scrollbar": "aria-valuenow", "meter": "aria-valuenow", "combobox": "aria-expanded", "heading": "aria-level"}
MAIL = re.compile(r"(?:^|[/_.-])(?:e?mails?|newsletters?|mjml|mailers?)(?:[/_.-]|$)", re.I)


def direct(node):
    """The elements right below, through conditions, loops, and wrappers that leave no element behind."""
    queue = list(reversed(node.children))
    while queue:
        item = queue.pop()
        if isinstance(item, Expr):
            queue += reversed(item.nodes)
        elif isinstance(item, Node):
            if item.tag in WRAPPERS:
                queue += reversed(item.children)
            else:
                yield item


def is_mail(page):
    return bool(MAIL.search(page.path)) or any("xmlns:v" in n.attrs or "xmlns:o" in n.attrs for n in page.nodes[:3])


def out_of_view(node):
    return is_hidden(node) or not_shown(node) or any(is_hidden(a) or not_shown(a) for a in markup.ancestors(node))


# ---- labels, ids

def check_labels(page):
    """A label whose `for` names nothing in this file, or something that cannot have a label."""
    by_id, open_ids = {}, any(n.spread or "id" in n.attrs and n.static("id") is None for n in page.nodes if n.native)
    for node in page.nodes:
        for name in ("id", "inputId", "input-id", "inputid"):
            if node.static(name):
                by_id.setdefault(node.static(name), node)
    for node in page.nodes:
        wanted = node.static("for")
        if node.tag != "label" or not wanted or node.spread or out_of_view(node):
            continue
        target = by_id.get(wanted)
        if target is not None:
            if target.tag in NOT_LABELABLE and "contenteditable" not in target.attrs or target.tag == "input" and target.static("type") == "hidden":
                yield "MEDIUM", "label-target", node.line, node.end_line, \
                    f"This label points to <{target.tag} id=\"{wanted}\">, which cannot have a label, so the text names nothing and a click on it does nothing. Point it at the field, or use aria-labelledby on the widget.", ""
            continue
        if any(n.tag in FIELDS or not n.native and n.tag for n in below(node)):
            continue  # it wraps something; `for` is then wrong but may still find its field elsewhere
        nameless = nearest_field(node)
        if nameless is not None:
            yield "HIGH", "label-target", node.line, node.end_line, \
                f"This label points to id \"{wanted}\", which does not exist here, and the <{nameless.tag}> next to it (line {nameless.line}) has " \
                + (f"the id \"{nameless.static('id')}\"" if nameless.static("id") else "no id") + ". So the field has no name for a screen reader. Make both the same.", ""
        elif page.document and not open_ids and not page.scripts:
            yield "MEDIUM", "label-target", node.line, node.end_line, f"This label points to id \"{wanted}\", which does not exist on the page, so it names nothing.", ""


def nearest_field(label):
    """The one native field beside a label that no other label names, or None."""
    around = next(iter(markup.ancestors(label)), None)
    for _ in range(2):  # the element around the label, and the one around that
        if around is None or not around.native or around.tag in ("form", "body", "table", "fieldset", "main"):
            return None
        inside = list(below(around))
        if any(not n.native and n.tag not in WRAPPERS and not re.search(r"Icon$|icon$", n.tag) for n in inside) or sum(n.tag == "label" for n in inside) > 1:
            return None
        fields = [n for n in inside if n.tag in FIELDS and n.static("type") not in ("hidden", "submit", "button", "reset", "image")]
        if len(fields) > 1:
            return None
        if fields:
            field = fields[0]
            settled = field.spread or may_have_name(field) or "id" in field.attrs and field.static("id") is None or any(a.tag == "label" for a in markup.ancestors(field))
            return None if settled else field
        around = next(iter(markup.ancestors(around)), None)
    return None


def check_references(page):
    """aria-labelledby and aria-describedby that point to nothing, on a page that is complete as it stands."""
    if not page.document or page.scripts:
        return
    ids = {n.static("id") for n in page.nodes}
    if any("id" in n.attrs and n.static("id") is None for n in page.nodes):
        return
    for node in page.nodes:
        for name in ("aria-labelledby", "aria-describedby"):
            gone = [word for word in (node.static(name) or "").split() if word not in ids]
            if gone:
                yield "MEDIUM", "aria-reference", node.attrs[name].line, node.end_line, \
                    f"{name} points to id \"{gone[0]}\", which is not on this page, so " + ("the element has no name." if name == "aria-labelledby" else "the hint is never read."), ""


# ---- tables and lists

def check_table(node, page):
    if node.tag != "table" or node.spread or "role" in node.attrs or out_of_view(node) or is_mail(page):
        return
    inside = list(below(node))
    if any(k in n.attrs for n in (node, *inside) if n.tag in ("table", "tr", "td") for k in ("cellpadding", "cellspacing", "bgcolor", "valign", "align", "scope", "headers")):
        return  # old layout markup, or headers given in another way
    if any(n.tag in ("th", "table", "pre", "code") or n.static("role") in ("columnheader", "rowheader") for n in inside):
        return
    if any("role" in n.attrs and n.static("role") is None or "innerhtml" in {k.lower() for k in n.attrs} or "dangerouslysetinnerhtml" in {k.lower() for k in n.attrs} for n in inside):
        return
    rows = [n for n in inside if n.tag == "tr"]
    cells = [[c for c in direct(row)] for row in rows]
    if any(not c.native or c.tag == "slot" for row in cells for c in row) or any(not n.native and n.tag not in WRAPPERS and not any(a.tag == "td" for a in markup.ancestors(n)) for n in inside):
        return  # a component can bring the header cells
    wide = [row for row in cells if sum(c.tag == "td" for c in row) > 1]
    repeated = any(isinstance(row.parent, Expr) and re.search(r"\.map\b|=>", row.parent.shape) or any(k in row.attrs for k in ("v-for", "*ngfor")) for row in rows)
    if not wide or len(rows) < 2 and not repeated:
        return
    if len(wide[0]) < 3 and any(n.tag in FIELDS for n in inside):
        return  # a form laid out in two columns
    head = next((n for n in inside if n.tag == "thead" and any(c.tag == "td" for c in below(n))), None)
    if head is not None and content(head.children, page)[0]:
        yield "HIGH", "table-header", head.line, head.end_line, \
            "The cells in this <thead> are <td>, so they are not headers, and a screen reader reads each value without saying which column it is in. Write <th scope=\"col\">.", ""
    else:
        yield "MEDIUM", "table-header", node.line, node.end_line, \
            "This table has no header cell, so a screen reader reads values without saying what they are. Write <th scope=\"col\"> in the first row, or <th scope=\"row\"> for the first cell of each row. "\
            "If the table only arranges things on the page, add role=\"presentation\".", ""


def check_list(node, page):
    if node.tag in ("ul", "ol") and role(node) in ("", "list") and not is_mail(page):
        wrong = next((c for c in direct(node) if c.native and c.tag not in ("li", "script", "style", "slot")), None)
        if wrong is not None:
            yield "MEDIUM", "list-structure", wrong.line, wrong.end_line, \
                f"<{wrong.tag}> stands directly in a <{node.tag}> (line {node.line}). Only <li> may, or a screen reader counts the items wrongly. Put it into an <li>.", ""
    elif node.tag == "li" and "role" not in node.attrs and isinstance(node.parent, Node) and node.parent.native and node.parent.tag not in ("ul", "ol", "menu") and "role" not in node.parent.attrs:
        first = next((c for c in node.parent.children if isinstance(c, Node) and c.tag == "li"), None)
        if first is node:
            yield "MEDIUM", "list-structure", node.line, node.end_line, f"This <li> stands in a <{node.parent.tag}>, not in a list, so it is read as plain text. Use <ul> or <ol> around the items.", ""
    elif node.tag == "dl" and "role" not in node.attrs:
        wrong = next((c for c in direct(node) if c.native and c.tag not in ("dt", "dd", "div", "script", "style", "slot")), None)
        if wrong is not None:
            yield "MEDIUM", "list-structure", wrong.line, wrong.end_line, f"<{wrong.tag}> stands directly in a <dl> (line {node.line}). Only <dt>, <dd>, and a <div> around such a pair may.", ""
        elif all(c.tag == "dd" for c in direct(node)) and any(True for _ in direct(node)):
            yield "MEDIUM", "list-structure", node.line, node.end_line, "This <dl> has descriptions (<dd>) and no term (<dt>), so nothing says what they describe. Use <ul>, or name the group in a <dt>.", ""


# ---- links and controls

def is_link(node):
    return node.tag == "a" and any(k in node.attrs for k in ("href", "routerlink")) or node.tag in LINKS


def check_link_text(node, page):
    if not is_link(node) or node.spread or out_of_view(node) or may_have_name(node) or "aria-describedby" in node.attrs:
        return
    text, certain = content(node.children, page)
    plain = " ".join(re.sub(r"[^\w\s]", " ", text.casefold().replace("i̇", "i")).split())
    if not certain or plain not in POINTERS | MORE:
        return
    block = next((a for a in markup.ancestors(node) if a.tag in ("p", "li", "td", "th", "dd", "dt", "figcaption", "blockquote", "label")), None)
    around = block if block is not None else next(iter(markup.ancestors(node)), None)
    if around is None:
        return  # the sentence may be in the component that uses this one
    if block is None:
        rest = [c for c in around.children if isinstance(c, (Text, Expr)) and not (isinstance(c, Expr) and c.nodes)] + [c for c in around.children if isinstance(c, Node) and c.tag in ("span", "b", "strong", "em")]
        words, known = content(rest, page)
    else:
        words, known = content(block.children, page)
        words = words.replace(text, "", 1)
    if not known or len(re.findall(r"\w+", words)) > 1:
        if plain in POINTERS:
            yield "LOW", "link-text", node.line, node.end_line, \
                f"\"{text}\" says nothing in the list of links that a screen reader offers. The sentence around it helps, so this is not a WCAG A failure; it reads better when the link is the name of the target.", ""
        return
    if block is not None and block.tag in ("td", "th", "dt", "label"):
        return
    yield "MEDIUM", "link-text", node.line, node.end_line, \
        f"\"{text}\" stands alone: no text in the same sentence, paragraph, or list item says where the link goes. A heading above does not count. Name the target in the link, visibly or with hidden text after it.", ""


def check_nested(node, page):
    """A control inside a control: browsers and screen readers handle only one of them."""
    outer = "a" if node.tag == "a" and "href" in node.attrs else "button" if node.tag == "button" else ""
    given = "" if outer or not node.native else role(node) or ""
    if given in ("button", "link", "tab", "checkbox", "switch", "radio", "option", "menuitem", "menuitemcheckbox", "menuitemradio"):
        inner = next((c for c in below(node) if c.native and not not_shown(c) and c.static("tabindex") != "-1" and (c.tag in ("button", "select", "textarea") or c.tag == "a" and "href" in c.attrs)), None)
        if inner is not None:
            yield "MEDIUM", "nested-control", node.line, node.end_line, \
                f"role=\"{given}\" stands around a <{inner.tag}> (line {inner.line}). A screen reader reads everything in a {given} as one name, so the inner control disappears for it. Put the role on the inner element, or move the control out.", ""
        return
    opens = [k.lower() for k in node.attrs]
    if not outer and (node.tag not in LINKS | {"Button"} or node.spread or any(k in ("aschild", "as", "component", "legacybehavior", "custom", "render") or k == "href" and node.tag == "Button" for k in opens)):
        return
    for child in below(node):
        native = child.native and (child.tag in ("button", "select", "textarea") or child.tag == "a" and "href" in child.attrs or child.tag == "input" and child.static("type") != "hidden")
        named = child.tag in LINKS or child.tag == "Button" and not any(k.lower() in ("aschild", "as", "component", "render") for k in child.attrs)
        if not (native or named) or not_shown(child):
            continue
        if outer and native:
            yield "HIGH", "nested-control", node.line, node.end_line, \
                f"This <{node.tag}> contains a <{child.tag}> (line {child.line}). HTML forbids that: a screen reader announces one of the two, and a key press can trigger both. Keep one, and style it to look like the other.", ""
        else:
            yield "MEDIUM", "nested-control", node.line, node.end_line, \
                f"<{node.tag}> contains <{child.tag}> (line {child.line}). If they render a link and a button, one sits inside the other, which gives two Tab stops and an unclear role. Render one element, with `asChild` or `as` where the library has it.", ""
        return


def check_role_state(node, page):
    given = role(node)
    state = STATE_OF.get(given or "")
    if not state or not node.native or node.spread or state in node.attrs or out_of_view(node):
        return
    if node.tag in ("input", "meter", "select", "progress") or re.fullmatch(r"h[1-6]", node.tag):
        return  # the element has the state itself
    sure = state == "aria-checked"
    yield "HIGH" if sure else "MEDIUM", "role-state", node.line, node.end_line, \
        f"role=\"{given}\" needs {state}. Without it a screen reader " + ("never says whether it is on or off. Use <input type=\"checkbox\"> or \"radio\", or keep aria-checked in step with the state." if sure else "gives a wrong or empty value. Use the native element, or set it."), ""


def check_sign_in(node, page):
    """Fields about the user: a purpose that browsers understand (1.3.5) and passwords that can be pasted (3.3.8)."""
    if node.tag not in FIELDS:
        return
    given = node.static("autocomplete")
    words = (given or "").lower().split()
    if words and not any(re.search(r"[{}%$<]", w) for w in words):
        unknown = [w for w in words if w not in PURPOSES | PURPOSE_EXTRAS and not w.startswith("section-")]
        if unknown and re.search(r"name|mail|phone|tel|address|zip|post|city|country|user|pass|otp|code|birth", unknown[0]):
            yield "MEDIUM", "autocomplete", node.attrs["autocomplete"].line, node.end_line, \
                f"autocomplete=\"{given}\" is not a value that HTML knows, so browsers ignore it and cannot fill the field for people who find typing hard. Look up the right word, such as given-name, email, tel, or postal-code.", ""
    secret = node.static("type") == "password" or any(w in ("current-password", "new-password", "one-time-code") for w in words)
    handler = (node.events.get("paste") or "").strip()
    if secret and ("paste.prevent" in node.events and not handler or re.fullmatch(r"(?:return false;?|(?:e|ev|event|\$event)\.preventDefault\(\);?(?:\s*return false;?)?|\(?\s*(\w+)[^)]*\)?\s*=>\s*\{?\s*\1\.preventDefault\(\);?\s*\}?)", handler)):
        yield "HIGH", "paste-blocked", node.line, node.end_line, \
            "This field refuses pasted text, so a password manager or a copied code does not work and people have to remember and type it. Remove the paste handler.", ""


# ---- text alternatives

def check_text_alternative(node, page):
    alt = node.static("alt")
    if alt and alt.strip() and (node.tag == "img" or node.tag in page.images):
        if FILE_NAME.fullmatch(alt.strip()) or alt.strip().lower() in NO_ALT:
            yield "MEDIUM", "alt-text", node.attrs["alt"].line, node.end_line, "This alt text is a file name or a placeholder, which a screen reader reads aloud. Say what the picture shows, or write alt=\"\" when it is decoration.", alt
    if node.native and node.tag != "img" and role(node) in ("img", "image") and not node.spread and not may_have_name(node) and not out_of_view(node):
        text, certain = content(node.children, page)
        if certain and not text and not any(n.tag == "title" for n in below(node)):
            yield "HIGH", "img-alt", node.line, node.end_line, f"role=\"img\" makes this <{node.tag}> a picture, but it has no name. Add aria-label with what it shows, or aria-hidden=\"true\" in place of the role when it is decoration.", ""
    if node.tag == "iframe" and not any(a.tag == "noscript" for a in markup.ancestors(node)) and not node.spread and not may_have_name(node) and not out_of_view(node) and node.static("tabindex") != "-1" and not any(node.static(k) in ("0", "1") for k in ("width", "height")):
        yield "MEDIUM", "frame-title", node.line, node.end_line, "This <iframe> has no title, so a screen reader announces a frame and not what is in it. Add title=\"...\" that names the content.", node.static("src") or ""
    if node.tag == "video" and not node.spread and "muted" not in node.attrs and "controls" in node.attrs and node.static("controls") != "false" and not out_of_view(node):
        if not any(n.tag == "track" or not n.native for n in below(node)) and not any(isinstance(c, Expr) for c in node.children):
            yield "LOW", "captions", node.line, node.end_line, "This video has no <track kind=\"captions\">. If someone speaks in it, people who cannot hear it get nothing. Leave it out only when the captions are in the picture or there is no speech.", ""


# ---- the page

def check_moving(node, page):
    if node.tag in ("marquee", "blink"):
        yield "HIGH", "moving-text", node.line, node.end_line, f"<{node.tag}> moves text that nobody can stop. Show the text still, or offer a pause button.", ""
    if node.tag == "meta" and (node.static("http-equiv") or "").lower() == "refresh":
        wait = re.match(r"\s*(\d+)", node.static("content") or "")
        if wait and 0 < int(wait.group(1)) < 72000:
            yield "MEDIUM", "timed-refresh", node.line, node.end_line, \
                f"The page reloads or moves on after {wait.group(1)} seconds, in the middle of whatever someone is reading or typing. Redirect on the server (or with 0 seconds), or let people start the reload.", ""
    if node.tag == "select" and re.search(r"\bsubmit\(\)|\blocation(?:\.href)?\s*=|location\.(?:assign|replace)\(", node.events.get("change") or ""):
        yield "MEDIUM", "change-navigates", node.line, node.end_line, \
            "Choosing an option leaves the page at once. With the arrow keys the first step already does that. Add a button that applies the choice, or say it next to the field.", ""
    if re.fullmatch(r"h[1-6]", node.tag) and not node.spread and not may_have_name(node) and not out_of_view(node) and not node.in_prop and "id" not in node.attrs and "ref" not in node.attrs \
            and not (page.kind == "html" and "class" in node.attrs):  # in plain HTML a script may fill it
        text, certain = content(node.children, page)
        if certain and not text and not any(n.tag in ("svg", "img", "slot") for n in below(node)) and not any(k.lower() in ("dangerouslysetinnerhtml", "innerhtml", "textcontent", "v-t") for k in node.attrs):
            yield "MEDIUM", "empty-heading", node.line, node.end_line, f"This <{node.tag}> is empty. A screen reader lists it as a heading without a name. Remove it, or use CSS for the space.", ""


def check_document(page):
    """2.4.2: a complete page needs a title."""
    if not page.document or is_mail(page):
        return
    head = next((n for n in page.nodes if n.tag == "head"), None)
    if head is None or any(isinstance(c, Expr) for c in head.children) or any(n.tag == "meta" and "http-equiv" in n.attrs and (n.static("http-equiv") or "").lower() == "refresh" for n in below(head)):
        return
    title = next((n for n in below(head) if n.tag == "title"), None)
    if title is None or not title.children:
        yield "HIGH", "page-title", head.line, head.end_line, "The page has no <title>. It is the first thing a screen reader says and the only name of the tab. Write what the page is, then the site.", ""


NODE_RULES = (check_table, check_list, check_link_text, check_nested, check_role_state, check_sign_in, check_text_alternative, check_moving)
PAGE_RULES = (check_labels, check_references, check_document)
