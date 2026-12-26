#!/usr/bin/env python3
"""Checks whether notebooks still produce what they show, and what their outputs give away.

    check_notebooks.py                         every notebook in the project
    check_notebooks.py analysis.ipynb          one notebook
    check_notebooks.py --base main             only cells that this branch added or changed

Reads .ipynb files (nbformat 3 and 4), Databricks source files, and Jupytext .py files. It runs nothing
and never prints a value from an output. Standard library only, Python 3.10 or newer.

Exit codes: 0 = checked, no HIGH finding, 1 = HIGH finding (or MEDIUM with --strict), 2 = not checked.
"""

import argparse
import ast
import builtins
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apei_report  # noqa: E402
from cell_names import Names, changed_in_place  # noqa: E402
from notebook_cells import NotebookError, is_script_notebook, python_of, read_ipynb, read_script  # noqa: E402
from sensitive import personal_in, secret_in  # noqa: E402

LIMIT = 300_000_000
KNOWN = set(dir(builtins)) | {
    "get_ipython", "display", "In", "Out", "_", "__", "___", "_i", "_ii", "_iii", "_oh", "_ih", "_dh", "exit", "quit", "__IPYTHON__", "__name__", "__doc__", "__builtins__", "__annotations__",
    "spark", "sc", "sqlContext", "sqlCtx", "dbutils", "displayHTML", "sql", "table", "udf", "getArgument", "mssparkutils", "notebookutils", "session",  # Databricks, Fabric, Synapse, Snowflake
    "unicode", "xrange", "raw_input", "reduce", "basestring", "long", "unichr", "execfile", "file", "cmp", "reload", "buffer", "apply", "coerce", "intern"}  # Python 2
PYLAB = {"plot", "figure", "np", "plt", "numpy", "pylab", "show", "title", "xlabel", "ylabel", "hist", "scatter", "imshow", "subplot", "legend", "array", "arange", "linspace", "zeros", "ones", "sin", "cos",
         "pi", "exp", "sqrt", "random", "rand", "randn", "mean", "axis", "ylim", "xlim", "grid", "matplotlib", "figsize", "colorbar", "contour", "subplots", "savefig", "bar", "log", "dot", "sum"}
HOME = re.compile(r"(?<![\w.])(?:/Users/|/home/|[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+)([A-Za-z0-9][\w .-]{0,40}?)(?=[\\/])")
DRIVE = re.compile(r"^[A-Za-z]:[\\/](?![\\/])")
NOT_A_PERSON = {"user", "users", "username", "your_username", "yourname", "name", "you", "me", "jovyan", "ubuntu", "ec2-user", "sagemaker-user", "jupyter", "runner", "vscode", "root", "app", "shared", "public", "foo",
                "user1", "admin", "docker", "codespace", "studio-lab-user", "trusted-service-user", "conda", "circleci", "airflow", "dbt", "spark", "ray", "gitpod", "colab", "kaggle", "runneradmin", "azureuser"}
EVERY_VARIABLE = re.compile(r"\benviron\(\{|['\"]PATH['\"]: ['\"]|^PATH=", re.M)
SEEDS = {"seed", "manual_seed", "manual_seed_all", "set_seed", "seed_everything", "set_random_seed", "RandomState", "PRNGKey", "key", "fix_seed", "seed_all"}
RANDOM = re.compile(r"^(?:(?:np|numpy)\.random\.(?!seed|RandomState|SeedSequence|Generator|get_state|set_state)\w+|random\.(?:random|randint|choice|choices|shuffle|sample|uniform|gauss|normalvariate|randrange)|"
                    r"torch\.(?:rand|randn|randint|randperm|normal|bernoulli|multinomial)|tf\.random\.(?!set_seed|Generator)\w+)$")


class Checked:
    """One notebook with what was found out about its cells."""

    def __init__(self, name, book, text):
        self.name, self.book, self.text = name, book, text
        self.code = {}
        for cell in book.code():
            if (cell.language or book.language).lower() in ("python", "ipython", "python3"):
                self.code[cell.number] = python_of(cell.source)

    def cells(self):
        return [(cell, self.code[cell.number]) for cell in self.book.code() if cell.number in self.code]


def label(cell):
    return f"cell {cell.number}" + (f" (In [{cell.count}])" if isinstance(cell.count, int) else "")


