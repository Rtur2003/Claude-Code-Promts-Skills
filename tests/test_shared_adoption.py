"""Every script of the plugins starts in the same way, and `--base` in CI is quiet when a change does not concern a check."""

import re
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import ROOT, TempCase, write  # noqa: E402

SCRIPTS = [p for p in sorted([*ROOT.glob("skills/*/scripts/*.py"), *ROOT.glob("plugins/*/skills/*/scripts/*.py")]) if not (ROOT / "shared" / p.name).is_file()]
# These need more than a folder: a diff text, a results file, a command, or named documents.
OTHER_USE = {"agent-eval", "test-first", "diff-integrity", "mutation-check", "pr-check", "spec-check"}


class Adoption(TempCase):
    def test_a_crash_is_never_a_finding(self):
        """An uncaught exception ends with exit code 1, and so does a print that a Windows console cannot show."""
        wrong = []
        for path in SCRIPTS:
            text = path.read_text(encoding="utf-8")
            if '__name__ == "__main__"' in text and not re.search(r"\n    (?:apei_report\.)?run\(main\)\n\Z", text):
                wrong.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(wrong, [], "end these with apei_report.run(main)")

    def test_base_with_nothing_to_check(self):
        """The old broken files are nobody's business in a pull request that adds a page of notes."""
        self.git("init", "-q", "-b", "main")
        write(self.root, {"src/a.py": "print(1)\n", "k8s/broken.yaml": "apiVersion: v1\nkind: Pod\na: [1\n", "README.md": "# A\n"})
        self.git("add", "-A")
        self.git("commit", "-qm", "one")
        self.git("checkout", "-q", "-b", "work")
        write(self.root, {"NOTES.md": "Some notes.\n"})
        chosen = [p for p in SCRIPTS if '"--base"' in p.read_text(encoding="utf-8") and p.parents[1].name not in OTHER_USE]
        self.assertGreater(len(chosen), 20)

        def codes(path):
            return path.parents[1].name, *(subprocess.run([sys.executable, str(path), "--base", base], cwd=self.root, capture_output=True, stdin=subprocess.DEVNULL).returncode for base in ("main", "no-such-branch"))
        with ThreadPoolExecutor(4) as pool:
            for name, relevant, wrong_base in pool.map(codes, chosen):
                with self.subTest(name):
                    self.assertEqual((relevant, wrong_base), (0, 2))


if __name__ == "__main__":
    unittest.main()
