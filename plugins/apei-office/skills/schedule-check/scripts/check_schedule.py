#!/usr/bin/env python3
"""Calculates the critical path of a task list and finds what cannot work in the plan.

    check_schedule.py plan.xlsx --start 2026-03-02                 .csv, .xlsx, .json, or a Markdown table
    check_schedule.py plan.csv --holidays holidays.csv             days off, one date per line
    check_schedule.py plan.csv --deadline 2026-06-30               does it fit, and what decides it?
    check_schedule.py plan.csv --all                               the table with every task

Columns are found by name: id, task, duration (5, 5d, 2w), predecessors (3, 3FS+2d, 4SS), start, finish, owner;
for three estimates: optimistic, likely, pessimistic. The plan is only read, never changed or sent anywhere.
Exit codes: 0 = nothing that must be fixed, 1 = at least one HIGH finding, 2 = something was not checked.
"""

import argparse
import datetime
import json
import math
import re
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report
from network import Calendar, Task, find_cycle, longest_chain, schedule
from tables import Table, TableError, find_column, fold, raw_rows, read_dates, read_numbers, read_table

COLUMNS = {
    "id": ["id", "no", "nr", "#", "task id", "tid", "n", "number", "task no", "code", "activity", "sira", "sira no", "kod", "faaliyet"],
    "wbs": ["wbs", "wbs code", "outline number", "outline", "wbs id"],
    "name": ["task", "task name", "name", "title", "activity name", "description", "is", "gorev", "is adi", "gorev adi", "faaliyet adi", "aciklama"],
    "duration": ["duration", "days", "duration (days)", "working days", "work days", "estimate", "sure", "gun", "sure (gun)", "duration days", "time"],
    "links": ["predecessors", "predecessor", "depends on", "dependencies", "dependency", "depends", "after", "immediate predecessor", "immediate predecessors", "preceding activities", "oncul", "onculler", "oncul faaliyet", "bagimlilik", "onceki"],
    "start": ["start", "start date", "planned start", "begin", "baslangic", "baslangic tarihi"],
    "finish": ["finish", "end", "end date", "finish date", "due", "due date", "planned finish", "bitis", "bitis tarihi", "termin"],
    "owner": ["owner", "resource", "resources", "assignee", "assigned to", "responsible", "resource names", "sorumlu", "kaynak", "atanan"],
    "percent": ["% complete", "complete", "progress", "percent complete", "tamamlanma", "ilerleme", "tamamlanma %"],
    "summary": ["summary", "is summary", "summary task", "ozet", "ozet gorev"],
    "level": ["outline level", "outlinelevel", "level", "indent", "anahat duzeyi", "seviye"],
    "optimistic": ["optimistic", "best case", "best", "iyimser", "a (optimistic)", "optimistic (a)"],
    "likely": ["likely", "most likely", "normal", "olasi", "en olasi", "m (most likely)", "most likely (m)"],
    "pessimistic": ["pessimistic", "worst case", "worst", "kotumser", "b (pessimistic)", "pessimistic (b)"],
}
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
LINK = re.compile(r"\s*(?P<id>.+?)\s*(?:(?P<kind>FS|SS|FF|SF)\s*)?(?P<lag>[+-]\s*\d+(?:[.,]\d+)?\s*[a-z\u00fc]*)?\s*", re.I)
BUFFER = re.compile(r"\b(?:buffer|contingency|reserve|tampon|yedek|ihtiyat)", re.I)


def read_length(text, hours):
    """'5', '5d', '2 weeks', '1.5w', '16h', '3 gün' as working days, or None."""
    text = fold(text)
    parts = re.findall(r"\d+(?:[.,]\d+)?\s*[a-z]+", text)
    if len(parts) > 1 and re.fullmatch(r"(?:\d+(?:[.,]\d+)?\s*[a-z]+\s*)+", text):  # "1d 2h"
        sizes = [read_length(part, hours) for part in parts]
        return None if None in sizes else sum(sizes)
    match = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*(e?[a-z]*)\.?\??\s*", text)
    if not match:
        return None
    number, unit = Fraction(match[1].replace(",", ".")), match[2]
    if unit in ("", "d", "day", "days", "wd", "gun", "g", "is", "ed"):
        return number
    if unit in ("w", "wk", "wks", "week", "weeks", "hafta", "h f"):
        return number * 5
    if unit in ("h", "hr", "hrs", "hour", "hours", "saat"):
        return number / hours
    if unit in ("min", "mins", "minute", "minutes", "dakika", "dk"):
        return number / hours / 60
    if unit in ("mo", "mon", "month", "months", "ay"):
        return number * 20
    return None


