#!/usr/bin/env python3
"""Checks data pipelines for wrong numbers that raise no error.

    check_pipelines.py                     the project: Airflow, Dagster, and Prefect files, and dbt projects
    check_pipelines.py dags/ --base main   only what this branch changed
    check_pipelines.py query.sql           one SQL file
    check_pipelines.py models/fct_x.sql    also finds the dbt project around it

It reads files: nothing is imported, no database is asked, `dbt` is not needed. Standard library only,
Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = not checked.
"""

import argparse
import ast
import re
import sys
import warnings
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
from check_dbt import FRACTIONS, WHOLE_NUMBERS, Project, check_sql  # noqa: E402
from check_python import SOURCES, PipelineFile, dag_ids  # noqa: E402
from sql_shape import Query, SqlError, plain_sql  # noqa: E402

TESTS = re.compile(r"(?:^|/)(?:tests?|testing|fixtures?|node_modules|site-packages|dbt_packages|dbt_modules)/|(?:^|/)(?:test_[^/]*|conftest)\.py$|_test\.py$")


def python_file(report, root, name, added, ids, habits):
    text = apei_report.read_text(root / name)
    if text is None or not SOURCES.search(text):
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        report.skip(name, f"not valid Python: {getattr(error, 'msg', error)}")
        return False
    lines = text.split("\n")
    changed = added.get(name) if added is not None else None

    def add(severity, rule, line, message):
        if added is None or changed and line in changed:
            report.add(severity, rule, name, line, message, allow_in=lines)
    try:
        pipeline = PipelineFile(text, tree, add)
        found = pipeline.run()
    except RecursionError:
        report.skip(name, "nested too deeply")
        return False
    if found:
        for rule, line in (("catchup-not-decided", pipeline.undecided), ("no-retries", pipeline.fragile)):
            if line and (added is None or changed and line in changed):
                habits.setdefault(rule, []).append((name, line))
        for one, line in dag_ids(tree):
            ids.setdefault(one, []).append((name, line))
    return found


def check_ids(report, ids, added):
    """Two files with one dag_id: Airflow keeps one of them."""
    for one, places in ids.items():
        files = list(dict.fromkeys(p for p, _ in places))
        folders = {re.sub(r"((?:^|/)dags)/.*$", r"\1", PurePosixPath(p).parent.as_posix() + "/").rstrip("/") for p in files}
        if len(files) < 2 or len(folders) > 1 or added is not None and not any(line in added.get(p, ()) for p, line in places):
            continue
        name, line = next(p for p in places if p[0] == files[1])
        report.add("MEDIUM", "same-dag-id", name, line, f"`{one}` is also the id of a DAG in {files[0]}. If both files are in one DAG folder, Airflow shows only one of them. Give each its own id.")


HABITS = {"catchup-not-decided": "a schedule and no `catchup`. The default is True in Airflow 2 and False in Airflow 3, so an upgrade changes what happens after a pause. Write the one you mean.",
          "no-retries": "no task with `retries`, and the default is 0, so one short network error fails the run. Set `retries` in `default_args`, after you made sure that a second run of a task does no harm."}


def report_habits(report, habits):
    """Small things that a whole project does in one way: said once, with the first place."""
    for rule, places in habits.items():
        files = list(dict.fromkeys(p for p, _ in places))
        more = f" The others: {', '.join(files[1:5])}{' and more' if len(files) > 5 else ''}." if len(files) > 1 else ""
        report.add("LOW", rule, *places[0], f"{len(files)} {'file has' if len(files) == 1 else 'files have'} a DAG with {HABITS[rule]}{more}")


def sql_file(report, path, name, dialect, changed=None, project=None):
    """One SQL file without a project around it, or one that is no model, such as an analysis. `changed` holds the lines to judge."""
    text = apei_report.read_text(path)
    if text is None:
        report.skip(name, "unreadable")
        return
    lines = text.split("\n")
    try:
        query = Query(plain_sql(text)[0])
    except (SqlError, RecursionError) as error:
        report.skip(name, f"SQL: {error}")
        return
    if not query.selects:
        report.skip(name, "no SELECT statement was found")
        return
    report.checked += 1

    def add(severity, rule, line, message):
        if changed is None or line in changed:
            report.add(severity, rule, name, line, message, allow_in=lines)
    check_sql(query, add, dialect, project)


def project_around(path):
    """The folder of the dbt project that holds this file, or None."""
    for folder in path.resolve().parents:
        if (folder / "dbt_project.yml").is_file():
            return folder
        if (folder / ".git").exists():
            return None
    return None


