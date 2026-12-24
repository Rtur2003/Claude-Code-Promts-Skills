"""Tests for plugins/apei-data/skills/split-check. Tables are made here with fixed seeds."""

import ast
import csv
import gzip
import json
import os
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notebook_check import book, code, load
from test_scripts import ROOT, TempCase, call_main, write

tool = load("split-check", "check_split.py")
source = sys.modules["leak_source"]
tables = sys.modules["split_tables"]
HEAD = ["x1", "x2", "city", "y"]


def rows(count, seed=1):
    r = random.Random(seed)
    return [[f"{r.gauss(0, 1):.5f}", f"{r.gauss(5, 2):.4f}", r.choice("abcd"), r.choice(["yes", "no"])] for _ in range(count)]


class SplitCase(TempCase):
    def table(self, name, data, head=HEAD):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with (gzip.open(path, "wt", encoding="utf-8", newline="") if name.endswith(".gz") else open(path, "w", encoding="utf-8", newline="")) as file:
            csv.writer(file).writerows([head, *data])
        return path

    def check(self, train, test, *args, head=HEAD, test_head=None):
        paths = self.table("my é data/train.csv", train, head), self.table("my é data/test.csv", test, test_head or head)
        code_, output = call_main(tool, *paths, "--format", "json", *args)
        self.output = output
        self.findings = json.loads(output)["findings"]
        return code_, {(f["severity"], f["rule"]) for f in self.findings}


class Rows(SplitCase):
    def test_clean_split(self):
        self.assertEqual(self.check(rows(600), rows(200, 2), "--target", "y"), (0, set()))

    def test_same_rows(self):
        train = rows(600)
        copies = [[f" {a}", b, c.upper(), y] for a, b, c, y in train[:20]]
        code_, found = self.check(train, rows(200, 2) + copies, "--target", "y")
        self.assertEqual((code_, found), (1, {("HIGH", "same-rows")}))
        self.assertIn("20 of 220 test rows (9.1%)", self.findings[0]["message"])
        self.assertEqual(self.findings[0]["line"], 202)
        self.assertNotIn(train[0][0], self.output)
        self.assertEqual(self.check(train, rows(400, 2) + copies[:1])[1], {("MEDIUM", "same-rows")})

    def test_without_a_target_it_is_not_a_pass(self):
        head = ["x1", "x2", "city", "churned"]  # no name that says "target"
        train, test = self.table("train.csv", rows(600), head), self.table("test.csv", rows(200, 2), head)
        code_, output = call_main(tool, train, test)
        lines = output.splitlines()
        self.assertEqual(code_, 2, output)
        self.assertIn("NOT A PASS", lines[0])
        self.assertTrue(lines[1].startswith("DID NOT RUN: target-copy") and "label-drift" in lines[1] and "--target" in lines[1], output)
        self.assertTrue(lines[2].startswith("NOT ASKED FOR: shared-group (--group) and future-in-training (--time)"), output)
        code_, output = call_main(tool, train, test, "--target", "churned")
        self.assertEqual((code_, "DID NOT RUN" in output), (0, False), output)
        code_, output = call_main(tool, train, test, "--no-target")
        self.assertEqual((code_, "DID NOT RUN" in output), (0, False), output)
        copies = self.table("test.csv", rows(200, 2) + rows(600)[:20], head)
        code_, output = call_main(tool, train, copies)
        self.assertEqual((code_, "DID NOT RUN" in output), (1, True))  # a leak in the rows is still a leak

    def test_too_few_labels_for_the_target_checks(self):
        code_, found = self.check(rows(40), rows(60, 2), "--target", "y")
        self.assertEqual((code_, found), (2, set()))
        self.assertIn("50 are needed", self.output)
        self.assertEqual(self.check(rows(60), rows(60, 2), "--target", "y"), (0, set()))

    def test_rows_that_are_equal_by_chance(self):
        r = random.Random(3)
        data = [[r.choice("ab"), r.choice("cd"), r.choice("ef"), r.choice(["yes", "no"])] for _ in range(800)]
        self.assertEqual(self.check(data[:600], data[600:])[1], {("LOW", "same-rows")})

    def test_other_label(self):
        train = rows(600)
        flipped = [[a, b, c, "no" if y == "yes" else "yes"] for a, b, c, y in train[:30]]
        self.assertIn(("MEDIUM", "same-row-other-label"), self.check(train, rows(200, 2) + flipped, "--target", "y")[1])

    def test_ids(self):
        numbered = lambda data, start: [[str(start + n * 7919 % 100_003), *row] for n, row in enumerate(data)]
        head = ["id", *HEAD]
        self.assertEqual(self.check(numbered(rows(600), 500_000), numbered(rows(200, 2), 500_000), head=head)[1], {("HIGH", "same-ids"), ("LOW", "row-id-as-feature")})
        counted = lambda data: [[str(n), *row] for n, row in enumerate(data)]
        self.assertEqual(self.check(counted(rows(600)), counted(rows(200, 2)), head=head)[1], {("LOW", "row-id-as-feature")})

    def test_sampling_keeps_the_same_rows(self):
        keys = tables.Keys(limit=1000)
        values = [tables.key([str(n)]) for n in range(8000)]
        for line, value in enumerate(values):
            keys.add(value, line)
        self.assertGreater(keys.part, 1)
        self.assertLessEqual(len(keys.lines), 1000)
        self.assertEqual(set(keys.lines), {v for v in values if keys.kept(v)})