def read_links(text, known, hours):
    """([(id, kind, lag)], [text that names no task]). Ids may contain spaces, so known ids are tried first."""
    links, unknown = [], []
    text = str(text).strip()
    if fold(text) in ("", "-", "\u2013", "\u2014", "none", "n/a", "start", "yok", "0") and text not in known:
        return links, unknown
    parts = [text] if text in known else [p for p in re.split(r"\s*[,;&\n]\s*|\s+(?:and|ve)\s+", text) if p]
    if len(parts) == 1 and parts[0] not in known and all(p in known for p in parts[0].split()):
        parts = parts[0].split()
    if len(parts) == 1 and parts[0] not in known and len(parts[0]) > 1 and all(c in known for c in parts[0]) and parts[0].isalpha():
        parts = list(parts[0])  # textbooks write "AB" for A and B
    for part in parts:
        part = re.sub(r"^#(?=\w)", "", part)
        if part in known:
            links.append((part, "FS", Fraction(0)))
            continue
        match = LINK.fullmatch(part)
        name = match["id"] if match else ""
        if name not in known:
            again = re.fullmatch(r"(.+?)(FS|SS|FF|SF)", name, re.I)
            name = again[1].strip() if again else name
        lag = read_length(match["lag"].replace(" ", "").lstrip("+"), hours) if match and match["lag"] else Fraction(0)
        if name in known and lag is not None:
            links.append((name, (match["kind"] or "FS").upper(), lag))
        else:
            unknown.append(part)
    return links, unknown


def json_rows(path):
    """A Table from a JSON list of tasks, or an object with a list named tasks, activities, or items."""
    text = apei_report.read_text(path)
    try:
        data = json.loads(text or "")
    except (ValueError, RecursionError):
        raise TableError("is not valid JSON") from None
    if isinstance(data, dict):
        data = next((data[k] for k in ("tasks", "activities", "items", "issues") if isinstance(data.get(k), list)), None)
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data) or not data:
        raise TableError("holds no list of tasks")
    header = list(dict.fromkeys(key for item in data for key in item))
    cell = lambda v: "" if v is None else ", ".join(str(x.get("id", "") if isinstance(x, dict) else x) for x in v) if isinstance(v, list) else str(v)
    spaced = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", h) for h in header]
    return Table(spaced, [(number, [cell(item.get(key)) for key in header]) for number, item in enumerate(data, 1)], 0)