def one_model(report, project, target, name, added):
    """1 when the named file was really read. A file in a dbt project can also be an analysis, a test, or a macro."""
    model = next((m for m in project.models.values() if project.shown(m.path) == name), None)
    if model is None:
        sql_file(report, target, name, project.dialect, None if added is None else added.get(name, {}), project)
        return 0  # sql_file counts it
    if model.config.get("enabled") is False:
        report.skip(name, "this model is switched off (`enabled: false`), so it was not checked")
        return 0
    if model.query is None or not model.query.selects:
        report.skipped = [s for s in report.skipped if s["path"] != name]
        report.skip(name, "no SELECT statement could be read; a macro may build the SQL")
        return 0
    return 1


def scan(args, report):
    target = Path(args.path)
    if not target.exists():
        report.skip(args.path, "no such file or folder")
        return report.finish(args)
    only = None
    root = target
    if target.is_file():
        folder = project_around(target) if target.suffix == ".sql" else None
        if target.suffix == ".sql" and not folder:
            changed = None
            if args.base:
                changed = apei_report.added_lines(target.parent, args.base)
                if changed is None:
                    report.skip(args.path, f"git cannot compare with {args.base}")
                    return report.finish(args)
                changed = changed.get(target.name, {})
            sql_file(report, target, args.path, args.dialect or "", changed)
            return report.finish(args)
        if target.suffix not in (".sql", ".py"):
            report.skip(args.path, "not a Python or SQL file")
            return report.finish(args)
        root = folder or target.parent
        only = target.resolve().relative_to(root.resolve()).as_posix()
    names = apei_report.walk(root, args.exclude)
    added = None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.path, f"git cannot compare with {args.base}")
            return report.finish(args)
    ids, habits = {}, {}
    for name in names:
        if name.endswith(".py") and (name == only if only else not TESTS.search(name)) and (added is None or name in added):
            found = python_file(report, root, name, added, ids, habits)
            report.checked += found
            if only and not found and not report.skipped:
                report.skip(args.path, "no DAG, asset, task, or flow is defined here")
    check_ids(report, ids, added)
    report_habits(report, habits)
    projects = set()
    for name in names:
        if PurePosixPath(name).name == "dbt_project.yml" and not re.search(r"(?:^|/)(?:dbt_packages|dbt_modules|integration_tests)/", name) and not (only and only.endswith(".py")):
            folder = PurePosixPath(name).parent.as_posix()
            projects.add("" if folder == "." else folder + "/")
            before = len(report.findings)
            project = Project(report, root, "" if folder == "." else folder, names, added)
            project.dialect = args.dialect or project.dialect
            count = project.run()
            if args.dialect is None and project.dialect:
                report.note(f"{name}: read as {project.dialect}.")
            if only:
                report.findings[before:] = [f for f in report.findings[before:] if f["path"] == only]
                count = one_model(report, project, target, only, added)
            elif added is not None:
                count = sum(project.shown(m.path) in added for m in project.read_models())
            report.checked += count
    loose = [n for n in names if n.endswith(".sql") and not only and not n.startswith(tuple(projects)) and not TESTS.search(n) and (added is None or n in added)]
    if loose and not (args.exclude and all(re.search(args.exclude, n) for n in loose)):
        report.note(f"{len(loose)} SQL {'file' if len(loose) == 1 else 'files'} outside of a dbt project {'was' if len(loose) == 1 else 'were'} not read, such as {loose[0]}. Name a file to check it.")
    if not args.base and not report.checked and not report.skipped:
        report.note("No Airflow, Dagster, or Prefect file and no dbt project was found.")
    return report.finish(args)


def main():
    parser = argparse.ArgumentParser(description="Checks Airflow, Dagster, Prefect, and dbt for results that are wrong without an error: rows that double on a rerun, dates that move, calls while parsing, joins that lose or multiply rows.")
    parser.add_argument("path", nargs="?", default=".", help="project, folder, DAG file, model, or SQL file (default: .)")
    parser.add_argument("--base", help="only report what changed since this branch or commit")
    parser.add_argument("--dialect", choices=sorted(WHOLE_NUMBERS | FRACTIONS), help="database, for the rule about whole-number division (default: read from profiles.yml or requirements)")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    return scan(args, apei_report.Report("pipeline-check", "pipeline or model"))


if __name__ == "__main__":
    apei_report.run(main)