def is_empty(cell):
    return not any(line.strip() and not line.strip().startswith("#") for line in cell.source.split("\n"))


def failed(cell):
    """The error output of a cell, or None."""
    return next((o for o in cell.outputs if o.get("output_type") in ("error", "pyerr")), None)


def expected_error(cell):
    return "raises-exception" in cell.tags


# ---------------------------------------------------------------- order

def check_order(add, book):
    cells = [c for c in book.code() if not is_empty(c)]
    counted = [c for c in cells if isinstance(c.count, int) and c.count > 0]
    if not counted:
        return
    pairs = [(a, b) for a, b in zip(counted, counted[1:]) if b.count <= a.count]
    if pairs:
        above, below = pairs[0]
        where = "place" if len(pairs) == 1 else "places"
        add("MEDIUM", "out-of-order", below, f"The cells did not run from top to bottom: {label(below)} stands below {label(above)}, and there {'is' if len(pairs) == 1 else 'are'} {len(pairs)} such {where} "
            f"in {len(counted)} cells. The outputs come from an order that the file does not show. Restart the kernel, run all, and save.")
    elif counted[0].count != 1 or counted[-1].count != len(counted):
        add("LOW", "not-a-fresh-run", counted[0], f"{len(counted)} cells carry numbers up to In [{counted[-1].count}]: some were run again, changed, or deleted. Restart, run all, and save, so that the outputs belong to this code.")
    last = max(cells.index(c) for c in counted)
    never = [c for c in cells[:last] if not isinstance(c.count, int) or c.count <= 0]
    if never:
        add("MEDIUM", "never-ran", never[0], f"{'Cell' if len(never) == 1 else 'Cells'} {', '.join(str(c.number) for c in never[:6])}{' and more' if len(never) > 6 else ''} did not run in the session that made the outputs below. "
            "Either the code was changed afterwards or it was skipped. Run all, or delete it.")


def check_stale(add, checked, names):
    """Outputs that were made from a value which the order on the page does not give."""
    ran = {c.number: c.count for c, _ in checked.cells() if isinstance(c.count, int) and c.count > 0}
    cells = {c.number: c for c, _ in checked.cells()}
    if len(set(ran.values())) != len(ran):
        return  # numbers appear twice: several sessions, so nothing can be said about time
    older, other_order, told = {}, 0, set()
    changes = {number: changed_in_place(code.tree) for number, code in ((c.number, code) for c, code in checked.cells()) if number in ran and code.tree}
    imports = (ast.Import, ast.ImportFrom)
    for number, found in names.items():
        for name, line in found.uses.items() if number in ran else ():
            above = [n for n in names if n < number and name in names[n].binds]
            if not above or above[-1] not in ran:
                continue
            maker = above[-1]
            made = names[maker].binds[name]
            between = [n for n in names if n > number and n in ran and name in names[n].binds and ran[maker] < ran[n] < ran[number] and ast.dump(names[n].binds[name]) != ast.dump(made)
                       and not (isinstance(made, imports) and isinstance(names[n].binds[name], imports))]
            if between:
                source = cells[max(between, key=lambda n: ran[n])]
                other_order += 1
                if other_order <= 4:
                    add("HIGH", "output-from-other-order", cells[number], f"{label(cells[number])} used `{name}` as {label(source)} had left it, which stands further down. From top to bottom it gets the value of cell {maker}, "
                        "so the output shown is not what this notebook gives. Run all, and read the results again.", line)
                break
            later = [n for n in names if n > number and name in changes.get(n, ()) and ran[maker] < ran[n] < ran[number]]
            if later and cells[number].outputs and name not in told and not isinstance(made, imports):
                told.add(name)
                add("MEDIUM", "output-from-other-order", cells[number], f"{label(cells[number])} ran after {label(cells[later[0]])}, which stands further down and changes `{name}` in place. From top to bottom `{name}` does not have that change yet, so the output can be another one. Run all, and read the result again.", line)
                break
            if ran[maker] > ran[number] and cells[number].outputs and not isinstance(made, imports):
                older.setdefault((maker, name), []).append((cells[number], line))
                break
    for number, (maker, name, line) in inherited(ran, names, cells, imports).items():
        if cells[number].outputs and all(cell.number != number for users in older.values() for cell, _ in users):
            older.setdefault((maker, name), []).append((cells[number], line))
    for (maker, name), users in older.items():
        cell, line = users[0]
        shown = ", ".join(str(c.number) for c, _ in users[:6]) + (" and more" if len(users) > 6 else "")
        add("MEDIUM", "older-than-its-input", cell, f"{label(cell) if len(users) == 1 else 'cells ' + shown} {'shows an output' if len(users) == 1 else 'show outputs'} from before {label(cells[maker])} set `{name}` for the last time. Run all, and check whether the results change.", line)