class Plan:
    def __init__(self, path, args, report):
        self.path, self.args, self.report = Path(path).as_posix(), args, report
        self.tasks, self.broken, self.dates_known = {}, False, False

    def finding(self, severity, rule, task, message, evidence=""):
        self.report.add(severity, rule, self.path, task.line if task else 0, message, evidence)

    def read(self):
        args, notes = self.args, []
        known = {name for names in COLUMNS.values() for name in names}
        table = json_rows(self.path) if self.path.lower().endswith(".json") else read_table(self.path, known, args.sheet, notes)
        for note in notes:
            self.report.note(note)
        columns = {}
        for name, aliases in sorted(COLUMNS.items(), key=lambda c: c[0] not in ("level", "summary")):  # "Outline Level" is no "outline"
            index = find_column(table, aliases)
            if index is not None and index not in columns.values():
                columns[name] = index
        if "id" not in columns and "name" not in columns:
            raise TableError(f"has no column with task names that can be recognized. Columns: {', '.join(h for h in table.header if h)}")
        if "links" not in columns:
            self.report.note("No column with predecessors was found, so nothing says which task waits for which.")
        if "id" not in columns and "wbs" in columns:
            columns["id"] = columns["wbs"]
        get = lambda row, name: row[columns[name]] if name in columns and columns[name] < len(row) else ""
        rows = [(line, row) for line, row in table.rows if get(row, "id") not in ("", None) or get(row, "name") not in ("", None)]
        dates = {}
        for name in ("start", "finish"):
            if name in columns:
                found, problems, order = read_dates([(line, get(row, name)) for line, row in rows], args.date_order)
                if order is None:
                    line, value, why = problems[-1]
                    raise TableError(f"row {line}, column '{table.header[columns[name]]}': \"{value}\" {why}. Say which: --date-order dmy or --date-order mdy")
                dates[name] = dict(found)
                for line, value, why in problems:
                    self.report.skip(f"{self.path}:{line}", f"the {name} \"{value}\" {why}")
        text = lambda value: (format(value.normalize(), "f") if hasattr(value, "normalize") and not isinstance(value, str) else str(value)).strip()
        three = {}
        for name in ("optimistic", "likely", "pessimistic"):
            if name in columns:
                numbers, problems, _ = read_numbers([(line, get(row, name)) for line, row in rows])
                three[name] = dict(numbers)
                for line, value, why in problems:
                    self.report.skip(f"{self.path}:{line}", f"the {name} estimate \"{value}\" {why}")
        pending, by_name = [], {}
        turkish = "duration" in columns and fold(table.header[columns["duration"]]).startswith("sure")
        for line, row in rows:
            name = text(get(row, "name"))
            id = text(get(row, "id")) or name
            if id in self.tasks:
                self.finding("HIGH", "duplicate-id", Task(id, name, 0, [], line), f"The id {id} is used twice (first in row {self.tasks[id].line}). Dependencies on it are ambiguous. Give one of them a new id.", name)
                self.broken = True
                continue
            task = Task(id, name or id, None, [], line)
            task.summary = fold(text(get(row, "summary"))) in ("yes", "true", "1", "evet", "x", "ja")
            level = text(get(row, "level"))
            task.level = int(float(level)) if re.fullmatch(r"\d{1,2}(?:\.0+)?", level) else 0
            task.code = re.sub(r"\.0$", "", text(get(row, "wbs")) or id)
            task.start, task.finish = (dates.get(k, {}).get(line) for k in ("start", "finish"))
            estimates = [three.get(k, {}).get(line) for k in ("optimistic", "likely", "pessimistic")]
            raw = text(get(row, "duration"))
            if all(e is not None for e in estimates):
                low, middle, high = map(Fraction, estimates)
                if not low <= middle <= high:
                    self.finding("HIGH", "estimates", task, f"The three estimates are out of order: {low} / {middle} / {high}. Optimistic must be the smallest and pessimistic the largest.", task.label())
                task.duration, task.variance = (low + 4 * middle + high) / 6, ((high - low) / 6) ** 2
            elif raw:
                task.duration = read_length(raw, args.hours)
                if turkish and re.fullmatch(r"\s*[\d.,]+\s*h\s*", raw, re.I):
                    self.report.skip(f"{self.path}:{line}", f"the duration \"{raw}\": h can mean hours or, in Turkish, weeks (hafta); write saat or hafta")
                    task.duration = None
                elif task.duration is None or task.duration < 0:
                    self.report.skip(f"{self.path}:{line}", f"the duration \"{raw}\" of {task.label()} is not a length of time")
                    task.duration = None
            owner = text(get(row, "owner"))
            task.owners = [(re.sub(r"\s*\[[^\]]*\]", "", m[1]).strip(), int(m[2] or 100)) for part in re.split(r"[,;/&]|\s+(?:and|ve)\s+", owner) if (m := re.fullmatch(r"\s*(.+?)\s*(?:[\[(]\s*(\d{1,3})\s*%\s*[\])])?\s*", part)) and m[1].strip()]
            percent = re.match(r"\d+(?:[.,]\d+)?", text(get(row, "percent")))
            task.percent = float(percent[0].replace(",", ".")) if percent else None
            self.tasks[id] = task
            by_name.setdefault(name, []).append(id)
            pending.append((task, get(row, "links")))
        if not self.tasks:
            raise TableError("has no tasks")
        aliases = self.aliases([text(raw) for _, raw in pending])
        for task, raw in pending:
            if aliases:
                raw = re.sub(r"(?<![\w.+-])\d+(?=\s*(?:[,;]|$|FS|SS|FF|SF))", lambda m: aliases.get(int(m[0]), m[0]), text(raw))
            links, unknown = read_links(text(raw), self.tasks, args.hours)
            if unknown and len(by_name.get(text(raw), ())) == 1:
                links, unknown = [(by_name[text(raw)][0], "FS", Fraction(0))], []
            for part in list(unknown):
                if len(by_name.get(part, ())) == 1:
                    links.append((by_name[part][0], "FS", Fraction(0)))
                    unknown.remove(part)
            if unknown:
                self.finding("HIGH", "missing-predecessor", task, f"{task.label()} depends on {', '.join(unknown)}, which is not in the list. Its start cannot be right. Add the task or correct the id.")
                self.broken = True
            task.links = links
        self.everything = dict(self.tasks)
        self.written = [(task, list(task.links)) for task in self.tasks.values()]  # as in the file, headlines included
        self.summaries("summary" in columns)
        self.dates_known = any(t.start and t.finish for t in self.tasks.values())
        return columns

    def aliases(self, cells):
        """{number: id} when the predecessors are numbers and the ids are written another way (002, or no id at all)."""
        numbers = {int(n) for cell in cells for n in re.findall(r"(?<![\w.+-])(\d+)(?=\s*(?:[,;]|$|FS|SS|FF|SF))", cell)}
        if not numbers or sum(str(n) in self.tasks for n in numbers) * 2 > len(numbers):
            return {}
        zeros = {int(id): id for id in self.tasks if id.isdigit()}
        if zeros:
            return zeros
        rows = dict(enumerate(self.tasks, 1))
        own = any(str(number) in re.findall(r"\d+", cell) for number, cell in enumerate(cells, 1))
        if numbers <= set(rows) and not own and len(rows) == len(cells):
            self.report.note("The predecessors are numbers and the tasks have no matching ids, so they were read as positions in the list (1 = first task).")
            return rows
        raise TableError(f"names predecessors by numbers ({', '.join(map(str, sorted(numbers)[:5]))} ...) that match neither the ids nor the positions of the tasks. Add the column with those numbers")

    def summaries(self, marked):
        """Headline rows only sum up the tasks below them: 1 above 1.1 and 1.2, or a phase row in an export of
        Microsoft Project. They are taken out of the network, and links to them go to their parts."""
        codes = {task.code: id for id, task in self.tasks.items() if re.fullmatch(r"[A-Za-z]{0,4}\d+(?:\.\d+)*", task.code)}
        parents = {code.rsplit(".", 1)[0] for code in codes if "." in code}
        heads = {codes[code]: [id for other, id in codes.items() if other.startswith(code + ".") and other not in parents] for code in parents if code in codes}
        heads = {id: parts for id, parts in heads.items() if len(parts) > 1 or self.tasks[id].duration is None}
        why = "their number stands above others"
        rows = list(self.tasks.values())
        if not heads and any(one.level < two.level for one, two in zip(rows, rows[1:])):
            why = "the outline level says so"
            for index, task in enumerate(rows):
                below = []
                for other in rows[index + 1:]:
                    if other.level <= task.level:
                        break
                    below.append(other)
                if below and (not marked or task.summary):
                    heads[task.id] = below
            heads = {id: [t.id for t in below if t.id not in heads] for id, below in heads.items()}
        elif not heads and marked and any(t.summary for t in rows):
            why = "the column for summary tasks marks them"
            for index, task in enumerate(rows):
                if task.summary:
                    end = next((i for i, t in enumerate(rows[index + 1:], index + 1) if t.summary), len(rows))
                    heads[task.id] = [t.id for t in rows[index + 1:end]]
        elif not heads:
            heads, why = self.phases(rows), "nobody owns them and their dates are exactly those of the rows below"
        if not heads:
            return
        for id, parts in heads.items():
            for part in parts:
                self.tasks[part].links += [link for link in self.tasks[id].links if link[0] not in parts and link[0] != part]
        for id, task in self.tasks.items():
            if id not in heads:
                links = []
                for before, kind, lag in task.links:
                    links += [(part, kind, lag) for part in heads[before] if part != id] if before in heads and id not in heads[before] else [] if before in heads else [(before, kind, lag)]
                task.links = list(dict.fromkeys(links))
        shown = [self.tasks[id].label() for id in heads]
        for id in heads:
            del self.tasks[id]
        self.report.note(f"{len(heads)} headline row{'s were' if len(heads) > 1 else ' was'} left out, because {'they' if len(heads) > 1 else 'it'} only sum{'' if len(heads) > 1 else 's'} up the tasks below ({why}): {', '.join(shown[:8])}{' ...' if len(shown) > 8 else ''}.")

    def phases(self, rows):
        """Exports often lose the outline. A row counts as a phase when it has no owner although others have one,
        and its dates span two or more of the following rows from the first start to the last finish."""
        if not any(t.owners for t in rows):
            return {}
        heads, index = {}, 0
        while index < len(rows):
            task, below = rows[index], []
            if not task.owners and task.start and task.finish and task.duration != 0:
                for other in rows[index + 1:]:
                    if not (other.start and other.finish and task.start <= other.start and other.finish <= task.finish) or not other.owners and other.duration != 0:
                        break
                    below.append(other)
            if len(below) > 1 and min(t.start for t in below) == task.start and max(t.finish for t in below) == task.finish:
                heads[task.id] = [t.id for t in below]
                index += len(below)
            index += 1
        return heads

    def calendar(self):
        holidays = []
        if self.args.holidays:
            try:
                rows = raw_rows(self.args.holidays)
            except TableError as error:
                raise TableError(f"the holidays file {self.args.holidays} {error}") from None
            cells = [(line, v) for line, row in rows for v in row if isinstance(v, datetime.date) or re.search(r"\d{1,4}[-/.]\d{1,2}[-/.]\d", str(v)) or re.search(r"\d.*(?:19|20)\d\d", str(v))]
            found, problems, order = read_dates(cells, self.args.date_order)
            if order is None or problems:
                raise TableError(f"the holidays file {self.args.holidays}, row {problems[0][0]}: \"{problems[0][1]}\" {problems[0][2]}")
            holidays = [day for _, day in found if day]
            if not holidays:
                raise TableError(f"the holidays file {self.args.holidays} holds no dates")
        return Calendar(self.args.weekdays, holidays), len(set(holidays))


