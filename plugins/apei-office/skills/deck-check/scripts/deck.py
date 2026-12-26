"""Reads a PowerPoint file (.pptx, .pptm, .ppsx) into slides, shapes, tables, and charts, in the order of the show."""

import re
from decimal import Decimal, InvalidOperation

from ooxml import OfficeError, Package, attributes, local

PLOTS = ("pieChart", "pie3DChart", "doughnutChart", "ofPieChart", "barChart", "bar3DChart", "lineChart", "line3DChart", "areaChart", "area3DChart", "radarChart", "scatterChart", "bubbleChart", "stockChart", "surfaceChart")


class Paragraph:
    """`size` is the smallest letter size in points, None when unknown; `links` holds (text, relation id, action)."""
    __slots__ = ("text", "size", "links")

    def __init__(self, text, size, links):
        self.text, self.size, self.links = text, size, links


class Shape:
    def __init__(self, kind, name):
        self.kind, self.name = kind, name      # text, picture, table, chart, diagram, media, other
        self.alt, self.decorative, self.hidden = "", False, False
        self.holder, self.index = "", None     # type and index of the placeholder, "" when it is none
        self.box = None                        # (left, top, width, height) in EMU on the slide
        self.paragraphs, self.rows, self.charts = [], [], []
        self.group = 0                         # number of the group it belongs to, 0 = none
        self.link = None                       # (relation id, action) of a click on the whole shape
        self.fixed_date = False

    @property
    def text(self):
        return " ".join(p.text for p in self.paragraphs if p.text)


class Chart:
    """series: [(name, {index: Decimal}, format code, {index: typed label}, shows value, shows percent)]"""

    def __init__(self, kind, title):
        self.kind, self.title, self.series, self.categories = kind, title, [], {}


class Slide:
    def __init__(self, number, part):
        self.number, self.part, self.hidden = number, part, False
        self.shapes, self.notes, self.comments, self.relations = [], "", [], {}

    @property
    def title(self):
        return next((s.text for s in self.shapes if s.holder in ("title", "ctrTitle") and s.text), "")


class Deck:
    def __init__(self):
        self.slides, self.size, self.first, self.modified, self.program = [], (0, 0), 1, "", ""