class Groups(SplitCase):
    def test_named_group(self):
        head = ["patient_id", *HEAD]
        shared = lambda data, start: [[str(start + n % 60), *row] for n, row in enumerate(data)]
        self.assertEqual(self.check(shared(rows(600), 0), shared(rows(200, 2), 0), "--group", "patient_id", head=head)[1], {("HIGH", "shared-group")})
        self.assertIn(("MEDIUM", "maybe-shared-group"), self.check(shared(rows(600), 0), shared(rows(200, 2), 0), head=head)[1])
        self.assertEqual(self.check(shared(rows(600), 0), shared(rows(200, 2), 100), "--group", "patient_id", head=head)[1], set())
        self.assertEqual(self.check(shared(rows(600), 0), shared(rows(200, 2), 0), "--group", "nope", head=head)[0], 2)

    def test_time(self):
        head = ["day", *HEAD]
        dated = lambda data, first: [[f"2025-{first + n % 3:02}-{1 + n % 28:02}", *row] for n, row in enumerate(data)]
        self.assertEqual(self.check(dated(rows(600), 1), dated(rows(200, 2), 3), "--time", "day", head=head)[1], {("HIGH", "future-in-training")})
        self.assertEqual(self.check(dated(rows(600), 1), dated(rows(200, 2), 4), "--time", "day", head=head)[1], set())
        self.assertEqual(self.check(dated(rows(600), 1), dated(rows(200, 2), 1), head=head)[1], {("LOW", "maybe-future-in-training")})
        local = lambda data, month: [[f"{1 + n % 28:02}/{month:02}/2025", *row] for n, row in enumerate(data)]
        self.assertEqual(self.check(local(rows(600), 1), local(rows(200, 2), 2), "--time", "day", head=head)[0], 2)  # day or month first?
        self.assertEqual(self.check(local(rows(600), 1), local(rows(200, 2), 2), "--time", "day", "--time-format", "%d/%m/%Y", head=head), (0, set()))


class Text(SplitCase):
    words = "river stone market winter engine letter garden silver music window bridge forest planet copper shadow island".split()

    def sentences(self, count, seed):
        r = random.Random(seed)
        return [[" ".join(r.choice(self.words) for _ in range(30)), r.choice(["yes", "no"])] for _ in range(count)]

    def test_near_duplicates(self):
        train, test = self.sentences(300, 1), self.sentences(100, 2)
        self.assertEqual(self.check(train, test, head=["text", "y"])[1], set())
        changed = [[t.rsplit(" ", 1)[0] + " changed", y] for t, y in train[:12]]
        found = self.check(train, test + changed, head=["text", "y"])[1]
        self.assertEqual(found, {("MEDIUM", "near-duplicates")})
        self.assertIn("12 of 112", self.findings[0]["message"])

    def test_similarity_is_measured(self):
        base = " ".join(self.words * 2)
        close = tables.near_duplicates({1: base + " extra"}, [(9, base)])
        self.assertEqual(close[1][0], 9)
        self.assertGreater(close[1][1], 0.9)
        self.assertEqual(tables.near_duplicates({1: " ".join(reversed(self.words * 2))}, [(9, base)]), {})