def inherited(ran, names, cells, imports):
    """{cell: (maker, name, line)} for cells that use a result which a cell in between made from an old value:
    `rate = 0.2` was changed and run again, `total = 100 * rate` was not, and `print(total)` shows the old total."""
    old = {}
    for number, found in names.items():
        for name, line in found.uses.items() if number in ran else ():
            above = [n for n in names if n < number and name in names[n].binds]
            if not above or above[-1] not in ran:
                continue
            maker, made = above[-1], names[above[-1]].binds[name]
            if isinstance(made, (*imports, ast.FunctionDef, ast.ClassDef)):
                continue
            if ran[maker] > ran[number]:
                old[number] = (maker, name, line)
                break
            if maker in old and ran[old[maker][0]] > ran[number]:
                old[number] = (*old[maker][:2], line)
                break
    return old


# ---------------------------------------------------------------- names

def check_names(add, checked):
    names, unknown_from = {}, None
    everywhere, first = set(), {}
    for cell, code in checked.cells():
        if code.tree is None:
            words = set(re.findall(r"[^\W\d]\w*", cell.source))
            for word in words:
                first.setdefault(word, cell.number)
            unknown_from = unknown_from or (cell.number if re.search(r"^[ \t]*%?run\b|import \*", cell.source, re.M) else None)
            continue
        found = names[cell.number] = Names(code.tree)
        for name in code.binds:
            found.binds.setdefault(name, code.tree)
            found.uses.pop(name, None)
        if code.local:
            found.binds = {}
        for name in found.binds:
            first.setdefault(name, cell.number)
        everywhere |= found.guarded
        if (found.star or code.unknown) and unknown_from is None:
            unknown_from = cell.number
    if unknown_from is None and checked.book.version[0] == 3:
        everywhere |= PYLAB  # these were started with `--pylab`
    if not checked.book.has_outputs:
        everywhere.add("__file__")
    first_later = {}
    seen, cells, reported = set(), {c.number: c for c, _ in checked.cells()}, 0
    late, missing = [], []
    for number, found in names.items():
        cell = cells[number]
        if failed(cell) or expected_error(cell):
            continue
        for name, line in found.uses.items():
            if name in KNOWN or name in everywhere or name in seen or first.get(name, 10 ** 9) < number:
                continue
            if unknown_from is not None and unknown_from <= number:
                continue
            seen.add(name)
            if name in first and first[name] != number:
                late.append((cell, name, line, cells.get(first[name])))
            elif unknown_from is None:
                missing.append((cell, name, line, name in first))
        for name, line in found.later.items():
            if unknown_from is None and name not in KNOWN and name not in everywhere and name not in seen and name not in first and name not in found.binds:
                seen.add(name)
                first_later[name] = (cell, line)
    ran = lambda cell: isinstance(cell.count, int) and cell.count > 0
    pairs = {}
    for cell, name, line, maker in late:
        pairs.setdefault((cell.number, maker.number), []).append((cell, name, line, maker))
    for items in list(pairs.values())[:6]:
        cell, _, line, maker = items[0]
        sure = any(ran(cell) and name not in names[cell.number].maybe for _, name, _, _ in items)
        add("HIGH" if sure else "MEDIUM", "used-before-defined", cell, f"{join_names([i[1] for i in items])} {'is' if len(items) == 1 else 'are'} used in {label(cell)} and first set in {label(maker)}, further down. "
            f"Restart and run all stops here with a NameError. Move the cell that sets {'it' if len(items) == 1 else 'them'} up.", line)
    groups = {}
    for cell, name, line, itself in missing:
        groups.setdefault((cell.number, ran(cell) and name not in names[cell.number].maybe), []).append((cell, name, line, itself))
    for (_, proven), items in list(groups.items())[:6]:
        cell, _, line, _ = items[0]
        shown, itself = join_names([i[1] for i in items]), all(i[3] for i in items)
        one = len(items) == 1
        if proven:
            add("HIGH", "lost-definition", cell, f"{shown} {'is' if one else 'are'} set nowhere {'above' if itself else 'in this notebook'}, but the cell ran, so {'it' if one else 'they'} came from a cell that is gone or from a startup file on that computer. Nobody can repeat the result until that code is in the notebook.", line)
        else:
            add("MEDIUM", "undefined-name", cell, f"{shown} {'is' if one else 'are'} used here{' before this cell sets ' + ('it' if one else 'them') if itself else ' and set nowhere in this notebook'}: run all stops with a NameError.", line)
    for name, (cell, line) in list(first_later.items())[:4]:
        add("MEDIUM", "undefined-name", cell, f"A function here uses `{name}`, and nothing in this notebook sets it: the first call fails with a NameError.", line)
    reported += sum(len(items) for items in list(pairs.values())[6:]) + sum(len(items) for items in list(groups.values())[6:])
    if reported:
        add("LOW", "undefined-name", None, f"{reported} more names are used without a definition above them.")
    return names


