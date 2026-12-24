"""Runs the workflow files in node with stand-ins for agent(), pipeline(), parallel(), phase(), log(), and args.

This shows that the scripts pass the right work on and stop when they should. It does not show what real agents answer.
"""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
NAMES = sorted(path.stem for path in (ROOT / "workflows").glob("*.js"))
START, OTHER = "a" * 40, "b" * 40

# `reply` in a test is the body of a JavaScript function that gets (prompt, options, number of this call).
HARNESS = r"""
const fs = require('fs')
const { file, args, reply, given } = JSON.parse(fs.readFileSync(0, 'utf8'))
const source = fs.readFileSync(file, 'utf8')
const calls = [], logs = [], phases = [], sizes = []
const answer = new Function('prompt', 'o', 'n', reply)
const guard = fn => async (...a) => { try { return await fn(...a) } catch (e) { logs.push('null: ' + e.message); return null } }
const agent = async (prompt, o = {}) => {
  calls.push({ prompt, label: o.label, phase: o.phase, isolation: o.isolation })
  sizes.push(JSON.stringify(o.schema || {}, (key, value) => key === 'description' && typeof value === 'string' ? undefined : value).length)
  await new Promise(resolve => setImmediate(resolve))
  const result = answer(prompt, o, calls.length)
  return result === undefined ? null : result
}
const parallel = list => { if (list.some(x => typeof x !== 'function')) throw new Error('parallel() takes functions'); return Promise.all(list.map(f => guard(f)())) }
const pipeline = (list, ...stages) => {
  if (list.length > 4096) throw new Error('too many items')
  return Promise.all(list.map((item, i) => guard(async () => { let value = item; for (const stage of stages) value = await stage(value, item, i); return value })()))
}
class NoDate extends Date { constructor(...a) { if (!a.length) throw new Error('new Date()'); super(...a) } static now() { throw new Error('Date.now()') } }
const noMath = Object.create(Math, { random: { value: () => { throw new Error('Math.random()') } } })
const AsyncFunction = (async () => {}).constructor
const body = source.replace('export const meta =', 'const meta =')
new AsyncFunction('agent', 'pipeline', 'parallel', 'phase', 'log', 'args', 'Date', 'Math', 'require', 'process', body)(
  agent, pipeline, parallel, title => phases.push(title), line => logs.push(line), given ? args : undefined, NoDate, noMath, undefined, undefined,
).then(result => console.log(JSON.stringify({ result, calls, logs, phases, sizes })), error => { console.error(error); process.exit(1) })
"""