class Target(SplitCase):
    def with_column(self, function, count=600, seed=1):
        return [[function(row, n), *row] for n, row in enumerate(rows(count, seed))]

    def features(self, function, name="extra"):
        return self.check(self.with_column(function), self.with_column(function, 200, 2), "--target", "y", head=[name, *HEAD])[1]

    def test_copy(self):
        self.assertEqual(self.features(lambda row, n: "1" if row[3] == "yes" else "0"), {("HIGH", "target-copy")})
        self.assertEqual(self.features(lambda row, n: row[2]), set())

    def test_almost(self):
        self.assertEqual(self.features(lambda row, n: ("1" if row[3] == "yes" else "0") if n % 300 else "1"), {("MEDIUM", "almost-the-target")})
        self.assertEqual(self.features(lambda row, n: str((10 if row[3] == "yes" else 0) + n % 9 + n / 1000)), {("MEDIUM", "almost-the-target")})

    def test_filled_after_the_outcome(self):
        self.assertEqual(self.features(lambda row, n: str(n % 40) if row[3] == "yes" else "", "refund_reason"), {("MEDIUM", "filled-for-one-label")})
        self.assertEqual(self.features(lambda row, n: str(n % 40) if n % 2 else ""), set())

    def test_numbers(self):
        r = random.Random(5)
        make = lambda count: [[f"{(v := r.uniform(10, 90)):.3f}", f"{v * 0.4536:.6f}", f"{r.random():.4f}"] for _ in range(count)]
        self.assertEqual(self.check(make(500), make(100), "--target", "kg", head=["lb", "kg", "z"])[1], {("HIGH", "target-copy")})

    def test_drift_and_labels(self):
        many = lambda count, share: [[a, b, c, "yes" if n % 100 < share else "no"] for n, (a, b, c, _) in enumerate(rows(count, share))]
        self.assertEqual(self.check(many(2000, 50), many(800, 10), "--target", "y")[1], {("MEDIUM", "label-drift")})
        self.assertEqual(self.check(many(2000, 50), many(800, 49), "--target", "y")[1], set())
        self.assertIn(("HIGH", "label-written-differently"), self.check(many(600, 50), [[a, b, c, y + "."] for a, b, c, y in many(200, 50)], "--target", "y")[1])
        self.assertIn(("MEDIUM", "label-not-in-training"), self.check(many(600, 50), [[a, b, c, "maybe"] for a, b, c, y in many(200, 50)], "--target", "y")[1])
        self.assertIn(("MEDIUM", "label-missing-in-test"), self.check(many(600, 50), many(200, 100), "--target", "y")[1])

    def test_row_id_that_follows_the_outcome(self):
        data = sorted(rows(1000), key=lambda row: row[3])
        numbered = [[str(n), *row] for n, row in enumerate(data)]
        random.Random(2).shuffle(numbered)
        self.assertIn(("MEDIUM", "id-tells-the-target"), self.check(numbered[:800], numbered[800:], "--target", "y", head=["id", *HEAD])[1])

    def test_columns(self):
        found = self.check([[*row, "1"] for row in rows(300)], rows(100, 2), head=[*HEAD, "closed_by"], test_head=HEAD)[1]
        self.assertIn(("MEDIUM", "different-columns"), found)


class Statistics(unittest.TestCase):
    def test_against_known_values(self):
        self.assertAlmostEqual(tables.auc([3, 4, 5], [1, 2, 3]), (8 + 0.5) / 9)
        self.assertAlmostEqual(tables.chi_square_p(3.841, 1), 0.05, delta=0.005)
        self.assertAlmostEqual(tables.chi_square_p(18.307, 10), 0.05, delta=0.001)
        self.assertEqual(tables.drift({"a": 50, "b": 50}, {"a": 100})[0], 0.5)


