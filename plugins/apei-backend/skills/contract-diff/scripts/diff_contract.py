#!/usr/bin/env python3
"""Compares two versions of an API contract and says what breaks existing clients.

    diff_contract.py old.yaml new.yaml           two files (or two folders of .proto or .graphql files)
    diff_contract.py --base main openapi.yaml    the file now against the point where the branch left main
    diff_contract.py --base main                 every contract file that the branch changed

Reads OpenAPI 3.x and Swagger 2, JSON Schema, GraphQL SDL, and protobuf. No network.
Standard library only, Python 3.10 or newer.

Exit codes: 0 = compared, nothing breaking, 1 = HIGH finding (or MEDIUM with --strict), 2 = not compared.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
import apei_yaml  # noqa: E402
import graphql_diff  # noqa: E402
import proto_diff  # noqa: E402
from schema_diff import NOT_COMPARED, Collector, Doc, OpenApiDiff, SchemaDiff  # noqa: E402

SUFFIXES = {".proto": "proto", ".graphql": "graphql", ".graphqls": "graphql", ".gql": "graphql", ".json": "data", ".yaml": "data", ".yml": "data"}
SKIP = re.compile(r"(?:^|/)(?:node_modules|vendor|third_party|testdata|fixtures?|__fixtures__)/")


class Unreadable(ValueError):
    pass


class Collected(Collector):
    """Findings with an optional file, for contracts that span several files."""

    def add(self, severity, rule, where, message, line=0, path=""):
        super().add(severity, rule, where, message, (line, path))


def parse(text, name):
    """(kind, parsed document) of one file."""
    kind = SUFFIXES.get(Path(name).suffix.lower(), "")
    try:
        if kind == "proto":
            return kind, proto_diff.Protos().read(text, name)
        if kind == "graphql":
            return kind, graphql_diff.Schema().read(text)
        if kind == "data" or not kind:
            data = json.loads(text) if text.lstrip()[:1] in ("{", "[") else apei_yaml.load(text)
            if isinstance(data, dict) and ("openapi" in data or "swagger" in data):
                return "openapi", data
            if isinstance(data, dict) and (isinstance(data.get("data"), dict) and "__schema" in data["data"] or "__schema" in data):
                raise Unreadable("a GraphQL introspection result is not read; print the schema as SDL")
            if isinstance(data, dict) and "asyncapi" in data:
                raise Unreadable("AsyncAPI is not read")
            if isinstance(data, dict) and any(k in data for k in ("$schema", "properties", "$defs", "definitions", "type", "allOf", "oneOf", "anyOf")):
                return "schema", data
            raise Unreadable("neither an OpenAPI document nor a JSON Schema")
    except (proto_diff.ProtoError, graphql_diff.GraphqlError, apei_yaml.YamlError) as error:
        raise Unreadable(str(error)) from error
    except (json.JSONDecodeError, RecursionError) as error:
        raise Unreadable(f"JSON: {error}") from error
    raise Unreadable("unknown kind of file")


def compare(kind, old, new, out, direction):
    if kind == "proto":
        proto_diff.compare(old, new, out)
        return f"{out.compared} messages, fields, enums, and methods"
    if kind == "graphql":
        graphql_diff.compare(old, new, out)
        return f"{out.compared} types and fields"
    if kind == "openapi":
        operations = OpenApiDiff(old, new, out).run()
        return f"{operations} operations"
    way = {"input": "in", "output": "out", "both": "both"}[direction]
    a, b = Doc(old, "the old version", out), Doc(new, "the new version", out)
    diff = SchemaDiff(a, b, out)
    if "$ref" in old or "type" in old or "properties" in old or any(k in old for k in ("allOf", "oneOf", "anyOf", "enum")):
        diff.compare(old, new, way, str(new.get("title") or "schema"))
    for key in ("$defs", "definitions"):
        before, after = old.get(key), new.get(key)
        for name in before if isinstance(before, dict) else []:
            if isinstance(after, dict) and name in after:
                diff.compare({"$ref": f"#/{key}/{name}"}, {"$ref": f"#/{key}/{name}"}, way, name)
            else:
                out.add("MEDIUM", "definition-removed", f"{key}/{name}", "This definition is gone. Other files that point to it break.")
    return f"{out.compared} schemas"


def publish(report, name, out, lines, what):
    """Copies the collected findings into the report."""
    report.checked += 1
    for (rule, where, message), (severity, place, operations) in out.found.items():
        line, path = place if isinstance(place, tuple) else (place, "")
        named = [o for o in operations if not where.startswith(o)]
        used = f" (used by {', '.join(named[:2])}" + (f" and {len(named) - 2} more" if len(named) > 2 else "") + ")" if named else ""
        report.add(severity, rule, path or name, line, f"{where}: {message}{used}", allow_in=lines.get(path or name))
    outside = sorted(t for t in out.missing if not t.startswith(("#", NOT_COMPARED)))
    broken = sorted(t for t in out.missing if t.startswith("#"))
    if outside:
        report.skip(name, f"{len(outside)} reference(s) to other files or URLs were not followed: {', '.join(outside[:3])}. Bundle the document first.")
    if broken:
        report.skip(name, f"{len(broken)} reference(s) point to nothing: {', '.join(broken[:3])}")
    for target in sorted(t for t in out.missing if t.startswith(NOT_COMPARED)):
        report.skip(name, f"{target[len(NOT_COMPARED):]} changed, and this script does not compare that. Read both versions.")
    report.note(f"{name}: compared {what}; not listed because they are safe: {out.safe} (additions, looser rules).")


def folder_texts(folder, kinds):
    return {n: apei_report.read_text(folder / n) for n in apei_report.walk(folder) if SUFFIXES.get(Path(n).suffix.lower()) in kinds}


def merge(texts, kind, report, side):
    """One schema out of many .proto or .graphql files."""
    result = proto_diff.Protos() if kind == "proto" else graphql_diff.Schema()
    for name, text in sorted(texts.items()):
        try:
            result.read(text, name) if kind == "proto" else result.read(text)
        except (proto_diff.ProtoError, graphql_diff.GraphqlError) as error:
            report.skip(f"{name} ({side})", str(error))
    return result


def compare_pair(report, name, old_text, new_text, direction):
    out = Collected()
    sides = []
    for text, side in ((old_text, "old"), (new_text, "new")):
        if text is None:
            report.skip(f"{name} ({side})", "cannot be read as text")
            return
        try:
            sides.append(parse(text, name))
        except Unreadable as error:
            report.skip(f"{name} ({side})", str(error))
            return
    (kind, old), (other, new) = sides
    if kind != other:
        report.skip(name, f"the old version is {kind} and the new one is {other}")
        return
    publish(report, name, out, {name: new_text.splitlines()}, compare(kind, old, new, out, direction))


def compare_many(report, label, old, new, direction, named=()):
    """Two {name: text} sets. Protobuf and GraphQL are compared as one schema, the rest file by file. The files in
    `named` were asked for by name, so they are compared even when they do not look like a contract."""
    for kind in ("proto", "graphql"):
        a = {n: t for n, t in old.items() if SUFFIXES.get(Path(n).suffix.lower()) == kind and t is not None}
        b = {n: t for n, t in new.items() if SUFFIXES.get(Path(n).suffix.lower()) == kind and t is not None}
        if kind == "graphql":  # queries and fragments are not part of the schema
            a, b = ({n: t for n, t in side.items() if not re.search(r"^[ \t]*(?:query|mutation|subscription|fragment)\b", t, re.M)} for side in (a, b))
        if a:
            out = Collected()
            before, after = merge(a, kind, report, "old"), merge(b, kind, report, "new")
            publish(report, label, out, {n: t.splitlines() for n, t in b.items()}, compare(kind, before, after, out, direction))
    for name, text in sorted(old.items()):
        if SUFFIXES.get(Path(name).suffix.lower()) == "data" and text is not None and (name in named or contract(text)):
            if name in new:
                if text != new[name]:
                    compare_pair(report, name, text, new[name], direction)
            else:
                report.checked += 1
                report.add("MEDIUM", "contract-deleted", name, 0, "This contract file is gone. If the API still exists, clients have lost its description; if it moved, compare the two files directly.")


def contract(text):
    head = text[:4000]
    return bool(re.search(r"""(?:^[ \t]*|[{,]\s*)["']?(?:openapi|swagger)["']?\s*:\s*["']?\d""", text[:200_000], re.M) or "json-schema.org/" in head)


def main():
    parser = argparse.ArgumentParser(description="Compares two versions of an OpenAPI, JSON Schema, GraphQL, or protobuf contract and classifies each change.")
    parser.add_argument("paths", nargs="*", help="OLD and NEW, or with --base the files or folders to compare with their older version")
    parser.add_argument("--base", metavar="REF", help="compare with the commit where the branch left REF")
    parser.add_argument("--direction", choices=("both", "input", "output"), default="both", help="for JSON Schema: is it data that clients send (input) or receive (output)?")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    report = apei_report.Report("contract-diff", "contract")

    if not args.base:
        if len(args.paths) != 2:
            parser.error("give two files, OLD and NEW, or use --base REF")
        old, new = Path(args.paths[0]), Path(args.paths[1])
        for path in (old, new):
            if not path.exists():
                report.skip(path, "does not exist")
        if not report.skipped:
            if old.is_dir() and new.is_dir():
                compare_many(report, str(new).replace("\\", "/"), folder_texts(old, set(SUFFIXES.values())), folder_texts(new, set(SUFFIXES.values())), args.direction)
            elif old.is_file() and new.is_file():
                a, b = Path(old).suffix.lower(), Path(new).suffix.lower()
                name = args.paths[1] if SUFFIXES.get(b) else args.paths[1] + (a if SUFFIXES.get(a) else "")
                compare_pair(report, name, apei_report.read_text(old), apei_report.read_text(new), args.direction)
            else:
                report.skip(new, "one side is a file and the other is a folder")
        return report.finish(args)

    root = Path.cwd()
    start = apei_report.merge_base(root, args.base)
    if start is None:
        report.skip(args.base, "git cannot compare with this base")
        return report.finish(args)
    paths = [Path(p) for p in args.paths] or [Path(".")]
    old, new = {}, {}
    changed = apei_report.git(root, "diff", "--name-only", "--no-renames", "--relative", "-z", start, "--", *map(str, paths)) or ""
    for name in filter(None, changed.split("\0")):
        kind = SUFFIXES.get(Path(name).suffix.lower())
        explicit = any(Path(name) == p for p in paths)
        if not kind or (SKIP.search(name) and not explicit) or args.exclude and re.search(args.exclude, name):
            continue
        before = apei_report.show(root, start, name)
        if before is None:
            continue
        if kind == "data" and not explicit and not contract(before):
            continue
        old[name] = before
        if (root / name).is_file():
            new[name] = apei_report.read_text(root / name)
    # A message can move to another file, so all files of a kind are read as soon as one of them changed.
    for kind in ("proto", "graphql"):
        if any(SUFFIXES[Path(n).suffix.lower()] == kind for n in old):
            listing = (apei_report.git(root, "ls-tree", "-r", "--name-only", "-z", start, "--", ".") or "").split("\0")
            for name in listing:
                if SUFFIXES.get(Path(name).suffix.lower()) == kind and not SKIP.search(name) and name not in old:
                    old[name] = apei_report.show(root, start, name)
            for name in apei_report.walk(root):
                if SUFFIXES.get(Path(name).suffix.lower()) == kind and not SKIP.search(name) and name not in new:
                    new[name] = apei_report.read_text(root / name)
    if old:
        compare_many(report, "protobuf and GraphQL files" if len(old) > 1 else next(iter(old)), old, new, args.direction, {p.as_posix() for p in paths})
    missing = [str(p) for p in paths if p.suffix.lower() in SUFFIXES and p.as_posix() not in old]
    for name in missing:
        if apei_report.show(root, start, Path(name).as_posix()) is None:
            report.skip(name, f"does not exist at {args.base}, so there is nothing to compare with")
        else:
            report.checked += 1
            report.note(f"{name}: no change since {args.base}.")
    if not report.checked and not report.skipped and not args.paths:
        report.note(f"No contract file (OpenAPI, JSON Schema, GraphQL SDL, protobuf) was changed since {args.base}.")
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