def show_length(value):
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def check(path, args, report):
    plan = Plan(path, args, report)
    plan.read()
    tasks = plan.tasks
    calendar, holidays = plan.calendar()
    report.checked += len(tasks)
    # durations that are only given by the dates
    missing, unequal = [], []
    for task in tasks.values():
        planned = calendar.between(task.start, task.finish) if task.start and task.finish else None
        if task.start and task.finish and task.finish < task.start:
            plan.finding("HIGH", "finish-before-start", task, f"{task.label()} finishes on {task.finish} before it starts on {task.start}.")
        elif task.duration is None and planned is not None:
            task.duration = Fraction(max(planned, 0))
        elif planned is not None and task.duration is not None and abs(planned - task.duration) >= 1 and not (task.duration == 0 and planned <= 1):
            unequal.append((task, planned))
        if task.duration is None:
            missing.append(task)
        for label, day in (("starts", task.start), ("finishes", task.finish)):
            if day and not calendar.works(day):
                plan.finding("LOW", "day-off", task, f"{task.label()} {label} on {day} ({day:%A}), which is not a working day here.")
    for task, planned in unequal[:5]:
        rest = f" The same in {len(unequal) - 1} more tasks." if task is unequal[0][0] and len(unequal) > 5 else ""
        plan.finding("MEDIUM", "duration-mismatch", task, f"{task.label()}: from {task.start} to {task.finish} there are {planned} working day{'s' if planned != 1 else ''}, but the duration says {show_length(task.duration)}. Find out which one is right"
                     + (", or whether it is counted in calendar days." if (task.finish - task.start).days + 1 == task.duration else ".") + rest)
        if rest:
            break
    dates_against_links(plan, calendar)
    responsibility(plan, missing)
    cycle = find_cycle(tasks)
    if cycle:
        plan.finding("HIGH", "cycle", tasks[cycle[0]], f"These tasks wait for each other in a circle, so none can start: {' -> '.join(cycle)}. Take out the dependency that is not real.")
        plan.broken = True
    unlinked = len(tasks) > 1 and not any(t.links for t in tasks.values())  # all at once is no plan that anybody made
    if missing or unlinked:
        plan.broken = True
    latest = max((t for t in tasks.values() if t.finish), key=lambda t: t.finish, default=None)
    dated_late = args.deadline and latest and latest.finish > args.deadline
    if plan.broken:
        if dated_late:
            plan.finding("HIGH", "deadline", latest, f"{latest.label()} is dated to finish on {latest.finish}, after the deadline {args.deadline}.")
        report.skip(path, "the critical path was not calculated, because of " + " and ".join(filter(None, (
            f"{len(missing)} task{'s' if len(missing) > 1 else ''} without a duration" if missing else "", "a circle of dependencies" if cycle else "", "missing dependencies (no task names one that it waits for)" if unlinked else "", "ids that are missing or used twice" if any(f["rule"] in ("missing-predecessor", "duplicate-id") for f in report.findings) else ""))))
        overload(plan, calendar, None)
        return
    end = schedule(tasks)
    given = args.start or min((t.start for t in tasks.values() if t.start), default=None)
    begin = calendar.next(given) if given else None
    days = calendar.table(begin, math.ceil(end) + 1) if begin else None
    start_day = lambda t, at: days[min(math.floor(at), len(days) - 1) if t.duration else max(math.ceil(at) - 1, 0)]  # a milestone falls on the day its last predecessor ends
    first_day, latest_day = lambda t: start_day(t, t.early), lambda t: start_day(t, t.late)
    last_day = lambda t: days[max(math.ceil(t.early_finish) - 1, 0)]
    chain = longest_chain(tasks, end)
    critical = [t for t in tasks.values() if t.float == 0]
    note = report.note
    note(f"{Path(path).name}: {len(tasks)} tasks, {sum(len(t.links) for t in tasks.values())} dependencies.")
    note(f"Earliest finish: {show_length(end)} working days" + (f" from {begin}, that is {days[max(math.ceil(end) - 1, 0)]}" if days else " (give --start for dates)") + (f"; {holidays} holidays considered." if holidays else ". No holidays were given." if days else "."))
    note("Decided by: " + " -> ".join(f"{t.label()} ({show_length(t.duration)})" for t in chain))
    others = [t for t in critical if t not in chain]
    if others:
        note(f"Also without any float: {', '.join(t.label() for t in others[:12])}{' ...' if len(others) > 12 else ''}.")
    near = sorted((t for t in tasks.values() if 0 < t.float <= max(end / 20, 1)), key=lambda t: t.float)
    if near:
        note("Almost critical: " + ", ".join(f"{t.label()} (float {show_length(t.float)})" for t in near[:8]) + ".")
    listed = sorted(tasks.values(), key=lambda t: (t.early, t.line))
    if not args.all and len(listed) > 25:
        listed = [t for t in listed if t.float == 0][:25]
        note(f"Table: tasks without float; `--all` shows all {len(tasks)}.")
    if not days:
        note("Without a start date the columns count working days: earliest 0 is the morning of working day 1, finish 5 the evening of working day 5.")
    width = min(max(len(t.label()) for t in listed), 40)
    note(f"  {'task':<{width}} {'days':>6} {'earliest':>10} {'finish':>10} {'latest':>10} {'float':>6} {'free':>6}")
    for t in listed:
        note(f"  {t.label()[:width]:<{width}} {show_length(t.duration):>6} {str(first_day(t)) if days else show_length(t.early):>10} {str(last_day(t)) if days else show_length(t.early_finish):>10} {str(latest_day(t)) if days else show_length(t.late):>10} {show_length(t.float):>6} {show_length(t.free):>6}{'  critical' if t.float == 0 else ''}")
    planned_end = max((t.finish for t in tasks.values() if t.finish), default=None)
    if days and planned_end and calendar.next(planned_end) and planned_end != days[max(math.ceil(end) - 1, 0)]:
        gap = calendar.between(days[max(math.ceil(end) - 1, 0)], planned_end)
        note(f"The dates in the plan end on {planned_end}: " + (f"{gap - 1} working days later than the dependencies allow." if gap > 0 else "EARLIER than the dependencies and durations allow."))
        if gap < 0:
            plan.finding("HIGH", "impossible-end", max((t for t in tasks.values() if t.finish), key=lambda t: t.finish), f"The plan ends on {planned_end}, but with these durations and dependencies the earliest finish is {days[max(math.ceil(end) - 1, 0)]}. Shorten a task on the critical path or move the end.")
    if args.deadline:
        if not begin:
            report.skip(path, "the deadline was not compared: give --start")
        else:
            room = calendar.between(begin, args.deadline) - math.ceil(end) if args.deadline >= begin else -1
            if room < 0:
                plan.finding("HIGH", "deadline", chain[-1], f"The deadline {args.deadline} cannot be met: the earliest finish is {days[max(math.ceil(end) - 1, 0)]}. Only shorter tasks on the critical path help: {', '.join(t.label() for t in sorted((c for c in chain if c.duration), key=lambda t: -t.duration)[:3])} are the longest.")
            else:
                note(f"Deadline {args.deadline}: {room} working days to spare" + (", but only if the tasks start as early as the dependencies allow." if dated_late else "."))
                if dated_late:
                    plan.finding("HIGH", "deadline", latest, f"{latest.label()} is dated to finish on {latest.finish}, after the deadline {args.deadline}. The dependencies and durations would allow {days[max(math.ceil(end) - 1, 0)]}. Move the dates forward, or add what the project waits for in between.")
                if room == 0:
                    plan.finding("MEDIUM", "no-buffer", chain[-1], f"The plan needs every working day until the deadline {args.deadline}. One late task on the critical path misses it.")
    buffers = [t for t in tasks.values() if BUFFER.search(t.name)]
    if buffers:
        note("Buffer tasks: " + ", ".join(f"{t.label()} ({show_length(t.duration)} days)" for t in buffers[:6]) + ".")
        for t in buffers:
            if not t.followers and len(tasks) > 3 and t.early_finish < end:
                plan.finding("LOW", "loose-buffer", t, f"{t.label()} protects nothing: no task depends on it.")
    elif len(chain) > 3 and not args.deadline:
        note("There is no buffer task, and no deadline was given to measure one.")
    variance = sum((t.variance for t in chain), Fraction(0))
    if variance:
        spread = math.sqrt(variance)
        note(f"Three-point estimates: expected {show_length(end)} days, standard deviation {spread:.2f} on the critical path. About 50% chance to finish within {show_length(end)}, 80% within {float(end) + 0.8416 * spread:.1f}, 95% within {float(end) + 1.6449 * spread:.1f} working days.")
        if args.deadline and begin and args.deadline >= begin:
            chance = 0.5 * (1 + math.erf((calendar.between(begin, args.deadline) - float(end)) / spread / math.sqrt(2)))
            note(f"Chance to meet the deadline: about {chance:.0%}. This is too friendly: it looks at one path and treats the tasks as independent.")
    ends = [t for t in tasks.values() if not t.followers]
    if len(ends) > 1 and any(t.links for t in tasks.values()):
        loose = [t for t in ends if t.early_finish < end]
        if loose:
            plan.finding("LOW", "open-end", loose[0], f"Nothing depends on {', '.join(t.label() for t in loose[:8])}{' ...' if len(loose) > 8 else ''}. If the project needs them, link them to a later task or the final milestone; otherwise a delay there stays invisible.")
    overload(plan, calendar, days)


