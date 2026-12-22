"""Runs the shipped hook scripts with real Claude Code payloads on stdin.

    python -m unittest discover -s tests

Standard library only. Needs bash and awk, like the hooks themselves.
"""

import concurrent.futures
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "hooks" / "scripts"


def find_bash():
    # On Windows, `bash` on PATH may be the WSL launcher; Claude Code uses Git Bash.
    if os.name == "nt":
        git = shutil.which("git")
        candidates = [Path(r"C:\Program Files\Git\bin\bash.exe")]
        if git:
            candidates += [p / "bin" / "bash.exe" for p in Path(git).resolve().parents]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return shutil.which("bash")


BASH = find_bash()

# Built at run time so this file never contains a string the scanners would flag.
TAIL = "Zq8Rt5Lm2Xv9Bn4Kp7Ws1Yc6Hd3Jf0Gg5Tr8Qe2Wa"


def run_hook(script, payload, env=None):
    result = subprocess.run(
        [BASH, (SCRIPTS / script).as_posix()],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env={**os.environ, **(env or {})},
        timeout=120,
    )
    if result.returncode != 0:
        raise AssertionError(f"{script} exited {result.returncode}: {result.stderr.decode()}")
    out = result.stdout.decode("utf-8").strip()
    return json.loads(out) if out else None


def decision(script, payload):
    out = run_hook(script, payload)
    return out["hookSpecificOutput"]["permissionDecision"] if out else "allow"


def classify_all(test, cases, tool):
    """Checks many commands with one awk and one bash process.

    Covers both halves of the guard: the bash prefilter, which decides whether awk starts at
    all, and the classifier. The commands are only ever data on stdin.
    """
    def run(args, data):
        return subprocess.run(args, input=data.encode("utf-8"), capture_output=True, timeout=120, check=True).stdout.decode().split()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        main = Path(tmp) / "main.awk"
        main.write_text('BEGIN { RS = "\\036" }\n'
                        '{ classify($0, ps); print (verdict == "" ? "allow" : verdict) }\n', encoding="utf-8", newline="\n")
        verdicts = run([BASH, "-c", 'LC_ALL=C awk -v ps="$0" -f "$1/shell-text.awk" -f "$1/irreversible.awk" -f "$2"',
                        "1" if tool == "PowerShell" else "0", (SCRIPTS / "lib").as_posix(), main.as_posix()],
                       "\036".join(command for command, _ in cases))
        pattern = next(line for line in (SCRIPTS / "block-destructive-commands.sh").read_text(encoding="utf-8").splitlines()
                       if line.startswith("risky="))
        loop = Path(tmp) / "loop.sh"
        loop.write_text(pattern + '\nshopt -s nocasematch\nwhile IFS= read -r -d "" p; do\n'
                        '  if [[ $p =~ $risky ]]; then echo 1; else echo 0; fi\ndone\n', encoding="utf-8", newline="\n")
        started = run([BASH, loop.as_posix()], "".join(
            json.dumps({"tool_name": tool, "tool_input": {"command": command}}) + "\0" for command, _ in cases))
    test.assertEqual((len(verdicts), len(started)), (len(cases), len(cases)))
    for (command, expected), verdict, hit in zip(cases, verdicts, started):
        with test.subTest(tool=tool, command=command):
            test.assertEqual(verdict, expected)
            if expected != "allow":
                test.assertEqual(hit, "1", "the bash prefilter would skip this command")


def run_cases(test, script, cases, build):
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda case: decision(script, build(case)), cases))
    for case, actual in zip(cases, results):
        with test.subTest(case=case[:-1]):
            test.assertEqual(actual, case[-1])