class Input(SplitCase):
    def test_formats(self):
        data = rows(300)
        self.table("a/train.csv.gz", data)
        write(self.root, {"a/test.jsonl": "\n".join(json.dumps(dict(zip(HEAD, row))) for row in data[:30])})
        self.assertIn("same-rows", call_main(tool, self.root / "a/train.csv.gz", self.root / "a/test.jsonl")[1])

    def test_split_column(self):
        data = rows(300)
        marked = [["train", *row] for row in data] + [["test", *row] for row in data[:30]]
        path = self.table("all.csv", marked, ["split", *HEAD])
        code_, output = call_main(tool, path, "--split-column", "split")
        self.assertEqual(code_, 1)
        self.assertIn("30 of 30 test rows", output)
        self.assertEqual(call_main(tool, path)[0], 2)

    def test_folder(self):
        self.table("data/train.csv", rows(300))
        self.table("data/test.csv", rows(300)[:40])
        self.table("other/train_2.csv", rows(30))
        code_, output = call_main(tool, self.root)
        self.assertEqual(code_, 1)
        self.assertIn("data/test.csv", output)

    def test_same_file_in_two_folders(self):
        picture = lambda n, size=200: bytes((n * 7 + k) % 251 for k in range(size))
        for n in range(30):
            for name, data in ((f"data/train/cat {n % 3}/{n}.jpg", picture(n)), (f"data/test/cat/é{n}.jpg", picture(n if n < 3 else n + 100))):
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                (self.root / name).write_bytes(data)
        write(self.root, {"data/train/labels.txt": "x", "data/test/labels.txt": "x", ".gitignore": "data/\n"})
        code_, output = call_main(tool, self.root / "data")
        self.assertEqual(code_, 1)
        self.assertIn("3 of 30 files (10.0%) in `test` are also in `train`", output)
        self.git("init", "-q", "-b", "main")
        self.assertEqual(call_main(tool, self.root / "data")[0], 1)
        self.assertEqual(call_main(tool, self.root)[0], 1)
        self.assertIn("same-files", call_main(tool, self.root / "data/train", self.root / "data/test")[1])
        for n in range(3):
            (self.root / f"data/test/cat/é{n}.jpg").write_bytes(picture(n + 60, 200))
        code_, output = call_main(tool, self.root / "data")
        self.assertEqual((code_, "same-files" in output), (0, False))
        for name in ("data/train/cat 0/big.npy", "data/test/cat/big.npy"):  # equal in the first 64 KB only
            (self.root / name).write_bytes(picture(1, 70_000) + name.encode()[5:9])
        self.assertEqual(call_main(tool, self.root / "data")[0], 0)

    def test_tables_that_git_ignores(self):
        self.table("data/train.csv", rows(300))
        self.table("data/test.csv", rows(300)[:40])
        write(self.root, {".gitignore": "data/\n", "m.py": "from sklearn.svm import SVC\nSVC().fit(a, b)\n"})
        self.git("init", "-q", "-b", "main")
        self.assertEqual(call_main(tool, self.root / "data")[0], 1)
        here = os.getcwd()
        os.chdir(self.root)
        try:
            code_, output = call_main(tool, ".")
        finally:
            os.chdir(here)
        self.assertEqual(code_, 0)
        self.assertIn("git ignores data/", output)

    def test_not_checked(self):
        write(self.root, {"a.csv": "", "b.txt": "x"})
        for path in ("a.csv", "b.txt", "missing.csv"):
            self.assertEqual(call_main(tool, self.root / path)[0], 2)
        self.assertEqual(call_main(tool, self.root)[0], 2)