def dates_against_links(plan, calendar):
    """Written dates that contradict the dependencies."""
    for task, links in plan.written:
        for before, kind, lag in links:
            other = plan.everything[before]
            one, two = {"FS": (other.finish, task.start), "SS": (other.start, task.start), "FF": (other.finish, task.finish), "SF": (other.start, task.finish)}[kind]
            if not one or not two:
                continue
            strict = kind == "FS" and other.duration != 0 and task.duration != 0
            needed = one
            if strict and lag >= 0:
                needed = calendar.next(one + datetime.timedelta(1))
            if lag > 0:
                needed = calendar.table(needed, math.ceil(lag) + 1)[-1]
            if lag >= 0 and two < needed and not (strict and two == one and not calendar.works(one)):
                verb = {"FS": ("finishes", "starts"), "SS": ("starts", "starts"), "FF": ("finishes", "finishes"), "SF": ("starts", "finishes")}[kind]
                same_day = kind == "FS" and two == one and not lag  # short tasks can share a day
                plan.finding("MEDIUM" if same_day else "HIGH", "date-against-dependency", task, f"{task.label()} {verb[1]} on {two}, but {other.label()}, on which it depends{'' if kind == 'FS' else ' (' + kind + ')'}, {verb[0]} on {one}"
                             + (f" and {show_length(lag)} working day{'s' if lag != 1 else ''} must pass" if lag else "") + f". Earliest possible: {needed}.")