@unittest.skipUnless(BASH, "bash is required")
class DestructiveCommands(unittest.TestCase):
    MESSAGE = "git commit -m \"$(cat <<'EOF'\n%s\nEOF\n)\""  # how Claude Code writes commits
    BASH_CASES = [
        # Unrecoverable: denied.
        ("rm -rf /", "deny"),
        ("rm -r -f /", "deny"),
        ("rm --recursive --force ~", "deny"),
        ('rm -rf "$HOME"', "deny"),
        ("rm -rf -- /", "deny"),
        ("rm -rf /*", "deny"),
        ("sudo rm -rf /usr", "deny"),
        ("sudo -u root rm -rf /etc", "deny"),
        ("cd /tmp && rm -fr ~/", "deny"),
        ("echo ok\nrm -rf /", "deny"),
        ("rm -rf /c/Users/someone", "deny"),
        ('bash -c "rm -rf /"', "deny"),
        ("echo $(rm -rf /)", "deny"),
        ("find / -name x -delete", "deny"),
        ("chmod -R 777 /", "deny"),
        ("dd if=image.iso of=/dev/sda", "deny"),
        ("mkfs.ext4 /dev/sdb1", "deny"),
        # Hard to undo: the user decides.
        ("git push --force", "ask"),
        ("git push origin main --force", "ask"),
        ("git push -uf origin topic", "ask"),
        ("git push origin +main", "ask"),
        ("git push origin --delete release", "ask"),
        ("git push --force-with-lease origin main", "ask"),
        ("git -C repo reset --hard HEAD~1", "ask"),
        ("git clean -fdx", "ask"),
        ("git checkout -- .", "ask"),
        ("git restore .", "ask"),
        ("git branch -D topic", "ask"),
        ("git stash clear", "ask"),
        ("git commit --no-verify -m wip", "ask"),
        ('rm -rf "$BUILD_DIR/"*', "ask"),
        ("rm -rf .", "ask"),
        ("rm -rf .git", "ask"),
        ("terraform destroy -auto-approve", "ask"),
        ("terraform apply -destroy", "ask"),
        ("kubectl delete namespace prod", "ask"),
        ("aws s3 rm s3://bucket --recursive", "ask"),
        ("docker compose down -v", "ask"),
        ('psql -c "DROP TABLE users"', "ask"),
        ('psql -c "DELETE FROM users;"', "ask"),
        ('echo "drop database app" | mysql', "ask"),
        ("npm publish", "ask"),
        ("gh repo delete me/app --yes", "ask"),
        # Normal work: never interrupted.
        ("npm test", "allow"),
        ("rm file.txt", "allow"),
        ("rm -rf node_modules dist", "allow"),
        ("rm -rf ./build", "allow"),
        ("rm -rf /tmp/build-123", "allow"),
        ('rm -rf "$TMP_BUILD"', "allow"),
        ("git push -u origin topic", "allow"),
        ("git push --force-with-lease origin topic", "allow"),
        ("git push --follow-tags", "allow"),
        ("git reset --soft HEAD~1", "allow"),
        ("git clean -n", "allow"),
        ("git clean -ndf", "allow"),
        ("git checkout -b feature", "allow"),
        ("git restore --staged .", "allow"),
        ("git branch -d merged", "allow"),
        ("git commit -m 'explain git reset --hard and rm -rf /'", "allow"),
        ('echo "never run git reset --hard"', "allow"),
        ("grep -rn 'rm -rf /' docs", "allow"),
        ("cat <<'EOF' > notes.md\nrm -rf /\nEOF\nls", "allow"),
        ("# rm -rf /\nls", "allow"),
        ('psql -c "DELETE FROM users WHERE id = 1;"', "allow"),
        ('grep "DROP TABLE" schema.sql', "allow"),
        ("npm publish --dry-run", "allow"),
        ("terraform plan -out=plan.bin", "allow"),
        ("kubectl delete pod web-1", "allow"),
        ("find . -name '*.pyc' -delete", "allow"),
        ("find . -delete", "ask"),
        ("find build -name '*.o' -delete", "allow"),
        ("dd if=/dev/zero of=./disk.img count=1", "allow"),
        ("echo done > /dev/null", "allow"),
        # Heredocs: the body is text, and what follows it is still checked.
        (MESSAGE % "fix: don't crash", "allow"),
        (MESSAGE % "fix: don't crash" + " && git push --force origin main", "ask"),
        (MESSAGE % "fix: don't crash" + "\nrm -rf ~/", "deny"),
        (MESSAGE % "feat: guard :(" + "; git reset --hard", "ask"),
        (MESSAGE % "feat: guard\n\n1) block `git reset --hard`\n- b) \"ok\"", "allow"),
        ("cat <<-EOF > a\n\tdon't\n\tEOF\nrm -rf /", "deny"),
        ("echo $((1 << 4))\nrm -rf /", "deny"),
        ("bash <<'EOF'\nrm -rf /\nEOF", "deny"),
        ("cat <<EOF | sudo bash\nrm -rf /\nEOF", "deny"),
        ("cat <<'EOF' > clean.sh && bash check.sh\nrm -rf /\nEOF", "allow"),
        ("bash <<< 'git reset --hard'", "ask"),
        ("echo 'rm -rf /' | sh", "deny"),
        ("echo 'rm -rf /' | grep rm", "allow"),
        ("echo $'it\\'s'; rm -rf /", "deny"),
        ("echo $(echo \"$(date) :)\"); rm -rf /", "deny"),
        # Redirects are not arguments.
        ("rm 2>/dev/null -rf /", "deny"),
        ("rm -rf dist > / 2>&1", "allow"),
        ("cat disk.img > /dev/sda", "deny"),
        # One command's words never leak into the next.
        ("npm run clear && git stash", "allow"),
        ("npm cache clear && git stash", "allow"),
        ("git stash && npm run clear", "allow"),
        # Paths.
        ("rm -rf $PWD", "ask"),
        ('rm -rf "$(pwd)"', "ask"),
        ('rm -rf "$(pwd)/build"', "allow"),
        ("rm -rf .*", "ask"),
        ("rm -rf ~/Documents", "ask"),
        ("rm -rf ~/.ssh", "ask"),
        ("rm -rf ~/.cache/pip", "allow"),
        ("rm -rf ~/projects/app/dist", "allow"),
        ("rm -rf /usr/local", "deny"),
        ("sudo rm -rf /usr/local/go", "allow"),
        ("rm -rf /var/lib", "deny"),
        ("rm -rf /mnt/c", "deny"),
        ("rm -rf /mnt/c/Users/me", "deny"),
        ("rm -rf /c/Windows/System32", "deny"),
        ("rm -rf /mnt/c/work/app/dist", "allow"),
        ("rm -rf /tmp/*", "allow"),
        ('rm -rf "${OUT:?}"/*', "allow"),
        ("sudo -n rm -rf /", "deny"),
        ("mkdir -p build && cd build && rm -rf * && cmake ..", "ask"),
        ("chmod -R 755 .", "allow"),
        ("chmod -R u+w .", "allow"),
        ("sudo chown -R $USER:$USER .", "allow"),
        ("chmod -R 777 ~", "ask"),
        ("chown -R me /usr", "deny"),
        ("find ~ -name .DS_Store -delete", "ask"),
        ("find ~ -delete", "deny"),
        ("find -delete", "ask"),
        ("find / -type f | xargs rm -f", "deny"),
        ("find . -name '*.orig' | xargs rm -f", "allow"),
        # Lost work and skipped hooks.
        ("git checkout -- *", "ask"),
        ("git checkout -- src/a.ts", "allow"),
        ("git switch -f main", "ask"),
        ("git switch --discard-changes main", "ask"),
        ("git switch -c topic", "allow"),
        ("git rm -rf .", "ask"),
        ("git rm -rf --cached .", "allow"),
        ("git branch -f main HEAD~3", "ask"),
        ("git branch -M main", "allow"),
        ("git submodule foreach --recursive git clean -xfd", "ask"),
        ("git submodule foreach git pull", "allow"),
        ("git push --force --dry-run", "allow"),
        ("git commit -n -m 'wip'", "ask"),
        ("git commit -m 'wip' -n", "ask"),
        ("git commit -anm 'wip'", "ask"),
        ("git commit -uno -am 'wip'", "allow"),
        ("git commit -am '-n'", "allow"),
        ("git commit -m '--no-verify is banned'", "allow"),
        ("git -c core.hooksPath=/dev/null commit -m x", "ask"),
        ("git -c user.name=ci commit -m x", "allow"),
        ("HUSKY=0 git commit -m x", "ask"),
        ("HUSKY=0 npm ci", "allow"),
        ("git merge -n topic", "allow"),
        # Wrappers.
        ("rtk bypass git push --force", "ask"),
        ("wsl -d Ubuntu -- rm -rf /", "deny"),
        ("winpty git reset --hard", "ask"),
        ("doppler run -- terraform destroy", "ask"),
        ("aws-vault exec prod -- aws s3 rb s3://b", "ask"),
        ("npx cdk destroy", "ask"),
        ("npx --yes rimraf dist", "allow"),
        ("npx rimraf /", "deny"),
        ("pnpm exec prisma migrate reset --force", "ask"),
        ("npx prisma@6 migrate reset", "ask"),
        ("npx prisma migrate dev", "allow"),
        ("docker compose exec db psql -c 'DROP DATABASE app'", "ask"),
        ("docker exec -i db sh -c 'psql -c \"DROP TABLE users\"'", "ask"),
        ("docker exec app rm -rf /app/cache", "allow"),
        ("docker run --rm -v /tmp:/t api down", "allow"),
        ("kubectl exec db-0 -- psql -c 'TRUNCATE users'", "ask"),
        # Databases: only text that reaches the client counts.
        ("cat <<'EOF' | psql\nDELETE FROM users;\nEOF", "ask"),
        ("psql <<'EOF'\n-- don't stop\nDROP TABLE users;\nEOF", "ask"),
        ("psql <<'EOF'\nSELECT 1;\nEOF", "allow"),
        ("mysql <<< 'TRUNCATE TABLE users'", "ask"),
        ("grep -rn 'DROP TABLE' migrations && sqlite3 dev.db .tables", "allow"),
        ("psql -f schema.sql && git commit -m 'drop table sessions'", "allow"),
        ("psql -c \"SELECT * FROM log WHERE action = 'DROP TABLE'\"", "allow"),
        ("psql -c 'DELETE FROM \"users\";'", "ask"),
        ("psql -c 'DELETE FROM users RETURNING id'", "ask"),
        ("psql -c 'UPDATE users SET admin = true'", "ask"),
        ("psql -c 'UPDATE users SET admin = true WHERE id = 1'", "allow"),
        ("psql -c 'ALTER TABLE users DROP COLUMN email'", "ask"),
        ("npx wrangler d1 execute app --command 'DROP TABLE users'", "ask"),
        ("supabase db reset --linked", "ask"),
        ("supabase db reset", "allow"),
        ("bin/rails db:drop", "ask"),
        ("bin/rails db:migrate", "allow"),
        ("php artisan migrate:fresh --force", "ask"),
        ("php artisan migrate", "allow"),
        ("python manage.py flush --noinput", "ask"),
        ("python manage.py migrate", "allow"),
        ("redis-cli FLUSHALL", "ask"),
        ("redis-cli GET flushed", "allow"),
        ("mongosh app --eval 'db.dropDatabase()'", "ask"),
        # Infrastructure and publishing.
        ("terraform plan -destroy", "allow"),
        ("terraform destroy -help", "allow"),
        ("terraform state rm aws_s3_bucket.data", "ask"),
        ("terraform workspace delete prod", "ask"),
        ("docker-compose down -v", "ask"),
        ("docker compose -f a.yml down -v", "ask"),
        ("docker compose down --remove-orphans", "allow"),
        ("kubectl delete pvc/data", "ask"),
        ("kubectl delete deploy,pvc -l app=x", "ask"),
        ("kubectl delete ns x --dry-run=client", "allow"),
        ("kubectl delete -f dev.yaml", "allow"),
        ("helm uninstall api", "ask"),
        ("helm upgrade api ./chart", "allow"),
        ("gsutil -m rm -r gs://bucket", "ask"),
        ("gcloud storage rm -r gs://bucket", "ask"),
        ("aws secretsmanager delete-secret --secret-id x", "ask"),
        ("aws s3 ls", "allow"),
        ("gh api -X DELETE repos/o/r", "ask"),
        ("gh api repos/o/r", "allow"),
        ("gh -R o/r release delete v1", "ask"),
        ("pnpm -r publish", "ask"),
        ("pnpm --filter web publish", "ask"),
        ("npm --workspace a publish", "ask"),
        ("npm unpublish pkg --force", "ask"),
        ("npm run publish:docs", "allow"),
        ("npm uninstall lodash", "allow"),
        ("python -m twine upload dist/*", "ask"),
        ("python -m build", "allow"),
        ("npx changeset publish", "ask"),
        ("npx changeset version", "allow"),
    ]

    POWERSHELL_CASES = [
        ("Remove-Item -Recurse -Force C:\\", "deny"),
        ("Remove-Item -Recurse -Force $env:USERPROFILE", "deny"),
        ("Remove-Item C:\\Users\\someone -Recurse", "deny"),
        ("rm -r -fo ~", "deny"),
        ("cmd /c rd /s /q C:\\", "deny"),
        ("git push --force", "ask"),
        ("Remove-Item -Recurse -Force .\\dist", "allow"),
        ("Remove-Item -Force notes.txt", "allow"),
        ("Get-ChildItem C:\\Users", "allow"),
        ("git commit -m @'\nfix: don't lose work\n\ngit reset --hard is confirmed\n'@", "allow"),
        ("git commit -m @'\nfix: don't lose\n'@; git push --force", "ask"),
        ("Remove-Item C:\\Windows\\System32 -Recurse", "deny"),
        ("Remove-Item C:\\ -Recurse:$true", "deny"),
        ("Remove-Item $env:LOCALAPPDATA -Recurse -Force", "ask"),
        ("Remove-Item $env:LOCALAPPDATA\\Temp\\app -Recurse -Force", "allow"),
        ("Get-ChildItem C:\\ -Recurse | Remove-Item -Force -Recurse", "deny"),
        ("Get-ChildItem . -Recurse -Filter *.pyc | Remove-Item", "allow"),
        ("Get-ChildItem -Recurse | Remove-Item -Recurse -Force", "ask"),
        ("Get-ChildItem .\\dist | Remove-Item -Recurse", "allow"),
        ("1..3 | ForEach-Object { Remove-Item C:\\ -Recurse -Force }", "deny"),
        ("if ($?) { git status } else { git reset --hard }", "ask"),
    ]

    def test_bash(self):
        classify_all(self, self.BASH_CASES, "Bash")

    def test_powershell(self):
        classify_all(self, self.POWERSHELL_CASES, "PowerShell")

    def test_whole_hook(self):
        """The same guard end to end: JSON on stdin, decision on stdout."""
        cases = [("Bash", *case) for case in self.BASH_CASES if case[0] in (
            "rm -rf /", 'rm -rf "$HOME"', "echo ok\nrm -rf /", "git push --force", "npm test", "chmod -R 755 .",
            self.MESSAGE % "fix: don't crash" + " && git push --force origin main")]
        cases += [("PowerShell", *case) for case in self.POWERSHELL_CASES[2:4] + self.POWERSHELL_CASES[-6:-4]]
        run_cases(self, "block-destructive-commands.sh", cases,
                  lambda c: {"tool_name": c[0], "tool_input": {"command": c[1]}})

    def test_only_the_command_field_is_judged(self):
        payload = {"tool_name": "Bash", "tool_input": {"command": "git status", "description": "not rm -rf /"}}
        self.assertEqual(decision("block-destructive-commands.sh", payload), "allow")

    def test_missing_library_blocks_instead_of_failing_open(self):
        for script in ("block-destructive-commands.sh", "block-secret-writes.sh"):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                shutil.copy(SCRIPTS / script, tmp)
                result = subprocess.run(
                    [BASH, (Path(tmp) / script).as_posix()],
                    input=b'{"tool_name":"Bash","tool_input":{"command":"rm -rf /"}}',
                    capture_output=True, timeout=60)
                self.assertEqual(result.returncode, 2, "exit 2 is the only code that blocks a PreToolUse call")
                self.assertIn(b"could not run", result.stderr)


