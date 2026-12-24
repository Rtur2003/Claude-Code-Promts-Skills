"""prompt-audit: errors for structure and retired models, warnings for wording that ages badly."""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import TempCase, write  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".claude/skills/prompt-audit/scripts/audit.py"
spec = importlib.util.spec_from_file_location("prompt_audit", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

GOOD = """# Sample

> **A** | **B**

**Use this when:** a sample is needed.
**Skip to:** [Role](#role) · [Protocol](#protocol-abc) · [Remember](#remember)

## Role

You test one thing.

## Protocol: ABC

## Phases

### Phase 1: Act

{body}

## Remember

> **One thing.**
"""


def has(warnings, words):
    return any(words in warning for warning in warnings)


class Wording(unittest.TestCase):
    def check(self, caught, ordinary, words):
        """Each rule needs a text it catches and a look-alike that it leaves alone."""
        for text in caught:
            self.assertTrue(has(audit.warnings_for(text), words), text)
        for text in ordinary:
            self.assertEqual(audit.warnings_for(text), [], text)

    def test_emphasis(self):
        loud = "You MUST test. NEVER skip. ALWAYS log. CRITICAL: read it. IMPORTANT: DO NOT stop."
        self.check([loud], ["`MUST` `NEVER` `ALWAYS` `MUST` `NEVER` are RFC 2119 words.",
                            "```\n" + loud + "\n```", "SQL, JSON, HTTP, YAML, REST, and CI. You MUST sign it."],
                   "all-caps orders")

    def test_step_by_step(self):
        self.check(["Think step by step.", "Reason about this step-by-step.", "Think really hard about it."],
                   ["Migrate step by step, one table at a time.", "Don't write that it should think step by step.",
                    'The phrase "think step by step" is older than the model.', "This is a hard problem."],
                   "step by step")

    def test_second_look(self):
        self.check(["Double-check the result.", "Check your work twice."],
                   ["Run `npm test` and read the output.", "Instead of a double-check, run the tests."],
                   "second look")

    def test_delegation(self):
        self.check(["Always use a subagent for research."],
                   ["Use a subagent when the search would fill the context.", "Always use `git add -p`."],
                   "orders delegation")

    def test_reasoning_in_the_answer(self):
        self.check(["Put the plan in <thinking> tags.", "Show your full reasoning before the answer."],
                   ["Don't ask for `<thinking>` in the answer.", "Explain your choice in one sentence."],
                   "asks for the reasoning")

    def test_word_cap(self):
        self.check(["Answer in at most 25 words.", "Keep it under 100 words."],
                   ["Send at most 25 requests.", "Keep the first line under 72 characters."],
                   "word count")

    def test_vague(self):
        self.check(["Be thorough.", "Follow industry best practices."],
                   ["Read [best practices](https://example.com) for the format.", "Handle 429 with a retry."],
                   "nothing that can be checked")

    def test_bare_rules(self):
        bare = "\n".join(f"- Never touch file{n}" for n in range(6))
        reasoned = "\n".join(f"- Never touch file{n}: the build overwrites it" for n in range(6))
        self.check([bare], [reasoned, "- Never touch file1\n- Always sign"], "without a reason")

    def test_checkboxes_and_fences(self):
        self.check(["\n".join("- [ ] item" for _ in range(20))], ["\n".join("- [ ] item" for _ in range(5))], "checkboxes")
        code = "```js\n" + "x()\n" * 80 + "```\n"
        self.check([code + "text\n" * 10], [code + "text\n" * 100, "```js\nx()\n```\n"], "code or templates")

    def test_nested_fence_counts_as_one(self):
        nested = "````markdown\n```js\nThink step by step.\n```\nThink step by step.\n````\nDone.\n"
        self.assertEqual(audit.warnings_for(nested), [])

    def test_repeated_remember(self):
        long = "## Remember\n\n" + "\n".join(f"{n}. again and again the same rule in other words" for n in range(12))
        self.check([long], ["## Remember\n\n> One thing.\n"], "Remember has")

    def test_deprecated_model_is_a_warning(self):
        model = "claude-opus-4-" + "5"
        self.check([f"Use `{model}`."], [f"`{model}` is deprecated.", "Use `claude-opus-5-6`."], "deprecated model")
        self.assertEqual(audit.retired_models(f"Use `{model}`."), [])


class Command(TempCase):
    def run_audit(self, body, *flags):
        write(self.root, {"prompts/english/agents/sample-prompt.md": GOOD.format(body=body),
                          "prompts/english/agents/INDEX.md": "sample-prompt.md\n", "prompts/english/INDEX.md": "\n"})
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.root), *flags],
                                capture_output=True, text=True, encoding="utf-8")
        return result.returncode, result.stdout

    def test_clean(self):
        code, out = self.run_audit("Run the tests.", "--strict")
        self.assertEqual(code, 0, out)
        self.assertIn("clean: 1 files", out)

    def test_warning_does_not_fail_without_strict(self):
        code, out = self.run_audit("Think step by step.")
        self.assertEqual(code, 0, out)
        self.assertIn("1 warnings", out)
        self.assertEqual(self.run_audit("Think step by step.", "--strict")[0], 1)

    def test_retired_model_fails(self):
        retired = "claude-sonnet-4-" + "5"
        code, out = self.run_audit(f"Use `{retired}`.")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.run_audit(f"`{retired}` is retired.")[0], 0)

    def test_json_keeps_the_two_apart(self):
        code, out = self.run_audit("Be thorough.", "--json")
        report = json.loads(out)
        self.assertEqual((code, report["audited"], report["findings"], len(report["warnings"])), (0, 1, {}, 1))


class Errors(unittest.TestCase):
    def test_an_unexpected_error_is_not_a_finding(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            page = Path(folder) / "a.md"
            page.write_bytes(b"\xff\xfe\x00broken")
            run = subprocess.run([sys.executable, "-B", str(SCRIPT), str(page)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertNotIn("Traceback", run.stderr)


class Library(unittest.TestCase):
    """The agent prompts and their index are checked as they are."""

    AGENTS = REPO / "prompts/english/agents"

    def prompts(self):
        return [p for p in sorted(self.AGENTS.glob("*.md")) if p.name != "INDEX.md"]

    def test_template_order(self):
        for path in self.prompts():
            text = path.read_text(encoding="utf-8")
            places = [text.find(part) for part in
                      ("\n> **", "**Use this when:**", "**Skip to:**", "\n## Role", "\n## Protocol", "\n## Phases", "\n## Remember")]
            self.assertNotIn(-1, places, path.name)
            self.assertEqual(places, sorted(places), path.name)
            links = len(re.findall(r"\]\(#", re.search(r"\*\*Skip to:\*\*(.*)", text).group(1)))
            self.assertTrue(3 <= links <= 5, f"{path.name}: {links} links after Skip to")

    def test_index_token_estimates_are_current(self):
        index = (self.AGENTS / "INDEX.md").read_text(encoding="utf-8")
        for path in self.prompts():
            row = re.search(rf"\({re.escape(path.name)}\).*\| ([\d,]+) \|$", index, re.MULTILINE)
            self.assertIsNotNone(row, path.name)
            stated, real = int(row.group(1).replace(",", "")), len(path.read_text(encoding="utf-8")) / 4
            self.assertLessEqual(abs(stated - real), max(100, real * 0.1), f"{path.name}: {stated} stated, {real:.0f} counted")
        self.assertIn(f"{len(self.prompts())} active prompts", index)


if __name__ == "__main__":
    unittest.main()