def responsibility(plan, missing):
    tasks = list(plan.tasks.values())
    alone = [t for t in tasks if not t.owners and t.duration != 0]
    if alone and len(alone) < len(tasks):
        plan.finding("MEDIUM", "no-owner", alone[0], f"{len(alone)} task{'s have' if len(alone) > 1 else ' has'} no owner: {', '.join(t.label() for t in alone[:8])}{' ...' if len(alone) > 8 else ''}. Nobody will report when it slips.")
    elif alone:
        plan.report.note("No task has an owner, so workload was not checked.")
    if missing:
        plan.finding("MEDIUM", "no-duration", missing[0], f"{len(missing)} task{'s have' if len(missing) > 1 else ' has'} neither a duration nor both dates: {', '.join(t.label() for t in missing[:8])}{' ...' if len(missing) > 8 else ''}. The finish of the project is a guess until these are estimated.")


def overload(plan, calendar, days):
    """People who are booked for more than one full task on the same working day."""
    load = defaultdict(lambda: defaultdict(list))
    for task in plan.tasks.values():
        if not task.owners or task.percent == 100 or task.duration == 0:  # a milestone takes nobody's time
            continue
        if task.start and task.finish and task.finish >= task.start:
            if (task.finish - task.start).days > 4000:
                continue
            span = [task.start + datetime.timedelta(i) for i in range((task.finish - task.start).days + 1)]
            span = [d for d in span if calendar.works(d)]
        elif days and task.duration:
            span = days[math.floor(task.early):math.ceil(task.early_finish)]
        elif days is None and not plan.broken and task.duration:
            span = range(math.floor(task.early), math.ceil(task.early_finish))
        else:
            continue
        for owner, units in task.owners:
            for day in span:
                load[owner][day].append((task, units))
    for owner, booked in load.items():
        over = {day: items for day, items in booked.items() if sum(u for _, u in items) > 100}
        if not over:
            continue
        first = min(over)
        clash = over[first]
        involved = list(dict.fromkeys(t.label() for items in over.values() for t, _ in items))
        shown = first if isinstance(first, datetime.date) else f"working day {first + 1}"
        source = "" if plan.dates_known else " (at the earliest dates)"
        peak = max(sum(u for _, u in items) for items in over.values())
        plan.finding("MEDIUM", "overbooked", clash[0][0], f"{owner} is booked up to {peak}% on {len(over)} working day{'s' if len(over) > 1 else ''}{source}, first on {shown}. Tasks: {', '.join(involved[:6])}{' ...' if len(involved) > 6 else ''}. Move one within its float, share it, or expect a later finish.")