def join_names(names):
    return ", ".join(f"`{n}`" for n in names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def check_syntax(add, checked):
    broken = [(cell, code) for cell, code in checked.cells() if code.tree is None]
    if broken and sum(bool(re.search(r"^[ \t]*print\s+[^\s(=]|\bexcept \w+, \w+:", cell.source, re.M)) for cell, _ in broken) >= max(1, len(broken) / 2):
        add("MEDIUM", "python-2", broken[0][0], f"This notebook is written for Python 2 ({len(broken)} {'cell does' if len(broken) == 1 else 'cells do'} not parse in Python 3). No current kernel can run it. Convert it, or say in the first cell that it is kept as a record.")
        return False
    for cell, code in broken[:3]:
        if not failed(cell) and not expected_error(cell):
            add("MEDIUM", "does-not-parse", cell, f"This cell is not valid Python ({code.error.msg}), so run all stops here.", code.error.lineno or 1)
    return True


# ---------------------------------------------------------------- outputs

def output_texts(output):
    """(where, text) for what a person can read in an output."""
    kind = output.get("output_type")
    join = lambda v: "".join(x for x in v if isinstance(x, str)) if isinstance(v, list) else v if isinstance(v, str) else json.dumps(v) if v is not None else ""
    if kind == "stream":
        yield join(output.get("text"))
    elif kind in ("error", "pyerr"):
        yield join(output.get("evalue"))
        yield re.sub(r"\x1b\[[\d;]*m", "", "\n".join(t for t in output.get("traceback") or [] if isinstance(t, str)))
    else:
        data = output.get("data") if isinstance(output.get("data"), dict) else output
        readable = [k for k in data if k in ("text/plain", "text/markdown", "text/latex", "text", "html", "text/html") or k.startswith("application/") and "json" in k and "vnd.plotly" not in k and "widget" not in k]
        if "text/html" in readable and "text/plain" in readable:
            readable.remove("text/plain")
        for key in readable:
            text = join(data[key])
            yield re.sub(r"<(?:script|style)\b.*?</(?:script|style)>|<[^>]{0,2000}>", " ", text, flags=re.S | re.I) if "html" in key else text


def check_outputs(add, checked):
    book, people, places, sizes, told = checked.book, {}, [], [], set()
    for cell in book.code():
        error = failed(cell)
        if error and not expected_error(cell):
            name = str(error.get("ename") or "error")
            if name in ("KeyboardInterrupt", "SystemExit"):
                add("LOW", "error-in-output", cell, f"{label(cell)} was stopped by hand ({name}), so its output is not complete.")
            else:
                add("MEDIUM", "error-in-output", cell, f"{label(cell)} ends with {re.sub(r'[^A-Za-z0-9_.]', '', name)[:60]}, and run all stops there. Fix or delete the cell. If the error is the point, give the cell the tag `raises-exception`.")
        size, home = 0, False
        for output in cell.outputs:
            for text in output_texts(output):
                size += len(text)
                text = text[:2_000_000]
                if EVERY_VARIABLE.search(text) and "HOME" in text and "environment" not in told:
                    told.add("environment")
                    add("MEDIUM", "environment-in-output", cell, f"The output of {label(cell)} lists the environment variables of the computer. Passwords stand there under names that no pattern knows, so read it, replace what is secret, and clear the output.")
                if found := secret_in(text):
                    add("HIGH", "secret-in-output", cell, f"The output of {label(cell)} shows a live-looking credential ({found}). Replace it at its provider first, because it is in the file and maybe in the git history. Then clear the output.")
                for kind, values in personal_in(text).items():
                    entry = people.setdefault(kind, [cell, set(), set()])
                    entry[1].update(values)
                    entry[2].add(cell.number)
                home = home or any(m.group(1).lower() not in NOT_A_PERSON for m in HOME.finditer(text))
        if home:
            places.append(cell)
        sizes.append((cell_size(cell), cell))
    for kind, (cell, values, where) in people.items():
        many = len(values) > 2 or kind not in ("e-mail address", "phone number")
        plural = kind if len(values) == 1 else kind + ("es" if kind.endswith("ss") else "s")
        add("MEDIUM" if many else "LOW", "personal-data-in-output", cell, f"The outputs show {len(values)} {plural} (cell {', '.join(map(str, sorted(where)[:5]))}). A saved output is a copy of the data that no deletion request reaches. "
            "Show counts or drop the column, clear the output, and look at the git history too.")
    if places:
        add("LOW", "home-path-in-output", places[0], f"{len(places)} {'output shows' if len(places) == 1 else 'outputs show'} a path in somebody's home folder, which gives the account name away and usually comes from a warning or an error.")
    total = sum(size for size, _ in sizes)
    if total >= 1_000_000:
        size, cell = max(sizes, key=lambda s: s[0])
        add("MEDIUM" if total >= 10_000_000 else "LOW", "large-output", cell, f"The outputs take {total / 1e6:.1f} MB, {size / 1e6:.1f} MB of it in {label(cell)}. Every rerun adds that to the repository for good. Save large results outside git, plot fewer points, or strip outputs on commit.")


def cell_size(cell):
    return sum(len(json.dumps(o)) for o in cell.outputs) if cell.outputs else 0


# ---------------------------------------------------------------- code

def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def check_code(add, checked):
    seeded, random, installs, paths, keys = False, None, [], [], set()
    for cell, code in checked.cells():
        strings = [(line, text) for line, text in code.shell]
        for node in ast.walk(code.tree) if code.tree else ():
            if isinstance(node, ast.Call):
                name = dotted(node.func)
                last = name.rsplit(".", 1)[-1]
                seeded = seeded or last in SEEDS and (last != "key" or "random" in name) or last == "default_rng" and bool(node.args or node.keywords)
                if random is None and RANDOM.match(name) and not (last == "default_rng" and (node.args or node.keywords)):
                    random = (cell, node.lineno, name)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.append((node.lineno, node.value))
        for line, text in strings:
            home = HOME.search(text)
            if home and home.group(1).lower() not in NOT_A_PERSON and not re.search(r"[<{$]", home.group()):
                paths.append((cell, line, "a home folder"))
            elif DRIVE.match(text) and len(text) < 300 and "\n" not in text:
                paths.append((cell, line, "a drive letter"))
            if found := secret_in(text):
                keys.add(cell.number)
                add("HIGH", "secret-in-code", cell, f"A live-looking credential ({found}) stands in the code. Replace it at its provider, then read it from the environment or `getpass`.", line)
        for line, command in code.shell:
            loose = unpinned(command)
            if loose:
                installs.append((cell, line, loose, command.startswith("!") and not re.match(r"!\s*(?:\{sys\.executable\}|\$\{?sys|python3? -m)", command)))
    check_text_for_keys(add, checked, keys)
    if paths:
        cell, line, what = paths[0]
        add("MEDIUM", "path-of-one-machine", cell, f"The code reads or writes a path with {what}{f' ({len(paths)} times)' if len(paths) > 1 else ''}, so it runs on one computer only. Use a path relative to the notebook, or a setting in the first cell.", line)
    if installs:
        cell, line, packages, shell = installs[0]
        packages = list(dict.fromkeys(p for _, _, found, _ in installs for p in found))
        wrong = " `!pip` can also install into another Python than the one of the kernel; `%pip` does not." if shell else ""
        add("LOW", "install-without-version", cell, f"{', '.join(f'`{p}`' for p in packages[:5])}{' and more' if len(packages) > 5 else ''} {'is' if len(packages) == 1 else 'are'} installed without a version, so next year this is another program. Write `name==version`.{wrong}", line)
    if random and not seeded and checked.book.version[0] != 3:
        cell, line, name = random
        add("LOW", "no-seed", cell, f"`{name}` runs, and no cell sets a seed, so every run gives other numbers. Create one generator in the first cells, for example `rng = np.random.default_rng(0)`, and use it.", line)


def check_text_for_keys(add, checked, known):
    """Markdown cells, comments, and cells in another language, such as `%%bash`."""
    for cell in checked.book.cells:
        found = secret_in(cell.source) if cell.number not in known else ""
        if found:
            known.add(cell.number)
            line = next((n for n, text in enumerate(cell.source.split("\n"), 1) if secret_in(text)), 1)
            place = "code" if cell.kind == "code" else "text"
            add("HIGH", "secret-in-code", cell, f"A live-looking credential ({found}) stands in the {place}. Replace it at its provider, then take it out of the file, and look at the git history.", line)


def unpinned(command):
    match = re.match(r"[!%]\s*(?:\{?\$?\{?sys\.executable\}?\s+-m\s+|python3?\s+-m\s+|uv\s+)?pip3?\s+install\s+(.*)$", command)
    if not match:
        return []
    words, result, skip = re.split(r"\s+", re.sub(r"\s[#|>&;].*$|2>.*$", "", " " + match.group(1)).strip()), [], False
    for word in words:
        word = word.strip("'\"")
        if skip:
            skip = False
        elif word in ("-r", "-c", "-e", "-f", "-i", "-t", "--index-url", "--extra-index-url", "--find-links", "--target", "--requirement", "--constraint", "--editable"):
            skip = True
        elif re.fullmatch(r"[A-Za-z][\w.-]*(?:\[[\w,.-]+\])?", word) and "." not in word[-5:] and word not in ("pip", "setuptools", "wheel"):
            result.append(word)
    return result


# ---------------------------------------------------------------- metadata

def check_metadata(add, checked):
    book, major = checked.book, checked.book.version[0]
    if major is None:
        return
    spec = book.metadata.get("kernelspec") if isinstance(book.metadata.get("kernelspec"), dict) else {}
    info = book.metadata.get("language_info") if isinstance(book.metadata.get("language_info"), dict) else {}
    name, one, two = str(spec.get("name") or ""), str(spec.get("language") or "").lower(), str(info.get("name") or "").lower()
    plain = lambda language: re.sub(r"^i(?=python)|\d+$", "", language)
    if one and two and plain(one) != plain(two) and {plain(one), plain(two)} != {"c++", "c"} and not {one, two} & {"scala", "sql", "pyspark"}:
        add("MEDIUM", "kernel-mismatch", None, f"The metadata names a {one} kernel (`kernelspec`) and {two} code (`language_info`). Tools pick one of them. Open the notebook, choose the right kernel, and save.")
    elif name and plain(one or two or "python") == "python" and not re.fullmatch(r"python\d?|python3\.\d+|ipython|conda_\w+|conda-env-\w+-py|(?:py)?spark\w*|\.?venv|base|synapse_\w+|\w*sagemaker\w*", name) and not re.search(r"[-_]kernel$|spark|sage|xeus|xpython|pyodide|databricks|colab|deno", name):
        add("LOW", "private-kernel", None, "The notebook asks for a kernel that only its author has registered. Another computer asks for a kernel, and `jupyter nbconvert --execute` stops with `NoSuchKernel`. Save it with the kernel name `python3`.")
    widgets = book.metadata.get("widgets")
    if isinstance(widgets, dict) and widgets:
        state = widgets.get("application/vnd.jupyter.widget-state+json")
        if not isinstance(state, dict) or "state" not in state:
            add("MEDIUM", "broken-widget-state", None, "`metadata.widgets` has no `state`, so GitHub and nbconvert refuse to show the notebook. Clear the outputs, or delete `metadata.widgets`.")
    ids = [c.id for c in book.cells if c.id]
    if len(ids) != len(set(ids)):
        add("LOW", "duplicate-cell-id", None, "Two cells have the same id, which happens when a cell is copied by a tool. Diffs and comments then point to the wrong cell. Save the notebook once in Jupyter to renew the ids.")


# ---------------------------------------------------------------- files

def check_file(report, name, text, added):
    if name.endswith(".ipynb"):
        if not text.strip():
            report.skip(name, "the file is empty", incomplete=False)
            return
        if text.startswith("version https://git-lfs"):
            report.skip(name, "a Git LFS pointer; fetch the file with `git lfs pull`")
            return
        if re.search(r"^<{7} |^>{7} ", text, re.M) and re.search(r"^={7}$", text, re.M):
            report.checked += 1
            report.add("HIGH", "conflict-in-notebook", name, 0, "Merge conflict markers are in the file, so Jupyter cannot open it. Take one side with `git checkout --ours` or `--theirs`, or merge with nbdime, then run all.")
            return
        try:
            book = read_ipynb(text)
        except json.JSONDecodeError as error:
            report.checked += 1
            report.add("HIGH", "not-json", name, error.lineno, "The file is not valid JSON, so Jupyter cannot open it. It was probably edited by hand or cut off. Restore it from git.")
            return
        except (NotebookError, RecursionError) as error:
            report.skip(name, str(error))
            return
    else:
        book = read_script(text)
    report.checked += 1
    checked = Checked(name, book, text)

    def add(severity, rule, cell, message, line=None):
        start, end = (cell.start, cell.end) if cell else (1, 10 ** 9)
        if added is not None and not any(start <= n <= end for n in added):
            return
        shown = min(cell.at(line), cell.end) if cell and line else cell.line if cell else 0
        reason = apei_report.allow_reason(cell.source.split("\n"), line or 1) if cell else ""
        report.add(severity, rule, name, shown, message[0].upper() + message[1:] if not cell or re.search(rf"\bcells? {cell.number}\b", message, re.I) else f"C{label(cell)[1:]}: {message}",
                   allow_in=["# apei-allow: " + reason] * max(shown, 1) if reason else None)
    if book.has_outputs:
        check_order(add, book)
        check_outputs(add, checked)
        check_metadata(add, checked)
        if not any(isinstance(c.count, int) for c in book.code()):
            report.unnumbered = [*getattr(report, "unnumbered", ()), name]
    if not checked.code:
        check_text_for_keys(add, checked, set())
    if checked.code and check_syntax(add, checked):
        names = check_names(add, checked)
        if book.has_outputs:
            check_stale(add, checked, names)
        check_code(add, checked)


def scan(args, report):
    target = Path(args.path)
    if not target.exists():
        report.skip(args.path, "no such file or folder")
        return report.finish(args)
    root = target.parent if target.is_file() else target
    names = [target.name] if target.is_file() else [n for n in apei_report.walk(root, args.exclude) if n.endswith((".ipynb", ".py")) and ".ipynb_checkpoints/" not in n]
    added = None
    if args.base:
        added = apei_report.added_lines(root, args.base)
        if added is None:
            report.skip(args.path, f"git cannot compare with {args.base}")
            return report.finish(args)
        names = [n for n in names if n in added]
    for name in names:
        text = apei_report.read_text(root / name, LIMIT)
        shown = args.path if target.is_file() else name
        if text is None:
            if name.endswith(".ipynb") or target.is_file():
                report.skip(shown, "not readable as text, or larger than 300 MB")
        elif name.endswith(".ipynb") or is_script_notebook(text):
            check_file(report, shown, text, added.get(name) if added is not None else None)
        elif target.is_file():
            report.skip(shown, "a Python file without cell marks; use a linter for it")
    if names := getattr(report, "unnumbered", None):
        report.note(f"{len(names)} {'notebook has' if len(names) == 1 else 'notebooks have'} outputs without run numbers, such as {names[0]}, so nothing can be said about their order or age.")
    if not args.base and not report.checked and not report.skipped:
        report.note("No notebook found: neither .ipynb nor .py files with cell marks.")
    return report.finish(args)


def main():
    parser = argparse.ArgumentParser(description="Checks notebooks for results that a fresh run would not give, names whose definition was deleted, errors, credentials and personal data in outputs, and paths of one computer.")
    parser.add_argument("path", nargs="?", default=".", help="project, folder, or notebook (default: .)")
    parser.add_argument("--base", help="only judge cells added or changed since this branch or commit")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    return scan(args, apei_report.Report("notebook-check", "notebook"))


if __name__ == "__main__":
    apei_report.run(main)