@unittest.skipUnless(BASH, "bash is required")
class SecretWrites(unittest.TestCase):
    CASES = [
        ("AWS", "AK" + "IA" + "Q7RT5LM2XV9BN4KP", "deny"),
        ("Anthropic", "sk-" + "ant-api03-" + TAIL, "deny"),
        ("OpenAI project", "sk-" + "proj-" + TAIL, "deny"),
        ("legacy sk-", "sk-" + TAIL, "deny"),
        ("GitHub classic", "gh" + "p_" + TAIL[:36], "deny"),
        ("GitHub fine-grained", "github" + "_pat_" + TAIL + TAIL, "deny"),
        ("GitLab", "gl" + "pat-" + TAIL[:20], "deny"),
        ("Slack", "xo" + "xb-512345678901-" + TAIL, "deny"),
        ("Stripe", "sk" + "_live_" + TAIL, "deny"),
        ("Google", "AI" + "za" + TAIL[:35], "deny"),
        ("PEM", "-----BEGIN RSA " + "PRIVATE KEY-----", "deny"),
        ("escaped newline before key", "x\nsk-" + "ant-api03-" + TAIL, "deny"),
        ("quoted JSON", '{"key": "' + "sk-" + "ant-api03-" + TAIL + '"}', "deny"),
        ("real key after a placeholder", "AK" + "IAIOSFODNN7EXAMPLE AK" + "IAQ7RT5LM2XV9BN4KP", "deny"),
        ("documented AWS placeholder", "AK" + "IAIOSFODNN7EXAMPLE", "allow"),
        ("filler", "sk-" + "ant-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "allow"),
        ("environment variable", "const key = process.env.ANTHROPIC_API_KEY", "allow"),
        ("CSS class containing sk-", "class='task-" + "abcdefghijklmnopqrstuvwxyzabcdefghij'", "allow"),
        ("PEM with a body", "-----BEGIN " + "PRIVATE KEY-----\n" + TAIL + TAIL + "\n-----END", "deny"),
        ("PEM in a one-line string", '"-----BEGIN ' + 'PRIVATE KEY-----\\n' + TAIL + TAIL + '\\n"', "deny"),
        ("PGP", "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n\n" + TAIL + TAIL, "deny"),
        ("after an escaped newline in source", '"key:\\n' + "sk-" + "ant-api03-" + TAIL + '"', "deny"),
        ("Groq", "gs" + "k_" + TAIL + TAIL, "deny"),
        ("Supabase", "sb_" + "secret_" + TAIL, "deny"),
        ("code that looks for a PEM header", "if (s.includes('-----BEGIN " + "PRIVATE KEY-----')) reject()", "allow"),
        ("PEM template", 'KEY="-----BEGIN ' + 'PRIVATE KEY-----\\n...\\n-----END PRIVATE KEY-----"', "allow"),
        ("counting filler", "sk-" + "1234567890abcdef" * 2, "allow"),
        ("CSS class starting with sk-", "class='sk-" + "circlefadedotloadingspinner'", "allow"),
        ("Firebase web config", "{ apiKey: 'AI" + "za" + TAIL[:35] + "', authDomain: 'a.firebaseapp.com' }", "allow"),
        ("Stripe test key", "sk" + "_test_" + TAIL, "allow"),
    ]

    def test_write(self):
        run_cases(self, "block-secret-writes.sh", self.CASES,
                  lambda c: {"tool_name": "Write", "tool_input": {"file_path": "a.ts", "content": c[1]}})

    def test_edit_that_removes_a_key_is_allowed(self):
        key = "sk-" + "ant-api03-" + TAIL
        edit = {"file_path": "a.ts", "old_string": key, "new_string": "process.env.KEY"}
        self.assertEqual(decision("block-secret-writes.sh", {"tool_name": "Edit", "tool_input": edit}), "allow")
        edit = {"file_path": "a.ts", "old_string": "process.env.KEY", "new_string": key}
        self.assertEqual(decision("block-secret-writes.sh", {"tool_name": "Edit", "tool_input": edit}), "deny")

    def test_edit_next_to_an_existing_key(self):
        key, other = ("sk-" + "ant-api03-" + tail for tail in (TAIL, TAIL[::-1]))
        for added, expected in (("port = 2", "allow"), (f"other = {other}", "deny")):
            edit = {"file_path": "a.py", "old_string": f"key = {key}\nport = 1", "new_string": f"key = {key}\n{added}"}
            self.assertEqual(decision("block-secret-writes.sh", {"tool_name": "Edit", "tool_input": edit}), expected)

    def test_notebook_source(self):
        payload = {"tool_name": "NotebookEdit", "tool_input": {"new_source": "k='" + "sk-" + "ant-api03-" + TAIL + "'"}}
        self.assertEqual(decision("block-secret-writes.sh", payload), "deny")


@unittest.skipUnless(BASH, "bash is required")
class ProofGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {"CLAUDE_PLUGIN_OPTION_PROOF_GATE": "true", "CLAUDE_PLUGIN_DATA": Path(self.tmp.name).as_posix(), "CLAUDE_PROJECT_DIR": ""}

    def send(self, event, **fields):
        payload = {"session_id": "s-1", "cwd": "/work/app", "hook_event_name": event, **fields}
        return run_hook("proof-gate.sh", payload, self.env)

    def edit(self, path):
        self.send("PostToolUse", tool_name="Edit", tool_input={"file_path": path, "old_string": "a", "new_string": "b"})

    def shell(self, command, ok=True, **extra):
        self.send("PostToolUse" if ok else "PostToolUseFailure", tool_name="Bash", tool_input={"command": command, **extra})

    def stop(self, message="Done.", active=False):
        return self.send("Stop", stop_hook_active=active, last_assistant_message=message)

    def test_unverified_edit_is_sent_back_once(self):
        self.edit("/work/app/src/pay.ts")
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("src/pay.ts", out["reason"])
        self.assertIsNone(self.stop(), "the same edits must not be reported twice")

    def test_passing_check_after_the_edit_satisfies_it(self):
        self.edit("/work/app/src/pay.ts")
        self.shell("npm test")
        self.assertIsNone(self.stop())

    def test_edit_after_the_check_is_not_covered(self):
        self.shell("npm test")
        self.edit("/work/app/src/pay.ts")
        self.assertEqual(self.stop()["decision"], "block")

    def test_failed_and_masked_checks_do_not_count(self):
        self.edit("/work/app/src/pay.ts")
        self.shell("pytest -q", ok=False)
        self.assertIn("failed", self.stop()["reason"])
        self.edit("/work/app/src/pay.ts")
        self.shell("npm test 2>&1 | tail -5")
        self.assertIn("exit code", self.stop()["reason"])

    def test_mentioning_a_runner_is_not_running_it(self):
        self.edit("/work/app/src/pay.ts")
        self.shell("grep pytest setup.cfg")
        self.assertEqual(self.stop()["decision"], "block")

    def test_wrapped_and_chained_checks_count(self):
        self.edit("/work/app/src/pay.ts")
        self.shell("cd api && CI=1 uv run pytest -q")
        self.assertIsNone(self.stop())

    def test_no_loop_and_no_noise(self):
        self.edit("/work/app/src/pay.ts")
        self.assertIsNone(self.stop(active=True))
        self.assertIsNone(self.stop(message="Not verified: no test runner is installed here."))

    def test_docs_and_outside_files_are_ignored(self):
        self.edit("/work/app/README.md")
        self.edit("/tmp/scratch.py")
        self.assertIsNone(self.stop())

    def test_windows_paths(self):
        payload = {"session_id": "s-1", "cwd": "C:\\Work\\App", "tool_name": "Write",
                   "hook_event_name": "PostToolUse",
                   "tool_input": {"file_path": "C:\\Work\\App\\src\\pay.ts", "content": "x"}}
        run_hook("proof-gate.sh", payload, self.env)
        self.assertIn("src/pay.ts", self.stop()["reason"])

    # P = a check whose failure would show, M = a check whose result is hidden, - = no check.
    JUDGED = {
        "P": ["npm test", "npm run test:unit -- --run", "cd api && uv run pytest -q", "CI=1 npm t", "set -o pipefail; npm test | tail",
              "pnpm --filter web test", "npm --prefix web test", "npm -w web test", "yarn workspace web test", "pnpm vitest run",
              "npx turbo run test", "npx nx test", "nx run web:lint", ".venv/bin/pytest", "./node_modules/.bin/jest", "python manage.py test",
              "uv run --extra dev pytest", "node --test", "timeout 60 npm test", "npx --yes vitest run", "python -B -m unittest discover",
              "docker compose exec -T web pytest", "go test -run 'TestA|TestB' ./...", "pytest -k 'a|b'", "jest -t 'a; b'",
              "npm run lint\nnpm test", "npm test > out.log 2>&1", "(cd web && npm test)", "npm test && echo ok", "make", "make -j4 test",
              "npm test || exit 1", "npm test || { echo failed; exit 1; }", "set -e\nnpm test\necho ok", "./gradlew :app:testDebug",
              "ruff format --check .", "npx tsc --noEmit", "cargo +nightly test", "npm test  # unit tests"],
        "M": ["npm test 2>&1 | tail -5", "npm test || true", "npm test; echo done", "pytest -q &", "npm test | tee log && echo ok",
              "npm test\necho done"],
        "-": ["npm ci", "npm install", "make clean", "make install", "make dev", "ruff format .", "biome format --write .", "npx tsc --version",
              "tsc --init", "pytest --collect-only", "./gradlew clean", "mvn dependency:tree", "npm run test-data:generate",
              "npm run build-storybook", "npm run test:watch", "grep pytest setup.cfg", "echo 'npm test'", "git commit -m 'npm test; done'",
              "cat <<'EOF' > ci.sh\nnpm test\nEOF", "pip install pytest", "which jest", "npx vitest --help", "prettier --write ."],
    }

    def test_which_commands_count_as_a_check(self):
        cases = [(command, verdict) for verdict, commands in self.JUDGED.items() for command in commands]
        main = Path(self.tmp.name) / "main.awk"
        main.write_text('BEGIN { RS = "\\036" }\n{ verdict = judge($0, 0); print (verdict == "" ? "-" : verdict) }\n', encoding="utf-8", newline="\n")
        result = subprocess.run(
            [BASH, "-c", 'LC_ALL=C awk -f "$0/json-fields.awk" -f "$0/shell-text.awk" -f "$0/proof-gate.awk" -f "$1"',
             (SCRIPTS / "lib").as_posix(), main.as_posix()],
            input="\x1e".join(command for command, _ in cases).encode(), capture_output=True, timeout=60, check=True)
        verdicts = result.stdout.decode().split()
        self.assertEqual(len(verdicts), len(cases))
        for (command, expected), actual in zip(cases, verdicts):
            with self.subTest(command=command):
                self.assertEqual(actual, expected)

    def test_background_check_proves_nothing(self):
        self.edit("/work/app/src/pay.ts")
        self.shell("npm test", run_in_background=True)
        self.assertIn("background", self.stop()["reason"])

    def test_edit_outside_the_current_folder_but_inside_the_project(self):
        self.env["CLAUDE_PROJECT_DIR"] = "/work"
        self.edit("/work/web/src/a.ts")
        self.assertIn("web/src/a.ts", self.stop()["reason"])

    def test_wording(self):
        for message, accepted in (("I didn\u2019t run the tests.", True), ("No tests were run.", True),
                                  ("Changed it without running the tests.", True),
                                  ("All previously untested branches now pass.", False), ("I did not run into problems.", False)):
            with self.subTest(message=message):
                self.edit("/work/app/src/pay.ts")
                self.assertEqual(self.stop(message=message) is None, accepted)

    def test_project_pattern(self):
        self.env["PROOF_GATE_CHECKS"] = "scripts/smoke\\.sh"
        self.edit("/work/app/src/pay.ts")
        self.shell("bash scripts/smoke.sh")
        self.assertIsNone(self.stop())
        self.env["PROOF_GATE_CHECKS"] = "smoke("
        self.edit("/work/app/src/pay.ts")
        self.shell("npm test")
        self.assertIsNone(self.stop(), "an invalid pattern must not switch the gate off")

    def test_off_by_default(self):
        self.env["CLAUDE_PLUGIN_OPTION_PROOF_GATE"] = ""
        self.edit("/work/app/src/pay.ts")
        self.assertIsNone(self.stop())


if __name__ == "__main__":
    unittest.main()