def weekdays(text):
    found = set()
    for part in text.lower().split(","):
        match = re.fullmatch(r"\s*([a-z]{3})[a-z]*\s*(?:-\s*([a-z]{3})[a-z]*)?\s*", part)
        if not match or match[1] not in DAYS or match[2] and match[2] not in DAYS:
            raise argparse.ArgumentTypeError(f"'{text}' is not a list such as mon-fri or sun-thu")
        day, last = DAYS[match[1]], DAYS[match[2] or match[1]]
        found.add(day)
        while day != last:
            day = (day + 1) % 7
            found.add(day)
    return tuple(sorted(found))


def main():
    parser = argparse.ArgumentParser(description="Critical path, float, impossible dates, circular dependencies, and overbooked people in a task list (.csv, .xlsx, .json, Markdown table).")
    parser.add_argument("plan", help="the task list")
    parser.add_argument("--start", type=datetime.date.fromisoformat, metavar="YYYY-MM-DD", help="first day of the project (default: earliest start in the plan)")
    parser.add_argument("--deadline", type=datetime.date.fromisoformat, metavar="YYYY-MM-DD", help="the day it has to be finished")
    parser.add_argument("--holidays", metavar="FILE", help="file with the days off, one date per line")
    parser.add_argument("--workdays", dest="weekdays", type=weekdays, default=(0, 1, 2, 3, 4), metavar="DAYS", help="such as mon-fri (default) or sun-thu")
    parser.add_argument("--hours", type=int, default=8, help="hours in a working day, for durations in hours (default: 8)")
    parser.add_argument("--date-order", choices=("dmy", "mdy"), help="how to read 03/04/2026 (default: decide from the column)")
    parser.add_argument("--sheet", help="sheet of the workbook")
    parser.add_argument("--all", action="store_true", help="show every task in the table")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    if not 0 < args.hours <= 24:
        parser.error("--hours must be 1 to 24")
    report = apei_report.Report("schedule-check", "task")
    try:
        check(args.plan, args, report)
    except TableError as error:
        report.skip(args.plan, str(error))
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
