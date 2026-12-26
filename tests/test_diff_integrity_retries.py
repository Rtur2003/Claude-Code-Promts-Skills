"""Tests for what diff-integrity says about retries of tests. No network, standard library only."""

import unittest

from test_diff_integrity import CI, JOB, PACKAGE, edit, file_diff
from test_diff_integrity_assertions import MEDIUM, QUIET
from test_diff_integrity_settings import Table

FOUND, NOTHING = (MEDIUM, {"added-retry"}), (QUIET, set())
PY, JS, TITLE = "tests/test_pay.py", "tests/pay.test.ts", "it('pays', async () => {"
PLAYWRIGHT, GITLAB, GRADLE = "playwright.config.ts", ".gitlab-ci.yml", "build.gradle"


def step(old, new, extra=()):
    return edit(CI, JOB, [f"      - run: {old}"], [f"      - run: {new}", *extra], [])


def new_file(path, lines):
    return file_diff(path, [], lines).replace(f"--- a/{path}", "new file mode 100644\n--- /dev/null")


def action(command, uses="nick-fields/retry@v3", attempts=3):
    return [f"      - uses: {uses}", "        with:", f"          max_attempts: {attempts}", f"          command: {command}"]


class Retries(Table):
    def test_marks_in_test_files(self):
        python = lambda mark: edit(PY, ["import pytest", ""], [], mark, ["def test_pay():", "    assert pay() == 5"])
        self.check([
            ("pytest", FOUND, python(["@pytest.mark.flaky(reruns=5)"])),
            ("pytest, several lines", FOUND, python(["@pytest.mark.flaky(", "    reruns=5,", ")"])),
            ("flaky package", FOUND, python(["@flaky(max_runs=3)"])),
            ("flaky without a number", FOUND, python(["@flaky"])),
            ("tenacity on a test", FOUND, python(["@retry(stop=stop_after_attempt(3))"])),
            ("tenacity on a helper", NOTHING, edit(PY, [], [], ["@retry(stop=stop_after_attempt(3))"], ["def fetch_page():", "    return get()"])),
            ("no rerun", NOTHING, python(["@pytest.mark.flaky(reruns=0)"])),
            ("jest", FOUND, edit(JS, [], [], ["jest.retryTimes(2)"], [TITLE])),
            ("mocha", FOUND, edit("test/a.js", [TITLE], [], ["  this.retries(2)"], ["})"])),
            ("playwright", FOUND, edit(JS, [], [], ["test.describe.configure({ retries: 2 })"], [TITLE])),
            ("vitest, second place", FOUND, edit(JS, [], ["it('pays', async () => {"], ["it('pays', { retry: 3 }, async () => {"], ["  expect(pay()).toBe(5)", "})"])),
            ("vitest, last place", FOUND, edit(JS, [TITLE, "  expect(pay()).toBe(5)"], ["})"], ["}, { retry: 3 })"], [])),
            ("vitest, own line", FOUND, edit(JS, ["it('pays', {"], [], ["  retry: 3,"], ["}, async () => {", "  expect(pay()).toBe(5)", "})"])),
            ("java", FOUND, edit("src/test/java/PayTest.java", [], ["  @Test"], ["  @RetryingTest(3)"], ["  void pays() {}"])),
            ("c#", FOUND, edit("tests/PayTests.cs", ["    [Test]"], [], ["    [Retry(3)]"], ["    public void Pays() {}"])),
            ("ruby", FOUND, edit("spec/pay_spec.rb", [], ["  it 'pays' do"], ["  it 'pays', retry: 3 do"], ["    expect(pay).to eq(5)"])),
        ])

    def test_a_client_that_tries_again_is_no_retry_of_a_test(self):
        self.check([
            ("client in a test", NOTHING, edit(JS, [TITLE], [], ["  const client = new Client({ retries: 3 })", "  const other = connect(url, {", "    retry: 3,", "  })"], ["})"])),
            ("client on one line", NOTHING, edit(JS, [], [], ["it('gives up', () => { connect(url, { retry: 3 }) })"], [])),
            ("a callback of another call", NOTHING, edit(JS, [TITLE, "  client.get(url, () => {", "    done()"], [], ["  }, { retry: 3 })"], ["})"])),
            ("session in python", NOTHING, edit(PY, ["def test_pay():"], [], ["    s = Session(retries=3)", "    assert s.get('/').ok"], [])),
            ("product code", NOTHING, file_diff("src/api.ts", ["  retries: 1,"], ["  retries: 5,"])),
            ("product decorator", NOTHING, edit("src/api.py", [], [], ["@retry(stop=stop_after_attempt(3))"], ["def fetch():"])),
            ("resilience4j", NOTHING, edit("src/test/java/A.java", [], [], ["  @Retry(name = \"backend\")"], ["  String call() { return x; }"])),
            ("reads the number", NOTHING, edit("test/a.js", [TITLE], [], ["  expect(this.retries()).to.equal(-1)"], ["})"])),
            ("quoted code", NOTHING, edit("tests/plugin.test.ts", [], [], ["const code = \"jest.retryTimes(2)\""], [])),
            ("curl", NOTHING, step("curl -f https://example.com/a", "curl --retry 5 -f https://example.com/a")),
            ("curl before the tests", NOTHING, step("npm test", "curl --retry 5 -fsO https://example.com/a && npm test")),
            ("install", NOTHING, step("pip install pytest", "pip install --retries 5 pytest || pip install pytest")),
            ("action around an install", NOTHING, edit(CI, JOB, [], action("npm ci"), ["      - run: npm test"])),
            ("health check", NOTHING, edit(CI, JOB, [], ["      - run: docker run --health-retries 5 db"], ["      - run: npm test"])),
        ])

    def test_raised_lowered_moved(self):
        mark = lambda old, new: edit(PY, [], [f"@pytest.mark.flaky(reruns={old})"], [f"@pytest.mark.flaky(reruns={new})"], ["def test_pay():", "    assert pay() == 5"])
        config = lambda old, new: edit(PLAYWRIGHT, ["export default defineConfig({"], [f"  retries: {old},"] if old else [], [f"  retries: {new},"], ["})"])
        self.check([
            ("raised", FOUND, mark(2, 5)), ("lowered", NOTHING, mark(5, 2)),
            ("new setting", FOUND, config("", "process.env.CI ? 2 : 0")),
            ("raised in CI", FOUND, config("process.env.CI ? 1 : 0", "process.env.CI ? 3 : 0")),
            ("from zero", FOUND, config("0", "2")),
            ("less outside CI", NOTHING, config("2", "process.env.CI ? 2 : 0")),
            ("off", NOTHING, config("2", "0")),
            ("off by name", NOTHING, config("", "process.env.CI ? undefined : false")),
            ("a new runner", NOTHING, new_file("tests/e2e/" + PLAYWRIGHT, ["export default { retries: 2 }"])),
            ("a new test", FOUND, new_file(JS, ["jest.retryTimes(2)", TITLE, "  expect(pay()).toBe(5)", "})"])),
        ])
        self.assertIn("now gets 5 more tries, and used to get 2", str(self.findings(mark(2, 5))))

    def test_settings_of_the_runner(self):
        self.check([
            ("vitest", FOUND, edit("vitest.config.ts", ["  test: {"], [], ["    retry: 2,"], ["  },"])),
            ("cypress", FOUND, edit("cypress.config.js", ["  e2e: {"], ["    retries: 0,"], ["    retries: { runMode: 2, openMode: 0 },"], ["  },"])),
            ("cypress, own lines", FOUND, edit("cypress.json", ["{"], [], ['  "retries": {', '    "runMode": 2,', '    "openMode": 0', "  },"], ["}"])),
            ("surefire", FOUND, edit("pom.xml", ["<configuration>"], [], ["  <rerunFailingTestsCount>2</rerunFailingTestsCount>"], ["</configuration>"])),
            ("gradle", FOUND, edit(GRADLE, ["test {", "  retry {"], [], ["    maxRetries = 3"], ["  }", "}"])),
            ("gradle, a client", NOTHING, edit(GRADLE, ["download {"], [], ["    maxRetries = 3"], ["}"])),
            ("nextest", FOUND, file_diff(".config/nextest.toml", ["retries = 0"], ["retries = { backoff = \"fixed\", count = 2, delay = \"1s\" }"])),
            ("addopts", FOUND, edit("pyproject.toml", ["[tool.pytest.ini_options]"], ['addopts = "-q"'], ['addopts = "-q --reruns 3"'], [])),
            ("a project that a test reads", NOTHING, file_diff("fixtures/demo/.config/nextest.toml", ["retries = 0"], ["retries = 5"])),
            ("a tool of the project", NOTHING, edit("pyproject.toml", ["[tool.fetcher]"], ["retries = 1"], ["retries = 3"], [])),
        ])

    def test_pipelines(self):
        self.check([
            ("option", FOUND, step("pytest -q", "pytest -q --reruns 3")),
            ("option, raised", FOUND, step("npx playwright test --retries=1", "npx playwright test --retries=3")),
            ("option, the same", NOTHING, step("npx playwright test --retries=2", "npx playwright test --retries=2 --reporter=dot")),
            ("option on its own line", FOUND, edit(CI, [*JOB, "      - run: |", "          npx playwright test \\"], [], ["            --retries 3 \\"], ["            --reporter dot"])),
            ("surefire", FOUND, step("mvn verify", "mvn verify -Dsurefire.rerunFailingTestsCount=2")),
            ("again", FOUND, step("npm test", "npm test || npm test")),
            ("again after a pause", FOUND, step("npm test", "npm test || (sleep 5 && npm test)")),
            ("again, only the failed ones", (MEDIUM, {"added-retry", "narrowed-check"}), step("pytest tests", "pytest tests || pytest --lf")),
            ("another command", NOTHING, step("npm test", "npm test || npm run report")),
            ("loop", FOUND, step("npm test", "for i in 1 2 3; do npm test && break; done")),
            ("loop that looks for a flaky test", NOTHING, step("npm test", "for i in 1 2 3; do npm test || exit 1; done")),
            ("wrapper", FOUND, step("npm test", "./ci/retry.sh 3 npm test")),
            ("package script", FOUND, file_diff(PACKAGE, ['    "test": "vitest run",'], ['    "test": "vitest run || vitest run",'])),
            ("package script, option", FOUND, file_diff(PACKAGE, ['    "test": "vitest run",'], ['    "test": "vitest run --retry=3",'])),
            ("action", FOUND, edit(CI, JOB, ["      - run: npm test"], action("npm test"), [])),
            ("action, newer version", NOTHING, edit(CI, JOB, action("npm test")[:1], action("npm test", "nick-fields/retry@v4")[:1], action("npm test")[1:])),
            ("action, more attempts", FOUND, edit(CI, [*JOB, *action("npm test")[:2]], ["          max_attempts: 3"], ["          max_attempts: 5"], ["          command: npm test"])),
            ("gitlab", FOUND, edit(GITLAB, ["unit:", "  script:", "    - npm test"], [], ["  retry: 2"], [])),
            ("gitlab, other job", NOTHING, edit(GITLAB, ["unit:", "  script:", "    - npm test", "deploy:", "  script:", "    - ./deploy.sh"], [], ["  retry: 2"], [])),
            ("gitlab, broken runner", NOTHING, edit(GITLAB, ["unit:", "  script:", "    - npm test"], [], ["  retry:", "    max: 2", "    when: runner_system_failure"], [])),
            ("gitlab, any failure", FOUND, edit(GITLAB, ["unit:", "  script:", "    - npm test"], [], ["  retry:", "    max: 2"], [])),
            ("circleci", FOUND, edit(".circleci/config.yml", ["jobs:", "  unit:", "    steps:", "      - run: npm test", "workflows:", "  all:"], [], ["    max_auto_reruns: 3"], ["    jobs:", "      - unit"])),
            ("circleci, one step", NOTHING, edit(".circleci/config.yml", ["jobs:", "  unit:", "    steps:", "      - run: npm test", "      - run:", "          command: ./deploy.sh"], [], ["          max_auto_reruns: 3"], [])),
            ("circleci, the step of the tests", FOUND, edit(".circleci/config.yml", ["jobs:", "  unit:", "    steps:", "      - run:", "          command: npm test"], [], ["          max_auto_reruns: 3"], [])),
            ("jenkins", FOUND, edit("Jenkinsfile", ["stage('Test') {", "  steps {"], ["    sh 'npm test'"], ["    retry(3) {", "      sh 'npm test'", "    }"], ["  }", "}"])),
        ])


if __name__ == "__main__":
    unittest.main()
