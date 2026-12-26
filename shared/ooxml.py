"""Safe reading of Office files (.xlsx, .docx): a zip archive with XML parts.

A file from a stranger can carry a zip bomb or an XML entity bomb, so sizes are capped and DTDs refused.
Edit shared/ooxml.py, never a copy next to a script, then run `python3 tools/sync_shared.py`.
Standard library only, Python 3.10 or newer.
"""

import io
import posixpath
import re
import zipfile
from xml.etree import ElementTree

PART_LIMIT = 400_000_000
TOTAL_LIMIT = 1_500_000_000
ENTRY_LIMIT = 20_000
XML_LIMIT = 300_000_000


class OfficeError(ValueError):
    """The file cannot be read; the text says why in words a user understands."""


def local(tag):
    """Element or attribute name without its namespace; strict and transitional files differ only there."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def attributes(element):
    return {local(name): value for name, value in element.attrib.items()}


def plain_xml(data):
    """UTF-8 bytes of an XML part without DTD, or OfficeError. Entities cannot exist without a DTD."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        data = re.sub(r"^\s*<\?xml[^>]*\?>", "", data.decode("utf-16", "replace")).encode("utf-8")
    declared = re.match(rb"(?:\xef\xbb\xbf)?\s*<\?xml[^>]*encoding\s*=\s*[\"']([\w.-]+)", data)
    if declared and declared.group(1).lower() not in (b"utf-8", b"utf8", b"us-ascii", b"ascii", b"iso-8859-1"):
        raise OfficeError(f"a part inside uses the unusual encoding {declared.group(1).decode('ascii', 'replace')}")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise OfficeError("a part inside declares a DTD or entities, which Office never writes; the file may be an attack")
    return data


class Package:
    """An opened Office file. Use as a context manager."""

    def __init__(self, path):
        try:
            with open(path, "rb") as handle:
                head = handle.read(8)
        except OSError as error:
            raise OfficeError(f"cannot be opened ({error.strerror or 'error'})") from None
        if head.startswith(b"\xd0\xcf\x11\xe0"):
            raise OfficeError("protected with a password, or in the old binary format; save it without a password as .xlsx or .docx")
        try:
            self.zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
            raise OfficeError("not a readable Office file (damaged, or another format with this ending)") from None
        entries = self.zip.infolist()
        if len(entries) > ENTRY_LIMIT or sum(e.file_size for e in entries) > TOTAL_LIMIT:
            self.zip.close()
            raise OfficeError("too large when unpacked")
        self.names = {e.filename.lstrip("/").replace("\\", "/").lower(): e for e in entries}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zip.close()

    def __contains__(self, name):
        return name.lstrip("/").lower() in self.names

    def read(self, name, limit=PART_LIMIT):
        entry = self.names.get(name.lstrip("/").lower())
        if entry is None:
            return None
        try:
            with self.zip.open(entry) as handle:
                data = handle.read(limit + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError, zipfile.LargeZipFile) as error:
            raise OfficeError(f"the part {name} is damaged or encrypted") from error
        except Exception as error:  # zlib.error has no common base with the others
            raise OfficeError(f"the part {name} is damaged") from error
        if len(data) > limit:
            raise OfficeError(f"the part {name} is too large")
        return data

    def tree(self, name):
        """Root element of an XML part, or None when the part does not exist."""
        data = self.read(name, XML_LIMIT)
        if data is None:
            return None
        try:
            return ElementTree.fromstring(plain_xml(data))
        except ElementTree.ParseError as error:
            raise OfficeError(f"the part {name} is not valid XML ({error})") from None

    def stream(self, name):
        """(event, element) pairs for a large part; the caller clears the elements."""
        data = self.read(name, XML_LIMIT)
        if data is None:
            raise OfficeError(f"the part {name} is missing")
        try:
            yield from ElementTree.iterparse(io.BytesIO(plain_xml(data)), ("start", "end"))
        except ElementTree.ParseError as error:
            raise OfficeError(f"the part {name} is not valid XML ({error})") from None

    def relations(self, part):
        """{id: (type, target, is external)} of a part; targets are full part names."""
        folder, name = posixpath.split(part.lstrip("/"))
        root = self.tree(posixpath.join(folder, "_rels", name + ".rels"))
        result = {}
        for item in root if root is not None else ():
            data = attributes(item)
            target, external = data.get("Target", ""), data.get("TargetMode") == "External"
            if not external:
                target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            result[data.get("Id", "")] = (data.get("Type", "").rsplit("/", 1)[-1], target, external)
        return result

    def main_part(self, fallback):
        for kind, target, external in self.relations("").values():
            if kind == "officeDocument" and not external and target in self:
                return target
        if fallback in self:
            return fallback
        raise OfficeError("the main part of the document is missing")
