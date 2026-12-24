"""Tests for plugins/apei-infra/skills/workflow-audit. Workflows are written to temporary folders and only read."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plan_risk import load
from test_scripts import TempCase, call_main, write

tool = load("workflow-audit", "audit_workflows.py")
SHA = "0123456789abcdef0123456789abcdef01234567"
OLD = f"actions/checkout@{SHA} # v4.2.2"


def workflow(on, steps, job="", top="permissions: {contents: read}"):
    body = "\n".join("      " + line for line in steps.strip("\n").split("\n"))
    extra = "".join(f"    {line}\n" for line in job.strip("\n").split("\n") if line)
    return f"name: W\non: {on}\n{top}\njobs:\n  a:\n    runs-on: ubuntu-latest\n{extra}    steps:\n{body}\n"


class WorkflowCase(TempCase):
    def setUp(self):
        super().setUp()
        if "base" not in self._testMethodName:  # no repository here, so do not start git to find that out
            patch = mock.patch.object(tool.apei_report, "git", return_value=None)
            patch.start()
            self.addCleanup(patch.stop)

    def check(self, files, *args):
        if isinstance(files, str):
            files = {".github/workflows/ü 1.yml": files}
        write(self.root, files)
        code, self.output = call_main(tool, self.root, "--format", "json", *args)
        self.data = json.loads(self.output)
        return {(f["severity"], f["rule"]) for f in self.data["findings"]}, code

    def rules(self, *args, **kwargs):
        return self.check(workflow(*args, **kwargs))[0]


class Expressions(unittest.TestCase):
    def test_what_can_come_out(self):
        def out(text):
            return tool.sources(tool.parse(text))
        self.assertEqual(out("github.event.issue.title"), ["github.event.issue.title"])
        self.assertEqual(out("github.event['issue'].title || 'x'"), ["github.event.issue.title"])
        self.assertEqual(out("format('{0} it''s', github.head_ref)"), ["github.head_ref"])
        self.assertEqual(out("contains(github.event.issue.title, 'a') && 'b'"), [])
        self.assertEqual(out("github.event.issue.title == 'a'"), [])
        self.assertEqual(out("toJSON(github.event.commits.*.message)"), ["github.event.commits.*.message"])
        self.assertIsNone(tool.parse("a ==== b"))

    def test_guards(self):
        def passes(text, event):
            return tool.possible(tool.condition(text), event)[0]
        self.assertFalse(passes("github.event.pull_request.head.repo.full_name == github.repository", "pull_request_target"))
        self.assertFalse(passes("${{ !github.event.pull_request.head.repo.fork }}", "pull_request_target"))
        self.assertFalse(passes("contains(fromJSON('[\"OWNER\",\"MEMBER\"]'), github.event.comment.author_association)", "issue_comment"))
        self.assertFalse(passes("github.event_name == 'push' && x || github.event.pull_request.merged == true", "pull_request_target"))
        self.assertFalse(passes("github.event.workflow_run.event == 'push'", "workflow_run"))
        self.assertTrue(passes("contains(fromJSON('[\"MEMBER\",\"CONTRIBUTOR\"]'), github.event.comment.author_association)", "issue_comment"))
        self.assertTrue(passes("github.event.workflow_run.head_branch == 'main'", "workflow_run"))  # a fork may call its branch main
        self.assertTrue(passes("github.actor != 'dependabot[bot]'", "pull_request_target"))
        self.assertTrue(passes("contains(github.event.comment.body, '/deploy')", "issue_comment"))


class Injection(WorkflowCase):
    def test_strangers_text_in_a_script(self):
        self.assertEqual(self.rules("issues", "- run: |\n    echo ok\n    echo \"${{ github.event.issue.title }}\""), {("HIGH", "script-injection")})
        self.assertEqual(self.data["findings"][0]["line"], 10)
        self.assertEqual(self.rules("pull_request", "- run: echo ${{ github.head_ref }}"), {("MEDIUM", "script-injection")})
        self.assertEqual(self.rules("push", "- run: echo '${{ github.event.head_commit.message }}'"), {("MEDIUM", "script-injection")})
        self.assertEqual(self.rules("issue_comment", f"- uses: actions/github-script@{SHA}\n  with:\n    script: |\n      console.log(`${{{{ github.event.comment.body }}}}`)"), {("HIGH", "script-injection")})

    def test_through_env_and_job_outputs(self):
        self.assertEqual(self.rules("issues", "- run: echo ${{ env.T }}", job="env: {T: '${{ github.event.issue.body }}'}"), {("HIGH", "script-injection")})
        text = "on: issues\npermissions: {}\njobs:\n  a:\n    runs-on: x\n    outputs: {t: '${{ github.event.issue.title }}'}\n    steps: [{run: ls}]\n  b:\n    needs: a\n    runs-on: x\n    steps: [{run: 'echo ${{ needs.a.outputs.t }}'}]\n"
        self.assertEqual(self.check(text)[0], {("HIGH", "script-injection")})

    def test_ordinary_use_is_quiet(self):
        for on, step in (("issues", "- run: echo \"$T\"\n  env: {T: '${{ github.event.issue.title }}'}"), ("issues", "- run: echo ${{ github.event.issue.number }}"), ("pull_request_target", "- run: echo ${{ github.event.pull_request.head.sha }} ${{ github.actor }}"),
                         ("push", "- run: echo ${{ github.ref_name }} ${{ inputs.version }} ${{ github.head_ref }}"), ("issues", "- run: echo ${{ contains(github.event.issue.title, 'x') }}"),
                         ("workflow_dispatch", "- run: echo ${{ github.event.issue.title }}")):
            self.assertEqual(self.rules(on, step), set(), step)

    def test_guarded_jobs(self):
        guard = "if: github.event.comment.author_association == 'OWNER'"
        self.assertEqual(self.rules("issue_comment", "- run: echo ${{ github.event.comment.body }}", job=guard), set())
        self.assertEqual(self.rules("issue_comment", "- run: echo ${{ github.event.issue.title }}", job=guard), {("MEDIUM", "script-injection")})

    def test_local_action_that_pastes_its_input(self):
        action = "name: x\ninputs: {t: {}}\nruns:\n  using: composite\n  steps:\n    - run: echo ${{ inputs.t }}\n      shell: bash\n"
        files = {".github/actions/x/action.yml": action, ".github/workflows/w.yml": workflow("issues", "- uses: ./.github/actions/x\n  with: {t: '${{ github.event.issue.title }}'}")}
        self.assertEqual(self.check(files)[0], {("HIGH", "script-injection"), ("LOW", "input-in-script")})
        self.assertIn("line 6", self.output)

    def test_environment_file(self):
        step = "- run: echo \"B=$B\" >> $GITHUB_ENV\n  env: {B: '${{ github.event.issue.body }}'}"
        self.assertEqual(self.rules("issues", step), {("HIGH", "environment-injection")})
        self.assertEqual(self.rules("issues", step.replace("GITHUB_ENV", "GITHUB_OUTPUT")), set())


class PullRequestCode(WorkflowCase):
    def steps(self, uses=OLD, extra="", run="npm ci"):
        return f"- uses: {uses}\n  with:\n    ref: ${{{{ github.event.pull_request.head.sha }}}}{extra}\n- run: {run}"

    def test_built_with_a_secret(self):
        secret = "env: {T: '${{ secrets.DEPLOY }}'}"
        self.assertEqual(self.rules("pull_request_target", self.steps(), job=secret), {("HIGH", "pr-code-in-privileged-job")})
        self.assertIn("npm ci", self.data["findings"][0]["message"])
        self.assertEqual(self.rules("pull_request_target", self.steps()), {("MEDIUM", "pr-code-in-privileged-job")})  # read-only token, no secret
        self.assertEqual(self.rules("pull_request_target", self.steps(run="wc -l README.md"), job=secret), {("MEDIUM", "pr-code-in-privileged-job")})
        self.assertEqual(self.rules("pull_request", self.steps(), job=secret), set())

    def test_checkout_that_refuses_forks(self):
        secret = "env: {T: '${{ secrets.DEPLOY }}'}"
        for uses in ("actions/checkout@v4", f"actions/checkout@{SHA} # v7.0.1"):
            self.rules("pull_request_target", self.steps(uses), job=secret)
            found = next(f for f in self.data["findings"] if f["rule"] == "pr-code-in-privileged-job")
            self.assertEqual(found["severity"], "MEDIUM")
            self.assertIn("refuses", found["message"])
        self.assertIn(("HIGH", "pr-code-in-privileged-job"), self.rules("pull_request_target", self.steps("actions/checkout@v7", "\n    allow-unsafe-pr-checkout: true"), job=secret))

    def test_fetch_without_checkout_and_gates(self):
        secret = "env: {T: '${{ secrets.DEPLOY }}'}"
        self.assertEqual(self.rules("pull_request_target", "- run: git fetch origin pull/${{ github.event.number }}/head:pr\n- run: node scripts/diff.js", job=secret), set())
        self.assertEqual(self.rules("issue_comment", "- run: gh pr checkout 1\n- run: make test", job=secret), {("HIGH", "pr-code-in-privileged-job")})
        for gate in ("if: github.event.pull_request.head.repo.fork == false", "if: github.event.pull_request.merged"):
            self.assertEqual(self.rules("pull_request_target", self.steps(), job=secret + "\n" + gate), set(), gate)
        self.assertEqual(self.rules("pull_request_target", self.steps(), job=secret + "\nenvironment: preview"), {("MEDIUM", "pr-code-in-privileged-job")})
        self.assertEqual(self.rules("{pull_request_target: {types: [labeled]}}", self.steps(), job=secret), {("MEDIUM", "pr-code-in-privileged-job")})

    def test_workflow_run_follows_its_upstream(self):
        later = workflow("{workflow_run: {workflows: [CI], types: [completed]}}", f"- uses: {OLD}\n  with: {{ref: '${{{{ github.event.workflow_run.head_sha }}}}'}}\n- run: make", job="env: {T: '${{ secrets.DEPLOY }}'}")
        first = "name: CI\non: %s\npermissions: {}\njobs: {a: {runs-on: x, steps: [{run: ls}]}}\n"
        self.assertEqual(self.check({".github/workflows/b.yml": later, ".github/workflows/a.yml": first % "pull_request"})[0], {("HIGH", "pr-code-in-privileged-job")})
        self.assertEqual(self.check({".github/workflows/a.yml": first % "push"})[0], set())
        self.assertEqual(self.check({".github/workflows/a.yml": (first % "push").replace("CI", "Ci")})[0], {("MEDIUM", "dead-trigger"), ("HIGH", "pr-code-in-privileged-job")})


class Agents(WorkflowCase):
    CLAUDE = f"- uses: anthropics/claude-code-action@{SHA}\n  with:\n    anthropic_api_key: ${{{{ secrets.ANTHROPIC_API_KEY }}}}\n"
    WRITE = "permissions: {contents: write}"

    def test_default_gate_is_no_finding(self):
        self.assertEqual(self.rules("issue_comment", self.CLAUDE, top=self.WRITE), set())
        self.assertIn("only through a maintainer", self.agent_line())

    def agent_line(self):
        return next(line for line in call_main(tool, self.root)[1].splitlines() if " job a, " in line)

    def test_opened_to_everyone(self):
        opened = self.CLAUDE + "    allowed_non_write_users: '*'\n"
        self.assertEqual(self.rules("issues", opened, top=self.WRITE), {("HIGH", "agent-open-to-strangers")})
        self.assertIn("outsider input YES", self.agent_line())
        self.assertEqual(self.rules("issues", opened, top="permissions: {issues: write}"), {("MEDIUM", "agent-open-to-strangers")})
        self.assertEqual(self.rules("issues", opened + "    claude_args: '--allowedTools \"Read,Bash(gh issue view:*)\"'\n", top=self.WRITE), {("MEDIUM", "agent-open-to-strangers")})
        self.assertEqual(self.rules("push", opened, top=self.WRITE), set())

    def test_other_agents(self):
        for step in ("- run: |\n    npm i -g x\n    claude -p \"$T\" --model opus", f"- uses: google-github-actions/run-gemini-cli@{SHA}", f"- uses: openai/codex-action@{SHA}\n  with: {{allow-users: '*'}}",
                     "- run: npx -y @openai/codex exec \"$T\"", "- run: copilot --allow-all-tools -p \"$T\""):
            self.assertEqual(self.rules("issues", step, top=self.WRITE), {("HIGH", "agent-open-to-strangers")}, step)
        for step in ("- run: claude --version", "- run: claude plugin validate .", "- run: echo claude -p", f"- uses: openai/codex-action@{SHA}"):
            self.assertEqual(self.rules("issues", step, top=self.WRITE), set(), step)

    def test_agent_in_a_strangers_checkout(self):
        steps = f"- uses: {OLD}\n  with: {{ref: '${{{{ github.event.pull_request.head.sha }}}}'}}\n- run: claude -p review\n  env: {{ANTHROPIC_API_KEY: '${{{{ secrets.K }}}}'}}"
        self.assertIn(("HIGH", "pr-code-in-privileged-job"), self.rules("pull_request_target", steps))


class Supply(WorkflowCase):
    def test_pinning(self):
        self.assertEqual(self.rules("push", "- uses: acme/deploy@v3\n  with: {key: '${{ secrets.KEY }}'}"), {("MEDIUM", "unpinned-action")})
        self.assertIn("receives KEY", self.output)
        self.assertEqual(self.rules("push", "- uses: actions/setup-node@v6"), {("LOW", "unpinned-action")})
        self.assertEqual(self.rules("push", f"- uses: acme/deploy@{SHA}\n- uses: ./local\n- uses: $/local\n- uses: docker://alpine:3"), set())

    def test_lockfile_covers_actions_but_not_reusable_workflows(self):
        lock = "version: 'v0.0.3'\nworkflows:\n  '.github/workflows/w.yml': ['acme/deploy@v3']\ndependencies: {}\n"
        text = workflow("push", "- uses: acme/deploy@v3")
        self.assertEqual(self.check({".github/workflows/w.yml": text, ".github/workflows/actions.lock": lock})[0], set())
        self.assertEqual(self.check({".github/workflows/w.yml": text + "  b:\n    uses: acme/flows/.github/workflows/x.yml@v1\n"})[0], {("MEDIUM", "unpinned-action")})

    def test_tokens_and_secrets(self):
        self.assertEqual(self.rules("push", "- run: ls", top="permissions: write-all"), {("MEDIUM", "wide-token")})
        self.assertEqual(self.rules("issues", "- run: ls", top="permissions: write-all"), {("HIGH", "wide-token")})
        self.assertEqual(self.rules("push", "- run: ls", top="env: {A: b}"), {("LOW", "no-permissions")})
        self.assertEqual(self.rules("push", "- run: ls", top="env: {A: b}", job="permissions: {}"), set())
        self.assertEqual(self.rules("push", f"- uses: acme/x@{SHA}\n  with: {{all: '${{{{ toJSON(secrets) }}}}'}}"), {("HIGH", "all-secrets")})
        self.assertEqual(self.rules("push", "- run: ls", job="container: {image: a, credentials: {username: u, password: abc}}"), {("HIGH", "hard-coded-password")})
        inherit = "on: push\npermissions: {}\njobs: {a: {uses: %s, secrets: inherit}}\n"
        self.assertEqual(self.check(inherit % f"acme/f/.github/workflows/x.yml@{SHA}")[0], {("MEDIUM", "secrets-inherit")})
        self.assertEqual(self.check(inherit % "./.github/workflows/x.yml")[0], set())

    def test_token_in_artifact(self):
        steps = f"- uses: {OLD}\n- uses: actions/upload-artifact@{SHA}\n  with: {{path: ., include-hidden-files: true}}"
        self.assertEqual(self.rules("push", steps), {("HIGH", "token-in-artifact")})
        for text in (steps.replace(", include-hidden-files: true", ""), steps.replace("# v4.2.2", "# v6.0.2"), steps.replace("path: .", "path: dist")):
            self.assertEqual(self.rules("push", text), set())

    def test_runner_cache_and_old_commands(self):
        hosted = workflow("pull_request", "- run: ls")
        self.assertEqual(self.check(hosted.replace("ubuntu-latest", "[self-hosted, linux]"))[0], {("MEDIUM", "self-hosted-runner")})
        self.assertEqual(self.check(hosted.replace("ubuntu-latest", "[self-hosted, linux]").replace("pull_request", "push"))[0], set())
        self.assertEqual(self.rules("pull_request_target", "- run: ls", job="cache-mode: write"), {("HIGH", "cache-write")})
        self.assertEqual(self.rules("push", "- run: ls", job="cache-mode: write"), set())
        self.assertEqual(self.rules("push", "- run: ls", job="env: {ACTIONS_ALLOW_UNSECURE_COMMANDS: true}"), {("HIGH", "unsecure-commands")})


class DeadReferences(WorkflowCase):
    def test_jobs_steps_and_outputs(self):
        text = "on: push\npermissions: {}\njobs:\n  a:\n    runs-on: x\n    steps: [{id: one, run: ls}, {run: 'echo ${{ steps.one.outputs.x }}'}]\n  b:\n    needs: %s\n    runs-on: x\n    steps: [{run: 'echo ${{ %s }}'}]\n"
        self.assertEqual(self.check(text % ("[c]", "github.sha")), ({("HIGH", "unknown-job")}, 1))
        self.assertEqual(self.check(text % ("[b]", "github.sha"))[0], {("HIGH", "needs-cycle")})
        self.assertEqual(self.check(text % ("a", "needs.a.outputs.v"))[0], {("MEDIUM", "dead-reference")})
        self.assertEqual(self.check(text % ("a", "steps.one.outputs.x"))[0], {("MEDIUM", "dead-reference")})
        self.assertEqual(self.check(text % ("a", "needs.a.result")), (set(), 0))

    def test_condition_that_is_always_true(self):
        self.assertEqual(self.rules("push", "- run: ls\n  if: |\n    ${{ github.ref == 'refs/heads/main' }}"), {("HIGH", "always-true-condition")})
        self.assertEqual(self.rules("push", "- run: ls\n  if: ${{ github.ref == 'x' }} && false"), {("HIGH", "always-true-condition")})
        for text in ("if: ${{ github.ref == 'x' }}", "if: |\n    github.ref == 'x'", "if: >-\n    ${{ github.ref == 'x' }}"):
            self.assertEqual(self.rules("push", f"- run: ls\n  {text}"), set(), text)

    def test_spoofable_bot(self):
        self.assertEqual(self.rules("pull_request_target", "- run: ls", job="if: github.actor == 'dependabot[bot]'"), {("MEDIUM", "spoofable-bot-check")})
        self.assertEqual(self.rules("pull_request_target", "- run: ls", job="if: github.event.pull_request.user.login == 'dependabot[bot]'"), set())


class Commands(WorkflowCase):
    """A stranger starts a job that holds something with a comment, an issue, or a label that an issue form sets."""
    ON = "{issue_comment: {types: [created]}}"
    DEPLOY = "- run: ./ship --prod\n  env: {TOKEN: '${{ secrets.DEPLOY_TOKEN }}'}"
    RULE = "stranger-starts-job"

    def command(self, condition="github.event.issue.pull_request && startsWith(github.event.comment.body, '/deploy')", steps=DEPLOY, extra="", on=ON, **kwargs):
        found, _ = self.check(workflow(on, steps, f"if: {condition}\n{extra}", **kwargs))
        return [severity for severity, rule in found if rule == self.RULE]

    def test_comment_starts_a_deploy(self):
        self.assertEqual(self.command(), ["HIGH"])
        self.assertIn("a comment with `/deploy`", self.output)
        self.assertEqual(self.command(steps="- run: gh release create v1", extra="permissions: {contents: write}"), ["HIGH"])
        self.assertEqual(self.command("github.event.comment.body == '/triage'", "- run: gh issue edit 1", "permissions: {issues: write}"), [])  # a bot that sorts issues
        self.assertEqual(self.command("github.event.comment.body == '/deploy'", "- run: echo later", "permissions: {contents: read}"), [])  # nothing to lose

    def test_somebody_asks_who_wrote_it(self):
        self.assertEqual(self.command("contains(github.event.comment.body, '/deploy') && github.event.comment.author_association == 'OWNER' || github.event.action == 'closed'",
                                      on="{issue_comment: {types: [created]}, pull_request: {types: [closed]}}"), [])
        self.assertEqual(self.command(extra="environment: production"), [])
        self.assertEqual(self.command(steps="- uses: some-org/action-has-permission@" + SHA + "\n" + self.DEPLOY), [])
        self.assertEqual(self.command(steps=self.DEPLOY[:-2] + "', WHO: '${{ github.event.comment.user.login }}'}"), [])

    def test_what_the_job_calls_is_read(self):
        call = "- run: node tools/command.js\n  env: {TOKEN: '${{ secrets.DEPLOY_TOKEN }}'}"
        self.assertEqual(self.command(steps=call), ["MEDIUM"])  # the script may ask, and it is not here
        self.assertIn("`tools/command.js` may ask", self.output)
        write(self.root, {"tools/command.js": "run(event.comment.body)"})
        self.assertEqual(self.command(steps=call), ["HIGH"])
        write(self.root, {"tools/command.js": "if (!isTeamMember(event.comment.user?.login)) reject()"})
        self.assertEqual(self.command(steps=call), [])

    def test_label_from_an_issue_form(self):
        by_label = dict(condition="contains(github.event.issue.labels.*.name, 'deploy')", on="{issues: {types: [labeled]}}")
        self.assertEqual(self.command(**by_label), [])  # only people with triage rights set a label
        write(self.root, {".github/ISSUE_TEMPLATE/ship.yml": "name: Ship\ndescription: x\nlabels: [deploy]\nbody: []\n"})
        self.assertEqual(self.command(**by_label), ["HIGH"])  # the form sets it for whoever opens the issue
        self.assertIn("sets the label `deploy`", self.output)


class Inputs(WorkflowCase):
    def test_nothing_unreadable_and_single_file(self):
        self.assertEqual(self.check({"README.md": "x"})[1], 2)
        self.assertEqual(call_main(tool, self.root / "nope")[0], 2)
        self.assertEqual(self.check({".github/workflows/bad.yml": "on: push\n  jobs: {\n"})[1], 2)
        write(self.root, {".github/workflows/bad.yml": workflow("issues", "- run: ls"), ".github/workflows/w.yml": workflow("issues", "- run: echo ${{ github.event.issue.title }}")})
        code, output = call_main(tool, self.root / ".github" / "workflows" / "bad.yml")
        self.assertEqual(code, 0, output)
        self.assertIn("1 file checked", output)

    def test_base_and_allow(self):
        self.git("init", "-q", "-b", "trunk")
        bad = workflow("issues", "- run: echo ${{ github.event.issue.title }}")
        write(self.root, {".github/workflows/a.yml": bad})
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        self.assertEqual(self.check({}, "--base", "trunk"), (set(), 0))
        self.assertEqual(self.check({".github/workflows/b.yml": bad}, "--base", "trunk"), ({("HIGH", "script-injection")}, 1))
        self.assertEqual(self.check({".github/workflows/b.yml": bad.replace("title }}", "title }} # apei-allow: the title is checked before")}, "--base", "trunk"), (set(), 0))
        self.assertEqual(self.check({}, "--base", "nope")[1], 2)

    def test_base_sees_a_new_trigger_and_a_removed_guard(self):
        """The dangerous line itself is old in both files."""
        self.git("init", "-q", "-b", "trunk")
        run = "- run: echo ${{ github.event.%s }}"
        trigger, guard = workflow("pull_request", run % "pull_request.title"), workflow("issues", run % "issue.title", "if: github.event.issue.author_association == 'OWNER'")
        write(self.root, {".github/workflows/t.yml": trigger, ".github/workflows/g.yml": guard, ".github/workflows/old.yml": workflow("issues", run % "issue.body")})
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        changed = {".github/workflows/t.yml": trigger.replace("on: pull_request", "on: pull_request_target")}
        self.assertEqual(self.check(changed, "--base", "trunk"), ({("HIGH", "script-injection")}, 1))
        self.check({".github/workflows/g.yml": guard.replace("    if: github.event.issue.author_association == 'OWNER'\n", "")}, "--base", "trunk")
        self.assertEqual([f["path"][-5:] for f in self.data["findings"]], ["g.yml", "t.yml"])
        self.assertEqual(self.check({".github/workflows/t.yml": "# a note\n" + trigger, ".github/workflows/g.yml": guard}, "--base", "trunk"), (set(), 0))
        # A git hook sets GIT_DIR. The comparison may not write to the repository that it names.
        self.git("remote", "add", "origin", "https://github.com/acme/shop.git")
        before = (self.root / ".git" / "config").read_bytes()
        with mock.patch.dict("os.environ", {"GIT_DIR": str(self.root / ".git"), "GIT_WORK_TREE": str(self.root)}):
            self.assertEqual(self.check(changed, "--base", "trunk")[0], {("HIGH", "script-injection")})
            self.assertEqual(self.check({".github/workflows/t.yml": "# a note\n" + trigger}, "--base", "trunk"), (set(), 0))
        self.assertEqual((self.root / ".git" / "config").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