@unittest.skipUnless(NODE, "node is not installed, so the workflow scripts were not run")
class WorkflowCase(unittest.TestCase):
    maxDiff = None

    def run_workflow(self, name, args=None, reply="return null", given=True):
        data = json.dumps({"file": str(ROOT / f"workflows/{name}.js"), "args": args, "reply": reply, "given": given})
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            harness = Path(folder) / "harness.js"
            harness.write_text(HARNESS, encoding="utf-8")
            done = subprocess.run([NODE, str(harness)], input=data, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        run = json.loads(done.stdout)
        declared = set(re.findall(r"title: '([^']+)'", (ROOT / f"workflows/{name}.js").read_text(encoding="utf-8")))
        self.assertLessEqual({*run["phases"], *(call["phase"] for call in run["calls"])}, declared, "phase without an entry in meta")
        # From 16 February 2027 an agent with a longer schema does not start in auto mode.
        self.assertLess(max(run["sizes"], default=0), 4096)
        return run

    def assert_refused(self, name, args, words, given=True):
        run = self.run_workflow(name, args, given=given)
        self.assertEqual(run["calls"], [], "agents started although the arguments are wrong")
        self.assertIn(words, run["result"]["error"])
        self.assertTrue(run["logs"][0].startswith("Not started"))


class Files(unittest.TestCase):
    def test_meta_is_a_plain_literal_and_comes_first(self):
        self.assertEqual(NAMES, ["check-claims", "sweep-change", "verify-findings"])
        for name in NAMES:
            with self.subTest(name=name):
                text = (ROOT / f"workflows/{name}.js").read_text(encoding="utf-8")
                self.assertTrue(text.startswith("export const meta = {\n"))
                meta = text[:text.index("\n}\n")]
                self.assertIn(f"name: '{name}'", meta)
                self.assertNotRegex(meta, r"`|\$\{|\.\.\.\w|' \+")
                self.assertNotRegex(text, r"\bimport\s*\(|\brequire\s*\(|Date\.now|Math\.random|new Date\(\)")
                self.assertRegex(text, r"log\(.*agent.*(tokens)", "no cost warning")


class VerifyFindings(WorkflowCase):
    REVIEW = """
        if (o.phase === 'List') return { files: ['src/a.py', './src/a.py', 'src/b.py'], mergeBase: 'abc1234', problem: '' }
        if (o.phase === 'Review') return prompt.includes('a.py')
          ? { findings: [{ line: 3, severity: 'low', claim: 'Off by one', trigger: 'x = 0' }, { line: 9, severity: 'high', claim: 'Null crash', trigger: 'None' }, { line: 9, severity: 'high', claim: 'null  crash', trigger: 'again' }] }
          : { findings: [{ line: 5, severity: 'medium', claim: 'Imagined bug', trigger: 'never' }] }
        return prompt.includes('Imagined') ? { verdict: 'refuted', reason: 'guarded in line 2', evidence: 'src/b.py:2' } : { verdict: 'stands', reason: 'followed it', evidence: 'src/a.py:9' }
    """

    def test_branch_changes_are_reviewed_and_refuted_findings_dropped(self):
        run = self.run_workflow("verify-findings", reply=self.REVIEW, given=False)
        result = run["result"]
        self.assertEqual([(f["file"], f["line"], f["severity"]) for f in result["confirmed"]], [("src/a.py", 9, "high"), ("src/a.py", 3, "low")])
        self.assertEqual([f["claim"] for f in result["refuted"]], ["Imagined bug"])
        self.assertEqual((result["reviewed"], result["undecided"], result["notReviewed"]), (2, [], []))
        labels = [call["label"] for call in run["calls"]]
        self.assertEqual(len(labels), 6, labels)  # list, two files, three findings: the repeated path and finding cost nothing
        self.assertEqual(len(set(labels)), 6)
        self.assertIn("abc1234", run["calls"][1]["prompt"])
        self.assertIn("up to 10 more agents", " ".join(run["logs"]))

    def test_given_paths_need_no_listing(self):
        for args in (["src/b.py"], json.dumps(["src/b.py"]), {"files": ["src/b.py"], "perFile": 1}):
            with self.subTest(args=args):
                run = self.run_workflow("verify-findings", args, self.REVIEW)
                self.assertEqual([call["phase"] for call in run["calls"]], ["Review", "Refute"])
                self.assertEqual(run["result"]["confirmed"], [])

    def test_missing_answers_are_reported_not_hidden(self):
        reply = """
            if (o.phase === 'Review') { if (prompt.includes('b.py')) return null; if (prompt.includes('c.py')) throw new Error('API error')
              return { findings: [{ line: 1, severity: 'high', claim: 'Real?', trigger: 't' }] } }
            return null
        """
        result = self.run_workflow("verify-findings", ["a.py", "b.py", "c.py"], reply)["result"]
        self.assertEqual(result["notReviewed"], ["b.py", "c.py"])
        self.assertEqual(result["reviewed"], 1)
        self.assertEqual([(f["claim"], f["reason"]) for f in result["undecided"]], [("Real?", "The checking agent gave no answer")])
        self.assertEqual(result["confirmed"], [])

    def test_limits(self):
        many = [{"line": n, "severity": "low", "claim": f"Claim {n}", "trigger": "t"} for n in range(1, 8)]
        run = self.run_workflow("verify-findings", {"files": ["a.py"], "perFile": 2},
                                f"return o.phase === 'Review' ? {{ findings: {json.dumps(many)} }} : {{ verdict: 'stands', reason: 'r', evidence: 'e' }}")
        self.assertEqual(len(run["result"]["confirmed"]), 2)
        self.assertIn("a.py: 5 finding(s) over the limit of 2 left out", run["logs"])
        run = self.run_workflow("verify-findings", reply="return { files: Array.from({ length: 26 }, (_, i) => `f${i}.py`), mergeBase: 'x', problem: '' }", given=False)
        self.assertEqual(len(run["calls"]), 1)
        self.assertIn("26 files, and the limit is 25", run["result"]["error"])

    def test_nothing_changed_is_not_a_clean_review(self):
        run = self.run_workflow("verify-findings", {"base": "main"}, "return { files: [], mergeBase: '', problem: 'not a git repository' }")
        self.assertEqual((run["result"]["reviewed"], run["result"]["note"]), (0, "not a git repository"))
        self.assertIn("`main`", run["calls"][0]["prompt"])
        self.assertIn("no answer", self.run_workflow("verify-findings", {})["result"]["error"])

    def test_wrong_arguments(self):
        for args, words in (([], "is empty"), ("please review", "plain text"), ("[oops", "do not parse"), ({"file": "a"}, "Unknown option: file"), ({"files": [1]}, "array of paths"),
                            ({"base": "main; rm -rf x"}, '"base"'), ({"base": "--output=x"}, '"base"'), ({"files": ["a"], "base": "main"}, "not both"),
                            ({"files": ["a"], "perFile": 99}, '"perFile"'), ({"maxFiles": 1000}, '"maxFiles"'), (["a\nb"], "array of paths"), (7, "plain text")):
            with self.subTest(args=args):
                self.assert_refused("verify-findings", args, words)


class CheckClaims(WorkflowCase):
    def test_table_and_honest_gaps(self):
        reply = """
            if (o.phase === 'Split') return { claims: ['Tests pass', ' tests pass ', 'The CLI has a --json flag', 'Docs | updated', 'Faster now', 'Deployed'], problem: '' }
            if (prompt.includes('Tests pass')) return { result: 'false', method: 'ran', evidence: '`npm test` exit 1' }
            if (prompt.includes('--json')) return { result: 'true', method: 'read', evidence: 'cli.py:40' }
            if (prompt.includes('Docs')) return { result: 'true', method: 'read', evidence: '  ' }
            if (prompt.includes('Faster')) return { result: 'true', method: 'not verified', evidence: 'needs a benchmark' }
            return null
        """
        run = self.run_workflow("check-claims", "We finished everything.", reply)
        result = run["result"]
        self.assertEqual(result["claims"], 5)
        self.assertEqual(len(run["calls"]), 6)
        self.assertIn("<report>\nWe finished everything.\n</report>", run["calls"][0]["prompt"])
        self.assertEqual(result["summary"], "1 true, 0 partly, 1 false, 3 not verified")
        rows = {row["claim"]: (row["result"], row["method"], row["evidence"]) for row in result["rows"]}
        self.assertEqual(rows["Docs | updated"], ("unknown", "not verified", "The checking agent named no evidence"))
        self.assertEqual(rows["Faster now"], ("unknown", "not verified", "needs a benchmark"))
        self.assertEqual(rows["Deployed"], ("unknown", "not verified", "The checking agent gave no answer"))
        lines = result["table"].splitlines()
        self.assertEqual(lines[2], "| Tests pass | false | ran | `npm test` exit 1 |")
        self.assertIn("| Docs \\| updated | unknown | not verified |", result["table"])
        self.assertTrue(lines[-1].startswith("| The CLI has a --json flag | true | read |"))

    def test_claims_over_the_limit_stay_in_the_table(self):
        reply = "return o.phase === 'Split' ? { claims: ['One', 'Two', 'Three'], problem: '' } : { result: 'true', method: 'ran', evidence: 'exit 0' }"
        run = self.run_workflow("check-claims", {"file": "report.md", "maxClaims": 2}, reply)
        self.assertEqual(len(run["calls"]), 3)
        self.assertIn("`report.md`", run["calls"][0]["prompt"])
        self.assertEqual(run["result"]["summary"], "2 true, 0 partly, 0 false, 1 not verified")
        self.assertIn("Over the limit", run["result"]["table"])

    def test_no_claims_and_no_answer(self):
        run = self.run_workflow("check-claims", '{"file": "gone.md"}', "return { claims: [], problem: 'file not found' }")
        self.assertEqual(run["result"], {"claims": 0, "rows": [], "note": "file not found"})
        self.assertIn("Nothing was checked", self.run_workflow("check-claims", "text")["result"]["error"])

    def test_text_that_only_looks_like_json_is_text(self):
        run = self.run_workflow("check-claims", '{"a" is the new key} and it works', "return { claims: [], problem: '' }")
        self.assertIn('{"a" is the new key}', run["calls"][0]["prompt"])

    def test_wrong_arguments(self):
        self.assert_refused("check-claims", None, "no text", given=False)
        for args, words in (("", "no text"), ("   ", "no text"), ([], "no text"), ({}, "no text"), ({"text": "a", "file": "b"}, "not both"), ({"pr": 3}, "Unknown option: pr"),
                            ({"text": 3}, "strings"), ({"text": "a", "maxClaims": 0}, '"maxClaims"'), ("x" * 60001, "Save it as a file")):
            with self.subTest(args=str(args)[:40]):
                self.assert_refused("check-claims", args, words)


class SweepChange(WorkflowCase):
    ARGS = {"change": "Replace getCwd() with cwd()", "files": ["a.js", "b.js", "./b.js", "c.js", "d.js"], "check": "npm test", "batch": 2}
    GOOD = """
        const start = 'a'.repeat(40), id = 'b'.repeat(40)
        const bad = %s
        if (o.phase === 'Prepare') return { commit: start, dirty: [], missing: [] }
        if (o.phase === 'Try one') return { commit: id, check: 'passed', skipped: [], note: 'exit 0', ready: true, recipe: 'search getCwd(' }
        if (o.phase === 'Change') return { commit: id, check: 'passed', skipped: [], note: 'exit 0' }
        if (o.phase === 'Check') return bad.some(x => o.label.includes(x)) ? { ok: false, check: 'passed', problem: 'also reformatted the file' } : { ok: true, check: 'passed', problem: '' }
        return { written: true, check: 'passed', note: 'exit 0' }
    """

    def test_trial_then_batches_then_one_check_together(self):
        run = self.run_workflow("sweep-change", self.ARGS, self.GOOD % "[]")
        result = run["result"]
        self.assertEqual((result["applied"], result["finalCheck"], result["failed"], result["notStarted"]), (True, "passed", [], []))
        self.assertEqual([part["files"] for part in result["ready"]], [["a.js"], ["b.js", "c.js"], ["d.js"]])
        phases = [call["phase"] for call in run["calls"]]
        self.assertEqual(sorted(phases), sorted(["Prepare", "Try one", "Check", "Change", "Change", "Check", "Check", "Collect"]))
        self.assertEqual(phases[:3], ["Prepare", "Try one", "Check"])
        for call in run["calls"]:
            # Only the agents that edit or judge a commit get a worktree. The one that writes the result works in the checkout.
            self.assertEqual(call.get("isolation"), None if call["phase"] in ("Prepare", "Collect") else "worktree")
        change = next(call for call in run["calls"] if call["phase"] == "Change")
        self.assertIn(f"git checkout --detach {START}", change["prompt"])
        self.assertIn("search getCwd(", change["prompt"])
        self.assertIn("up to 8 agents", run["logs"][0])

    def test_a_batch_that_was_not_confirmed_is_left_out(self):
        run = self.run_workflow("sweep-change", self.ARGS, self.GOOD % "['d.js']")
        result = run["result"]
        self.assertEqual([part["files"] for part in result["ready"]], [["a.js"], ["b.js", "c.js"]])
        self.assertEqual(result["failed"], [{"files": ["d.js"], "problem": "also reformatted the file", "commit": OTHER}])
        self.assertNotIn("d.js", run["calls"][-1]["prompt"])

    def test_failed_trial_stops_everything(self):
        for trial in ("null", "{ commit: 'b'.repeat(40), check: 'failed', skipped: [], note: 'exit 1', ready: true, recipe: 'r' }",
                      "{ commit: 'b'.repeat(40), check: 'passed', skipped: [], note: 'not mechanical', ready: false, recipe: 'r' }",
                      "{ commit: '', check: 'passed', skipped: [], note: '', ready: true, recipe: 'r' }"):
            with self.subTest(trial=trial):
                run = self.run_workflow("sweep-change", self.ARGS, "if (o.phase === 'Prepare') return { commit: 'a'.repeat(40), dirty: [], missing: [] }\nreturn " + trial)
                self.assertEqual(len(run["calls"]), 2)
                self.assertFalse(run["result"]["applied"])
                self.assertIn("working tree is unchanged", run["result"]["stopped"])
        run = self.run_workflow("sweep-change", self.ARGS, self.GOOD % "['a.js']")
        self.assertEqual(len(run["calls"]), 3)
        self.assertIn("was not confirmed", run["result"]["stopped"])

    def test_many_failures_end_the_run(self):
        args = {**self.ARGS, "files": [f"f{n}.js" for n in range(20)], "batch": 1}
        reply = self.GOOD.replace("if (o.phase === 'Change') return", "if (o.phase === 'Change') return prompt.includes('- `f1.js`') || prompt.includes('- `f2.js`') || prompt.includes('- `f3.js`') ? null :") % "[]"
        run = self.run_workflow("sweep-change", args, reply)
        result = run["result"]
        self.assertEqual(sum(call["phase"] == "Change" for call in run["calls"]), 4)
        self.assertEqual(len(result["notStarted"]), 15)
        self.assertEqual([part["files"] for part in result["ready"]], [["f0.js"], ["f4.js"]])
        self.assertEqual(sorted(result["notStarted"] + [f for p in result["ready"] + result["failed"] for f in p["files"]]), sorted(args["files"]), "a file got lost")

    def test_skipped_files_and_apply_false(self):
        reply = self.GOOD.replace("if (o.phase === 'Change') return {", "if (o.phase === 'Change') return prompt.includes('d.js') ? { commit: '', check: 'not run', skipped: [{ file: 'd.js', reason: 'own getCwd' }], note: '' } : {") % "[]"
        run = self.run_workflow("sweep-change", {**self.ARGS, "apply": False}, reply)
        self.assertEqual(run["result"]["skipped"], [{"file": "d.js", "reason": "own getCwd"}])
        self.assertEqual(run["result"]["failed"], [])
        self.assertFalse(run["result"]["applied"])
        self.assertNotIn("Collect", [call["phase"] for call in run["calls"]])

    def test_repository_state_is_checked_first(self):
        for reply, words in (("return { commit: 'a'.repeat(40), dirty: ['b.js'], missing: [] }", "stash these files first"),
                             ("return { commit: 'a'.repeat(40), dirty: [], missing: ['c.js'] }", "not in the current commit"),
                             ("return { commit: 'HEAD', dirty: [], missing: [] }", "could not be read"), ("return null", "could not be read")):
            with self.subTest(words=words):
                run = self.run_workflow("sweep-change", self.ARGS, reply)
                self.assertEqual(len(run["calls"]), 1)
                self.assertIn(words, run["result"]["error"])

    def test_result_that_was_not_written(self):
        run = self.run_workflow("sweep-change", self.ARGS, (self.GOOD % "[]").replace("written: true", "written: false"))
        self.assertFalse(run["result"]["applied"])
        self.assertEqual(len(run["result"]["ready"]), 3)

    def test_wrong_arguments(self):
        self.assert_refused("sweep-change", None, "are missing", given=False)
        for change, words in (({"change": "x"}, '"change"'), ({"check": ""}, '"check"'), ({"files": []}, '"files"'), ({"files": ["../x"]}, "relative"), ({"files": ["/etc/x"]}, "relative"),
                              ({"files": ["C:\\x"]}, "relative"), ({"batch": 0}, '"batch"'), ({"apply": "no"}, '"apply"'), ({"test": 1}, "Unknown option: test"),
                              ({"files": [f"f{n}" for n in range(201)]}, "too many")):
            with self.subTest(change=str(change)[:60]):
                self.assert_refused("sweep-change", {**self.ARGS, **change}, words)
        self.assert_refused("sweep-change", "rename it", "are missing")


if __name__ == "__main__":
    unittest.main()
