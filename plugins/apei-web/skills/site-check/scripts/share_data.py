"""What other services read from a page: structured data for Google and Open Graph tags for link previews.
Offline, standard library only. Facts as published on 24 December 2026:

    required properties   https://developers.google.com/search/docs/appearance/structured-data/search-gallery and its pages
    FAQ results ended     https://developers.google.com/search/updates (entries of 8 May and 15 June 2026)
    Open Graph            https://ogp.me/ and https://developers.facebook.com/documentation/sharing/webmasters/images
"""

import re

# type: properties that Google requires for the rich result. A tuple means that one of them is enough.
REQUIRED = {
    "Product": ("name", ("review", "aggregateRating", "offers")),
    "Recipe": ("name", "image"),
    "Event": ("name", "startDate", "location"),
    "JobPosting": ("title", "description", "datePosted", "hiringOrganization", ("jobLocation", "applicantLocationRequirements")),
    "VideoObject": ("name", "thumbnailUrl", "uploadDate"),
    "SoftwareApplication": ("name", "offers", ("aggregateRating", "review")),
    "BreadcrumbList": ("itemListElement",),
}
ALIASES = {"MobileApplication": "SoftwareApplication", "WebApplication": "SoftwareApplication", "MusicEvent": "Event", "SportsEvent": "Event", "TheaterEvent": "Event", "Festival": "Event", "BusinessEvent": "Event"}
DATES = {"datePublished", "dateModified", "uploadDate", "startDate", "endDate", "datePosted", "validThrough"}
ISO_DATE = re.compile(r"\d{4}(?:-\d{2}(?:-\d{2})?)?(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?\s*(?:Z|[+-]\d{2}:?\d{2})?)?\Z")
EMPTY = re.compile(r"\s*(?:undefined|null|NaN|Invalid Date|\[object Object\]|\{\{.*\}\})?\s*\Z", re.S)


def nodes(value, depth=0):
    """Every object with a type at the top or in @graph. Nested objects are parts of these and have their own rules."""
    if depth > 3:
        return
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            if "@type" in item:
                yield item
            if "@graph" in item:
                yield from nodes(item["@graph"], depth + 1)


def names(node):
    kinds = node.get("@type")
    return [str(k).rsplit("/", 1)[-1] for k in (kinds if isinstance(kinds, list) else [kinds])]


def missing(node):
    """[(type, what is missing)] for the types whose required properties are known."""
    for kind in names(node):
        wanted = REQUIRED.get(ALIASES.get(kind, kind))
        if not wanted or set(node) <= {"@type", "@id", "@context"}:  # a reference to an object described elsewhere
            continue
        gone = [" or ".join(p) if isinstance(p, tuple) else p for p in wanted if not any(node.get(q) not in (None, "", [], {}) for q in (p if isinstance(p, tuple) else (p,)))]
        if gone:
            yield kind, ", ".join(gone)
        elif kind == "BreadcrumbList":
            items = node["itemListElement"] if isinstance(node["itemListElement"], list) else [node["itemListElement"]]
            entries = [i for i in items if isinstance(i, dict)]
            if len(entries) < 2:
                continue  # a page at the top level; Google shows nothing for one step, and that is fine
            if any("position" not in i or not (i.get("name") or isinstance(i.get("item"), dict)) for i in entries) or any("item" not in i for i in entries[:-1]):
                yield kind, "position, name, or item in one of its steps"


def problems(value):
    """[(severity, message, evidence)] for one block of structured data."""
    for node in nodes(value):
        for kind, gone in missing(node):
            if gone in ("aggregateRating or review", "review or aggregateRating or offers"):
                yield "LOW", f"{kind} has no {gone}, so Google shows no {kind} result. Add it only when the page shows real ones; a made-up rating breaks Google's rules. Without it the block is harmless.", ""
            else:
                yield "MEDIUM", f"{kind} has no {gone}, which Google requires, so this page gets no {kind} result. Fill it with what the page shows, or remove the block.", ""
        for kind in names(node):
            if kind == "FAQPage":
                yield "LOW", "Google shows no FAQ results since 7 May 2026. The markup does no harm and brings nothing there; do not add more of it.", ""
    for path, text in strings(value):
        key = path.rsplit(".", 1)[-1]
        if text and EMPTY.match(text) and text.strip():
            yield "HIGH", f"The structured data says {path}: \"{text.strip()[:40]}\", a value that was not filled in.", ""
        elif key in DATES and text.strip() and not ISO_DATE.match(text.strip()) and not re.search(r"[{%<]", text):
            yield "MEDIUM", f"{path} is \"{text[:40]}\". Search engines read ISO 8601 dates, such as 2026-12-24T09:00:00+01:00.", ""


def strings(value, path="", depth=0):
    if depth > 12:
        return
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from strings(inner, f"{path}.{key}" if path else str(key), depth + 1)
    elif isinstance(value, list):
        for inner in value[:200]:
            yield from strings(inner, path, depth + 1)
    elif isinstance(value, str):
        yield path, value


def image_size(path):
    """(width, height) of a PNG, GIF, JPEG, or WebP file, or None."""
    try:
        with open(path, "rb") as file:
            data = file.read(300_000)
    except OSError:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) > 10:
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) > 30:
        if data[12:16] == b"VP8X":
            return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
        if data[12:16] == b"VP8 ":
            return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
        if data[12:16] == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return 1 + (bits & 0x3FFF), 1 + (bits >> 14 & 0x3FFF)
    if data[:2] == b"\xff\xd8":
        at = 2
        while at + 9 < len(data) and data[at] == 0xFF:
            if data[at + 1] in (0xC0, 0xC1, 0xC2, 0xC3):
                return int.from_bytes(data[at + 7:at + 9], "big"), int.from_bytes(data[at + 5:at + 7], "big")
            at += 2 + int.from_bytes(data[at + 2:at + 4], "big")
    return None