class Source(TempCase):
    top = "from sklearn.model_selection import train_test_split\nimport pandas as pd\ndf = pd.read_csv('a.csv')\n"

    def rules(self, body, top=None):
        found = []
        source.check_source(ast.parse((self.top if top is None else top) + body), lambda severity, rule, line, message: found.append((severity, rule)))
        return set(found)

    def test_fit_before_split(self):
        split = "a, b, c, d = train_test_split(X, y, random_state=1)\n"
        self.assertEqual(self.rules("X = StandardScaler().fit_transform(df[['a']])\ny = df['y']\n" + split), {("MEDIUM", "fit-before-split")})
        self.assertEqual(self.rules("s = SelectKBest(k=5)\ns.fit(df[['a']], df['y'])\nX = s.transform(df[['a']])\ny = df['y']\n" + split), {("HIGH", "fit-before-split")})
        self.assertEqual(self.rules("y = df['y']\nX, y = SMOTE().fit_resample(df[['a']], y)\n" + split), {("HIGH", "resampling-before-split")})
        self.assertEqual(self.rules("df['a'] = df['a'].fillna(df['a'].mean())\nX = df[['a']]\ny = df['y']\n" + split), {("MEDIUM", "fit-before-split")})
        self.assertEqual(self.rules("df['city_rate'] = df.groupby('city')['y'].transform('mean')\nX = df[['city_rate']]\ny = df['y']\n" + split), {("HIGH", "target-encoding-before-split")})

    def test_right_order(self):
        self.assertEqual(self.rules("X = df[['a']].fillna(0)\ny = LabelEncoder().fit_transform(df['y'])\nX_train, X_test, y_train, y_test = train_test_split(X, y, random_state=1)\n"
                                    "s = StandardScaler()\nX_train = s.fit_transform(X_train)\nX_test = s.transform(X_test)\nm = LogisticRegression().fit(X_train, y_train)\nprint(m.score(X_test, y_test))\n"
                                    "p = make_pipeline(StandardScaler(), SelectKBest(), SVC())\nprint(cross_val_score(p, X, y))\nfinal = LogisticRegression().fit(X, y)\n"), set())

    def test_fit_on_test(self):
        body = "X_train, X_test, y_train, y_test = train_test_split(df[['a']], df['y'], random_state=1)\ns = MinMaxScaler()\nX_train = s.fit_transform(X_train)\n"
        self.assertEqual(self.rules(body + "X_test = s.fit_transform(X_test)\n"), {("HIGH", "fit-on-test")})
        self.assertEqual(self.rules(body + "RandomForestClassifier().fit(X_test, y_test)\n"), {("HIGH", "fit-on-test")})
        self.assertEqual(self.rules(body + "both = pd.concat([X_train, X_test])\ns2 = MinMaxScaler()\ns2.fit(both)\n"), {("MEDIUM", "fit-on-train-and-test")})
        folds = "X1, X2, y1, y2 = train_test_split(df[['a']], df['y'], random_state=1)\nm = SVC()\nm.fit(X1, y1).score(X2, y2)\nm.fit(X2, y2).score(X1, y1)\n"
        self.assertEqual(self.rules(folds), set())

    def test_cross_validation(self):
        self.assertEqual(self.rules("X = SelectKBest().fit_transform(df[['a']], df['y'])\ncross_val_score(SVC(), X, df['y'])\n"), {("HIGH", "fit-before-cross-validation")})
        self.assertEqual(self.rules("X = PCA().fit_transform(df[['a']])\ng = GridSearchCV(SVC(), {})\ng.fit(X, df['y'])\n"), {("MEDIUM", "fit-before-cross-validation")})

    def test_tuning_on_the_test_set(self):
        body = "X_train, X_test, y_train, y_test = train_test_split(df[['a']], df['y'], random_state=1)\n"
        self.assertEqual(self.rules(body + "for c in [1, 2]:\n    m = LogisticRegression(C=c).fit(X_train, y_train)\n    print(m.score(X_test, y_test))\n"), {("MEDIUM", "tuned-on-test")})
        self.assertEqual(self.rules(body + "for c in [1, 2]:\n    print(cross_val_score(LogisticRegression(C=c), X_train, y_train))\n"), set())
        self.assertEqual(self.rules(body + "for seed in [1, 2]:\n    m = LogisticRegression(random_state=seed).fit(X_train, y_train)\n    print(m.score(X_test, y_test))\n"), set())
        self.assertEqual(self.rules(body + "m = XGBClassifier()\nm.fit(X_train, y_train, eval_set=[(X_test, y_test)], early_stopping_rounds=5)\n"), {("HIGH", "tuned-on-test")})
        self.assertEqual(self.rules(body + "m = XGBClassifier()\nm.fit(X_train, y_train, eval_set=[(X_val, y_val)], early_stopping_rounds=5)\nm.fit(X_train, y_train, eval_set=[(X_test, y_test)])\n"), set())

    def test_early_stopping_wherever_it_is_set(self):
        body = "X_train, X_test, y_train, y_test = train_test_split(df[['a']], df['y'], random_state=1)\n"
        tail = "m.fit(X_train, y_train, eval_set=[(X_test, y_test)])\n"
        found = {("HIGH", "tuned-on-test")}
        for setup in ("m = xgb.XGBClassifier(early_stopping_rounds=10)\n", "params = {'early_stopping_rounds': 10}\nm = XGBClassifier(**params)\n", "params = dict(early_stopping_rounds=10)\nm = XGBRegressor(**params)\n", "m = XGBClassifier()\nm.set_params(early_stopping_rounds=5)\n",
                      "m = XGBClassifier(callbacks=[xgb.callback.EarlyStopping(rounds=5)])\n"):
            self.assertEqual(self.rules(body + setup + tail), found, setup)
        stops = "m = XGBClassifier(early_stopping_rounds=10)\n"
        self.assertEqual(self.rules(body + stops + "m.fit(X_train, y_train, eval_set=[(X_train, y_train), (X_test, y_test)])\n"), found)
        self.assertEqual(self.rules(body + stops + "sets = [(X_train, y_train), (X_test, y_test)]\nm.fit(X_train, y_train, eval_set=sets)\n"), found)
        self.assertEqual(self.rules(body + "dtrain = xgb.DMatrix(X_train, y_train)\ndtest = xgb.DMatrix(X_test, y_test)\nb = xgb.train(p, dtrain, 100, evals=[(dtrain, 'a'), (dtest, 'b')], early_stopping_rounds=9)\n"), found)
        self.assertEqual(self.rules(body + "b = lgb.train(p, lgb.Dataset(X_train, y_train), valid_sets=[lgb.Dataset(X_test, y_test)], callbacks=[lgb.early_stopping(9)])\n"), found)
        for quiet in ("m = XGBClassifier()\n" + tail, "m = XGBClassifier(early_stopping_rounds=None)\n" + tail, stops + "m.fit(X_train, y_train, eval_set=[(X_test, y_test), (X_val, y_val)])\n", stops + "m.fit(X_train, y_train, eval_set=[(X_val, y_val)])\n",
                      "dtest = xgb.DMatrix(X_test, y_test)\nb = xgb.train(p, dtrain, 100, evals=[(dtest, 'b')])\n"):
            self.assertEqual(self.rules(body + quiet), set(), quiet)

    def test_which_callback_the_model_gets(self):
        top = "import tensorflow as tf\nstop = EarlyStopping(patience=3)\nboard = TensorBoard('a')\ndef keep(name):\n    return ModelCheckpoint(name, save_best_only=True)\ndef log(name):\n    return TensorBoard(name)\nm = Sequential()\n"
        fit = "m.fit(X_train, y_train, validation_data=(X_test, y_test), callbacks={})\n"
        for given in ("[stop]", "[board, stop]", "[keep('a')]", "[EarlyStopping()]", "calls"):
            self.assertEqual(self.rules("calls = [board, stop]\n" + fit.format(given), top), {("HIGH", "tuned-on-test")}, given)
        self.assertEqual(self.rules("stop = EarlyStopping(monitor='loss')\n" + fit.format("[stop]"), "import tensorflow as tf\nm = Sequential()\n"), set())
        self.assertEqual(self.rules("stop = TimeLimit(30)\n" + fit.format("[stop]"), top), set())
        for given in ("[board]", "[log('a')]", "None", "[ModelCheckpoint('a')]"):
            self.assertEqual(self.rules(fit.format(given), top), set(), given)

    def test_the_whole_table_as_features(self):
        found = {("HIGH", "target-in-features")}
        split = "X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=1)\n"
        fit = "m = RandomForestClassifier()\nm.fit(X_train, y_train)\n"
        self.assertEqual(self.rules("X = df\ny = df['y']\n" + split + fit), found)
        self.assertEqual(self.rules("LogisticRegression().fit(df, df['y'])\n"), found)
        self.assertEqual(self.rules("X = df.select_dtypes('number')\ny = df['y']\n" + split + fit), {("MEDIUM", "target-in-features")})
        for quiet in ("X = df\ny = df['y']\n" + split + "X_train = X_train.drop(columns=['y'])\n" + fit, "X = df\ny = df.pop('y')\nX = df\n" + split + fit, "X = df.select_dtypes('number').drop(columns='y')\ny = df['y']\n" + split + fit,
                      "X = df\ny = df['y']\n" + split + "p = make_pipeline(ColumnTransformer([('a', StandardScaler(), ['a'])]), SVC())\np.fit(X_train, y_train)\n", "X = df\ny = df['y'].shift(-1)\nLinearRegression().fit(X, y)\n",
                      "X = prepare(df)\ny = df['y']\n" + split + fit, "other = pd.read_csv('b.csv')\nLinearRegression().fit(other, df['y'])\n", "X = df\ny = df['y']\n" + split + "m = SVC()\nm.fit(X_train[cols], y_train)\n"):
            self.assertEqual(self.rules(quiet), set(), quiet)

    def test_scaling_in_several_lines(self):
        split = "a, b = random_split(TensorDataset(X, y), [8, 2], generator=g)\n"
        found = {("MEDIUM", "fit-before-split")}
        self.assertEqual(self.rules("mean, std = X.mean(axis=0), X.std(axis=0)\nX = (X - mean) / std\n" + split, ""), found)
        self.assertEqual(self.rules("low = X.min()\nhigh = X.max()\nX = (X - low) / (high - low + 1e-8)\n" + split, ""), found)
        self.assertEqual(self.rules("X -= np.mean(X, axis=0)\nX /= np.std(X, axis=0)\n" + split, ""), found)
        self.assertEqual(self.rules("X = StandardScaler().fit_transform(data)\ntrain, test = X[:80], X[80:]\n", ""), found)
        self.assertEqual(self.rules("X = StandardScaler().fit_transform(data)\nX_test = X[test_index]\n", ""), found)
        for quiet in ("X = X / 255.0\n" + split, "X = (X - X.mean(axis=1)) / X.std(axis=1)\n" + split, "mean = X_train.mean(axis=0)\nstd = X_train.std(axis=0)\nX = (X - mean) / std\n" + split,
                      "X = StandardScaler().fit_transform(data)\nhead = X[80:]\n", "X_train = StandardScaler().fit_transform(X_train)\ntest_part = X_train[80:]\n"):
            self.assertEqual(self.rules(quiet, ""), set(), quiet)

    def test_windows_and_augmented_rows(self):
        split = "a, b, c, d = train_test_split(X, y, random_state=1)\n"
        self.assertEqual(self.rules("X, y = create_sequences(data, 30)\n" + split), {("MEDIUM", "random-split-of-time-series")})
        self.assertEqual(self.rules("X, y = create_sequences(data, 30)\n" + split.replace("random_state=1", "shuffle=False")), set())
        found = {("MEDIUM", "augmentation-before-split")}
        self.assertEqual(self.rules("X, y = augment(X, y)\n" + split), found)
        self.assertEqual(self.rules("X = []\nfor image in images:\n    X.append(image)\n    X.append(augment_image(image))\n" + split), found)
        self.assertEqual(self.rules(split.replace("a, b, c, d", "X_train, X_test, y_train, y_test") + "X_train, y_train = augment(X_train, y_train)\n"), set())

    def test_tensorflow_shuffle_before_take_and_skip(self):
        top = "import tensorflow as tf\n"
        cut = "train = ds.take(80).batch(8)\ntest = ds.skip(80).batch(8)\n"
        self.assertEqual(self.rules("ds = ds.shuffle(100)\n" + cut, top), {("HIGH", "split-changes-each-epoch")})
        self.assertEqual(self.rules("ds = ds.shuffle(100, seed=1).map(f)\n" + cut, top), {("HIGH", "split-changes-each-epoch")})
        for quiet in ("ds = ds.shuffle(100, reshuffle_each_iteration=False)\n" + cut, "ds = ds.shuffle(100, 1, False)\n" + cut, "ds = ds.shuffle(100).cache()\n" + cut, cut, "ds = ds.shuffle(100)\nfew = ds.take(3)\n", cut + "train = train.shuffle(100)\nfew = train.take(1)\n"):
            self.assertEqual(self.rules(quiet, top), set(), quiet)
        self.assertEqual(self.rules("ds = load_dataset('a', streaming=True).shuffle(seed=1)\n" + cut, "import tensorflow as tf\nfrom datasets import load_dataset\n"), set())  # that one keeps its order

    def test_best_epoch_by_test_score(self):
        found = {("MEDIUM", "tuned-on-test")}
        self.assertEqual(self.rules("for e in range(9):\n    loss.backward()\n    test_loss = run()\n    if test_loss < best_loss:\n        best_loss = test_loss\n        torch.save(model.state_dict(), 'a.pt')\n", "import torch\n"), found)
        self.assertEqual(self.rules("for e in range(9):\n    loss.backward()\n    if val_loss < best_loss:\n        torch.save(model.state_dict(), 'a.pt')\n    if test_acc > best_acc:\n        best_acc = test_acc\n", "import torch\n"), set())
        args = "args = TrainingArguments('out', load_best_model_at_end=True)\n"
        top = "from transformers import Trainer, TrainingArguments\n"
        self.assertEqual(self.rules(args + "t = Trainer(model=m, args=args, train_dataset=d['train'], eval_dataset=d['test'])\n", top), found)
        self.assertEqual(self.rules(args + "t = Trainer(model=m, args=args, train_dataset=d['train'], eval_dataset=d['validation'])\n", top), set())
        self.assertEqual(self.rules(args.replace("True", "False") + "t = Trainer(model=m, args=args, eval_dataset=d['test'])\n", top), set())
        self.assertEqual(self.rules("d = d.train_test_split(0.1, seed=1)\n" + args + "t = Trainer(model=m, args=args, eval_dataset=d['test'])\n", top), set())  # cut off from the training rows for this

    def test_training_rows_under_the_name_of_test(self):
        top = "import torch\nfrom torchvision import datasets\n"
        body = "train_set = datasets.MNIST('d', train=True, transform=a)\ntest_set = datasets.MNIST('d', train={}, transform=b)\nl = DataLoader(train_set)\n"
        self.assertEqual(self.rules(body.format("True"), top), {("HIGH", "test-is-training-data")})
        self.assertEqual(self.rules(body.format("False"), top), set())
        self.assertEqual(self.rules(body.format("True") + "test_set = Subset(test_set, rest)\n", top), set())
        files = "train_set = load_dataset('json', data_files='a.json', split='train')\ntest_set = load_dataset('json', data_files='b.json', split='train')\nl = DataLoader(train_set)\n"
        self.assertEqual(self.rules(files, top), set())

    def test_validation_cut_from_the_test_rows(self):
        self.assertEqual(self.rules("import tensorflow as tf\nX_train, X_test, y_train, y_test = train_test_split(df[['a']], df['y'], random_state=1)\nX_val, y_val = X_test[:50], y_test[:50]\nm = Sequential()\nm.fit(X_train, y_train, validation_data=(X_val, y_val), callbacks=[EarlyStopping()])\n"), set())
        self.assertEqual(self.rules("test_ds = ds.skip(9)\nval_ds = test_ds.take(4)\nm = Sequential()\nm.fit(train_ds, validation_data=val_ds, callbacks=[EarlyStopping()])\nvalid = ds.map(preprocess_test)\nm.fit(train_ds, validation_data=valid, callbacks=[EarlyStopping()])\n", "import tensorflow as tf\n"), set())

    def test_spark(self):
        top = "from pyspark.sql import functions as F\n"
        split = "train, test = df.randomSplit([0.8, 0.2], seed=1)\nm = LogisticRegression(labelCol='bought').fit(train)\n"
        leak = {("HIGH", "target-encoding-before-split")}
        self.assertEqual(self.rules("df = df.withColumn('rate', F.avg('bought').over(Window.partitionBy('city')))\n" + split, top), leak)
        self.assertEqual(self.rules("rates = df.groupBy('city').agg(F.mean(F.col('bought')).alias('rate'))\ndf = df.join(rates, 'city')\n" + split, top), leak)
        self.assertEqual(self.rules("df = StandardScaler(inputCol='a', outputCol='b').fit(df).transform(df)\n" + split, top), {("MEDIUM", "fit-before-split")})
        for quiet in ("df = df.withColumn('n', F.avg('age').over(Window.partitionBy('city')))\n", "df = df.groupBy('user').agg(F.max('bought').alias('bought'))\n", "df = df.withColumn('x', F.log('age'))\n", ""):
            self.assertEqual(self.rules(quiet + split, top), set(), quiet)

    def test_target_in_features(self):
        self.assertEqual(self.rules("y = df['y']\nX = df.drop(columns=['id'])\na, b, c, d = train_test_split(X, y, random_state=1)\n"), {("HIGH", "target-in-features")})
        for body in ("y = df['y']\nX = df.drop(['id', 'y'], axis=1)\n", "y = df.pop('y')\nX = df.drop(columns=['id'])\n", "y = df['y']\nX = df.drop(columns=['id'])\ndel X['y']\n", "y = df['y']\nX = df.drop(columns=cols)\n", "y = df['y']\ndf = df.drop(columns=['id'])\nX = df\n"):
            split = "a, b, c, d = train_test_split(df if X is df else X, y, random_state=1)\n" if body.endswith("X = df\n") else "a, b, c, d = train_test_split(X, y, random_state=1)\n"
            self.assertEqual(self.rules(body + split), set(), body)

    def test_seed_and_time(self):
        self.assertEqual(self.rules("a, b = train_test_split(df)\n"), {("LOW", "split-without-seed")})
        self.assertEqual(self.rules("import numpy as np\nnp.random.seed(1)\na, b = train_test_split(df)\n"), set())
        lagged = "df['before'] = df['x'].shift(1)\nX = df[['before']]\n"
        self.assertEqual(self.rules(lagged + "a, b = train_test_split(X, random_state=1)\n"), {("MEDIUM", "random-split-of-time-series")})
        self.assertEqual(self.rules(lagged + "a, b = train_test_split(X, shuffle=False)\n"), set())

    def test_notebook_and_base(self):
        cells = [code("import pandas as pd\nfrom sklearn.model_selection import train_test_split\ndf = pd.read_csv('a.csv')"), code("%time X = StandardScaler().fit_transform(df)"), code("a, b = train_test_split(X, random_state=1)")]
        write(self.root, {"m é.ipynb": book(*cells)})
        code_, output = call_main(tool, self.root / "m é.ipynb")
        self.assertIn("Cell 3: `StandardScaler`", output)
        write(self.root, {"m é.ipynb": book(*cells[:1])})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        write(self.root, {"m é.ipynb": book(*cells)})
        self.assertIn("fit-before-split", call_main(tool, self.root, "--base", "main")[1])
        self.git("add", ".")
        self.git("commit", "-qm", "two")
        write(self.root, {"b.py": "import os\n"})
        self.assertNotIn("fit-before-split", call_main(tool, self.root, "--base", "main")[1])
        self.assertEqual(call_main(tool, self.root, "--base", "nowhere")[0], 2)


if __name__ == "__main__":
    unittest.main()