def number(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def child(element, *names):
    """The element at the end of a path of names, or None."""
    for name in names:
        element = next((e for e in element if local(e.tag) == name), None) if element is not None else None
    return element


def children(element, name):
    return [e for e in element if local(e.tag) == name] if element is not None else []


def words_of(element):
    """All text below an element, paragraphs separated by a space."""
    return " ".join(" ".join("".join(t.text or "" for t in p.iter() if local(t.tag) in ("t", "text")) for p in ([e for e in element.iter() if local(e.tag) == "p"] or [element])).split())


class Holder:
    """What a layout or master says about one placeholder."""

    def __init__(self, shape, element):
        self.box, self.prompt = shape.box, shape.text
        self.sizes = sizes_of(child(element, "txBody", "lstStyle"))


class Reader:
    def __init__(self, package):
        self.package, self.layouts = package, {}

    def layout(self, part):
        """({(type, index): Holder}, sizes of the master for title, body, other) of a layout with its master."""
        if part in self.layouts:
            return self.layouts[part]
        self.layouts[part] = ({}, {})
        holders, styles = {}, {}
        for kind, target, external in self.package.relations(part).values():
            if kind == "slideMaster" and not external and target in self.package:
                above, styles = self.layout(target)
                holders.update(above)
        root = self.package.tree(part)
        for shape, element in self.shapes(root, None, {}):
            if shape.holder:
                holder = Holder(shape, element)
                same = holders.get((shape.holder, None))
                holder.box = holder.box or (same and same.box)
                holder.sizes = {**(same.sizes if same else {}), **holder.sizes}
                holders[shape.holder, shape.index] = holder
                if local(root.tag) == "sldMaster":
                    holders[shape.holder, None] = holder
        texts = child(root, "txStyles")
        if texts is not None:
            styles = {name: sizes_of(child(texts, name)) for name in ("titleStyle", "bodyStyle", "otherStyle")}
        self.layouts[part] = (holders, styles)
        return self.layouts[part]

    def shapes(self, root, layout, relations):
        """(Shape, element) for everything on a slide; groups are opened."""
        tree, count = child(root, "cSld", "spTree"), [0]
        result = []

        def walk(element, place, group):
            for item in element:
                name = local(item.tag)
                if name == "AlternateContent":
                    choice = child(item, "Choice")
                    walk(choice if choice is not None and len(choice) else child(item, "Fallback") if child(item, "Fallback") is not None else (), place, group)
                elif name == "grpSp":
                    count[0] += 1
                    walk(item, inside(item, place), count[0])
                elif name in ("sp", "pic", "graphicFrame", "cxnSp", "contentPart"):
                    shape = self.shape(item, name, place, layout, relations)
                    shape.group = group
                    result.append((shape, item))
        if tree is not None:
            walk(tree, (1.0, 1.0, 0.0, 0.0), 0)
        return result

    def shape(self, item, kind, place, layout, relations):
        frame = next((c for c in item if local(c.tag).startswith("nv")), item)
        about = child(frame, "cNvPr")
        data = attributes(about) if about is not None else {}
        shape = Shape({"pic": "picture", "sp": "text"}.get(kind, "other"), data.get("name", ""))
        shape.alt = (data.get("descr") or data.get("title") or "").strip()
        shape.hidden = data.get("hidden") in ("1", "true")
        if about is not None:
            shape.decorative = any(local(e.tag) == "decorative" and attributes(e).get("val") in ("1", "true") for e in about.iter())
            click = child(about, "hlinkClick")
            if click is not None:
                shape.link = (attributes(click).get("id", ""), attributes(click).get("action", ""))
        own = child(frame, "nvPr")
        holder = child(own, "ph") if own is not None else None
        if holder is not None:
            info = attributes(holder)
            shape.holder, shape.index = info.get("type", "body" if kind == "sp" else "obj") or "body", info.get("idx")
            if "type" not in info:
                shape.holder = "obj"
        if own is not None and any(local(e.tag) in ("videoFile", "audioFile", "audioCd", "wavAudioFile", "quickTimeFile") for e in own):
            shape.kind = "media"
        spot = child(item, "spPr", "xfrm") if kind != "graphicFrame" else child(item, "xfrm")
        if spot is not None:
            off, ext = child(spot, "off"), child(spot, "ext")
            if off is not None and ext is not None:
                off, ext, turned = attributes(off), attributes(ext), number(attributes(spot).get("rot")) / 60000 % 180
                x, y, w, h = number(off.get("x")), number(off.get("y")), number(ext.get("cx")), number(ext.get("cy"))
                if 45 <= turned < 135:
                    x, y, w, h = x + (w - h) / 2, y + (h - w) / 2, h, w
                sx, sy, dx, dy = place
                shape.box = (x * sx + dx, y * sy + dy, w * sx, h * sy)
        above, styles = layout or ({}, {})
        known = (above.get((shape.holder, shape.index)) or next((h for (t, i), h in above.items() if i == shape.index and i is not None), None) or above.get((shape.holder, None))
                 or (above.get(("body", None)) if shape.holder == "obj" else None) or (above.get(("title", None)) if shape.holder == "ctrTitle" else None)) if shape.holder else None
        if shape.box is None and known:
            shape.box = known.box
        shape.prompt = known.prompt if known else ""
        body = child(item, "txBody")
        if body is not None:
            master = styles.get("titleStyle" if shape.holder in ("title", "ctrTitle") else "bodyStyle" if shape.holder in ("body", "obj", "subTitle") else "otherStyle", {})
            sizes = {**master, **(known.sizes if known else {}), **sizes_of(child(body, "lstStyle"))}
            shape.paragraphs = paragraphs(body, sizes)
        shape.fixed_date = shape.holder == "dt" and body is not None and not any(local(e.tag) == "fld" for e in body.iter())
        if kind == "graphicFrame":
            self.graphic(item, shape, relations)
        return shape

    def graphic(self, item, shape, relations):
        data = child(item, "graphic", "graphicData")
        table = child(data, "tbl")
        if table is not None:
            shape.kind = "table"
            for row in children(table, "tr"):
                cells = []
                for cell in children(row, "tc"):
                    info = attributes(cell)
                    parts = paragraphs(child(cell, "txBody"), {})
                    shape.paragraphs += parts
                    cells.append(None if info.get("hMerge") in ("1", "true") or info.get("vMerge") in ("1", "true") else " ".join(p.text for p in parts if p.text))
                shape.rows.append(cells)
            return
        for element in data.iter() if data is not None else ():
            name, info = local(element.tag), attributes(element)
            target = relations.get(info.get("id" if name == "chart" else "dm", ""), ("", "", True))
            if name == "chart" and not target[2] and target[1] in self.package:
                shape.kind = "chart"
                shape.charts = charts(self.package.tree(target[1]))
            elif name == "relIds" and not target[2] and target[1] in self.package:
                shape.kind = "diagram"
                shape.paragraphs = [Paragraph(words_of(p), None, []) for p in self.package.tree(target[1]).iter() if local(p.tag) == "p" and words_of(p)]
            elif name == "oleObj" and shape.kind == "other":
                shape.kind = "object"

    def slide(self, index, part):
        root = self.package.tree(part)
        if root is None:
            raise OfficeError(f"the slide {index} is missing in the file")
        slide = Slide(index, part)
        slide.hidden = attributes(root).get("show") in ("0", "false")
        slide.relations = self.package.relations(part)
        layout = next((t for k, t, external in slide.relations.values() if k == "slideLayout" and not external and t in self.package), None)
        holders = self.layout(layout) if layout else ({}, {})
        slide.shapes = [shape for shape, _ in self.shapes(root, holders, slide.relations)]
        for kind, target, external in slide.relations.values():
            if external or target not in self.package:
                continue
            if kind == "notesSlide":
                notes = [s for s, _ in self.shapes(self.package.tree(target), None, {}) if s.holder == "body"]
                slide.notes = " ".join(s.text for s in notes).strip()
            elif kind == "comments":
                for item in self.package.tree(target):
                    if local(item.tag) == "cm":
                        slide.comments.append(words_of(item))
        return slide


def inside(group, place):
    """Scale and offset for the shapes of a group."""
    spot = child(group, "grpSpPr", "xfrm")
    parts = {local(e.tag): attributes(e) for e in spot} if spot is not None else {}
    if not {"off", "ext", "chOff", "chExt"} <= set(parts):
        return place
    sx, sy, dx, dy = place
    wide, high = number(parts["chExt"].get("cx")), number(parts["chExt"].get("cy"))
    kx, ky = (number(parts["ext"].get("cx")) / wide if wide else 1), (number(parts["ext"].get("cy")) / high if high else 1)
    ox, oy = number(parts["off"].get("x")) - number(parts["chOff"].get("x")) * kx, number(parts["off"].get("y")) - number(parts["chOff"].get("y")) * ky
    return sx * kx, sy * ky, sx * ox + dx, sy * oy + dy


def sizes_of(style):
    """{level: points} from a list style."""
    found = {}
    for level in style if style is not None else ():
        match = re.fullmatch(r"lvl(\d)pPr", local(level.tag))
        run = child(level, "defRPr") if match else None
        if run is not None and attributes(run).get("sz"):
            found[int(match[1]) - 1] = number(attributes(run)["sz"]) / 100
    return found


def paragraphs(body, sizes):
    if body is None:
        return []
    fit = child(body, "bodyPr", "normAutofit")
    scale = number(attributes(fit).get("fontScale"), 100_000) / 100_000 if fit is not None else 1
    result = []
    for item in children(body, "p"):
        level = number(attributes(child(item, "pPr")).get("lvl")) if child(item, "pPr") is not None else 0
        text, small, links = "", None, []
        for run in item:
            name = local(run.tag)
            if name == "br":
                text += " "
            if name not in ("r", "fld") or name == "fld" and re.match("slidenum|datetime", attributes(run).get("type", "")):
                continue
            part = "".join(t.text or "" for t in run if local(t.tag) == "t")
            text += part
            look = child(run, "rPr")
            size = number(attributes(look).get("sz")) / 100 if look is not None and attributes(look).get("sz") else sizes.get(level)
            if size and len(re.findall(r"\w", part)) >= 3 and abs(number(attributes(look).get("baseline")) if look is not None else 0) == 0:
                small = min(small or 999, size * scale)
            click = child(look, "hlinkClick") if look is not None else None
            if click is not None:
                key = (attributes(click).get("id", ""), attributes(click).get("action", ""))
                if links and links[-1][1:] == key:
                    links[-1] = (links[-1][0] + part, *key)
                else:
                    links.append((part, *key))
        result.append(Paragraph(" ".join(text.split()), small, links))
    return result


def cache(element):
    """({index: text}, format code) of the values stored in a chart."""
    found, code = {}, ""
    for item in element.iter() if element is not None else ():
        name = local(item.tag)
        if name == "formatCode" and not code:
            code = item.text or ""
        elif name == "pt":
            value = child(item, "v")
            if value is not None and value.text is not None:
                found.setdefault(number(attributes(item).get("idx")), value.text.strip())
    return found, code


def on(element, name):
    flag = child(element, name) if element is not None else None
    return flag is not None and attributes(flag).get("val", "1") in ("1", "true")


def charts(root):
    result = []
    title = child(root, "chart", "title")
    title = words_of(title) if title is not None else ""
    for plot in root.iter():
        if local(plot.tag) not in PLOTS:
            continue
        chart = Chart(local(plot.tag), title)
        for series in children(plot, "ser"):
            heading = child(series, "tx")
            name = next(iter(cache(heading)[0].values()), "") or (words_of(heading) if heading is not None and child(heading, "v") is None else (child(heading, "v").text or "") if heading is not None else "")
            values, code = cache(child(series, "val") if child(series, "val") is not None else child(series, "yVal"))
            numbers = {}
            for index, text in values.items():
                try:
                    if len(text) < 60 and Decimal(text).is_finite():
                        numbers[index] = Decimal(text)
                except InvalidOperation:
                    continue
            chart.categories.update({i: t for i, t in cache(child(series, "cat"))[0].items() if i not in chart.categories})
            labels, typed = child(series, "dLbls"), {}
            for label in children(labels, "dLbl"):
                rich = child(label, "tx", "rich")
                if rich is not None and not on(label, "delete") and not any(local(e.tag) == "fld" for e in rich.iter()):
                    typed[number(attributes(child(label, "idx")).get("val")) if child(label, "idx") is not None else -1] = words_of(rich)
            labels = labels if labels is not None else child(plot, "dLbls")
            chart.series.append((name.strip(), numbers, code, typed, on(labels, "showVal"), on(labels, "showPercent")))
        result.append(chart)
    return result


def read_deck(path):
    """A Deck, or OfficeError with the reason."""
    deck = Deck()
    with Package(path) as package:
        main = package.main_part("ppt/presentation.xml")
        root = package.tree(main)
        if root is None or local(root.tag) != "presentation":
            raise OfficeError("not a PowerPoint file")
        size = child(root, "sldSz")
        if size is not None:
            deck.size = (number(attributes(size).get("cx")), number(attributes(size).get("cy")))
        deck.first = number(attributes(root).get("firstSlideNum"), 1)
        relations, reader = package.relations(main), Reader(package)
        for item in children(child(root, "sldIdLst"), "sldId"):
            key = next((v for k, v in item.attrib.items() if k.endswith("}id")), "")
            _, target, external = relations.get(key, ("", "", True))
            if external or target not in package:
                raise OfficeError(f"slide {len(deck.slides) + 1} is listed and not in the file")
            deck.slides.append(reader.slide(len(deck.slides) + 1, target))
        for part, name, key in (("docProps/core.xml", "modified", "modified"), ("docProps/app.xml", "Application", "program")):
            tree = package.tree(part) if part in package else None
            for element in tree if tree is not None else ():
                if local(element.tag) == name:
                    setattr(deck, key, (element.text or "").strip())
    return deck
