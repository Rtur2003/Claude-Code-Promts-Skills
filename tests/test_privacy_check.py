"""Tests for plugins/apei-backend/skills/privacy-check. No network."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_migration_check import inside, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("privacy-check", "check_privacy")
CRED, PERSON, WHOLE = ("HIGH", "credential-in-log"), ("MEDIUM", "personal-data-in-log"), ("MEDIUM", "whole-object-in-log")


class Base(TempCase):
    def check(self, files, *args):
        write(self.root, files)
        with inside(self.root):
            return call_main(tool, *args)

    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))

    def line(self, name, code, *expected):
        output = self.check({name: code + "\n"}, name)[1]
        self.assertEqual(self.rules(output), sorted(expected), f"{code}\n{output}")


class Python(Base):
    def test_values_that_reach_the_log(self):
        for code, *expected in (
                ("logger.info('login %s', user.email)", PERSON), ("logging.warning(f'reset {password}')", CRED), ("self.logger.debug('x', extra={'t': access_token})", CRED),
                ("log.info('hdr %s', request.headers)", WHOLE), ("logger.info('b: {}'.format(request.json))", WHOLE), ("logger.info(json.dumps(user.model_dump()))", WHOLE),
                ("logger.info('a ' + data['email'])", PERSON), ("logger.error('x %s', payload.get('ssn'))", PERSON), ("logger.bind(a=1).info('x')", ), ("print(password)", CRED)):
            self.line("app.py", code, *expected)

    def test_every_kind_of_token(self):
        for word in ("api", "github", "bot", "card", "session", "reset", "deploy"):
            self.line("app.py", f"logging.info('a %s', {word}_token)", CRED)
        for name in ("aws_secret_access_key", "service_role_key"):
            self.line("app.py", f"logging.info('a %s', {name})", CRED)
        self.line("a.go", 'slog.Error("refund failed", "card_token", cardToken, "id", id)', CRED)
        for name in ("next_token", "page_token", "max_token", "eos_token", "pad_token", "current_token", "token_count", "api_tokens", "github_token_id", "aws_access_key_id", "input_token", "stop_token", "token"):
            self.line("app.py", f"logging.info('a %s', {name})")

    def test_a_script_prints_to_its_user(self):
        self.line("scripts/create-admin.js", "console.log('Password:', password)", ("MEDIUM", "credential-in-log"))
        self.line("src/admin.js", "console.log('Password:', password)", CRED)

    def test_look_alikes_stay_quiet(self):
        for code in ("logger.info('password changed for %s', user.id)", "logger.info('has token: %s', bool(token))", "logger.info('t %s', mask(user.email))", "logger.info('%s', len(password))",
                     "logger.info('%s', password is None)", "logger.info('%s', email_count)", "logger.info('%s', token_type)", "logger.info('%s', tokens)", "print(user.email)", "math.log(salary)",
                     "logger.info('sent to %s', hashlib.sha256(user.email.encode()).hexdigest())", "# logger.info(password)", "logger.info('n=%s', user.email_verified)", "send_mail(user.email, password)"):
            self.line("app.py", code)


class OtherLanguages(Base):
    def test_values_that_reach_the_log(self):
        for name, code, *expected in (
                ("a.ts", "console.log(`user ${user.email}`)", PERSON), ("a.ts", "logger.info({ password })", CRED), ("a.ts", "console.log('u', user)", WHOLE), ("a.ts", "console.error(JSON.stringify(req.headers))", WHOLE),
                ("a.ts", "logger.debug('t', req.headers.authorization)", CRED), ("a.ts", "console.log(req.body)", WHOLE), ("a.ts", "logger.info('x', { user: req.user })", WHOLE), ("a.rb", 'logger.info "x #{user&.email}"', PERSON), ("a.ts", "logger.info('x', { to: user!.phoneNumber })", PERSON),
                ("a.go", 'log.Printf("x %s", u.Email)', PERSON), ("a.go", 'slog.Info("x", "token", accessToken)', CRED), ("A.java", 'log.info("x {}", user.getEmail());', PERSON),
                ("A.kt", 'Log.d(TAG, "x $password ${user.email}")', CRED, PERSON), ("a.rb", 'Rails.logger.info "x #{user.email}"', PERSON), ("a.rb", "logger.debug(params[:password])", CRED), ("a.rb", 'logger.info "x #{params[:user][:email]}"', PERSON),
                ("a.php", "<?php\nerror_log($password . $id);", CRED), ("a.php", "<?php\nLog::info($user->email . $request->path());", PERSON), ("a.php", "<?php\nLog::info(\"x {$_POST['password']}\");", CRED),
                ("a.ts", "console.log(user.firstName)", PERSON),
                ("a.php", "<?php\nLog::info('x', ['p' => $request->password]);", CRED), ("a.php", '<?php\nerror_log("x $user->email");', PERSON),
                ("A.cs", '_logger.LogInformation("x {Mail}", user.Email);', PERSON), ("A.cs", '_logger.LogInformation($"x {password}");', CRED), ("a.vue", "<template>don't</template>\n<script>\nconsole.log(user.email)\n</script>", PERSON)):
            with self.subTest(name=name, code=code):
                self.line(name, code, *expected)

    def test_look_alikes_stay_quiet(self):
        for name, code in (("a.ts", "console.log('password reset for', user.id)"), ("a.ts", "// console.log(password)"), ("a.ts", "console.log(token ? 'yes' : 'no')"), ("a.ts", "console.log(!!password, password.length)"),
                           ("a.ts", "logger.info(redact(user))"), ("a.ts", "console.log(token)"), ("a.ts", "logger.info('x', { user, id })"), ("a.rb", "logger.info { { api_key: api_key&.id } }"), ("a.ts", "console.log(email === other)"), ("a.ts", "const s = 'console.log(password)'"),
                           ("a.ts", "console.log(res.headers)"), ("a.ts", "console.log(errors.password)"), ("a.ts", "console.log(file.fullNameTemplate, tag.name)"), ("a.php", "<?php\nLog::info('x' . strlen($password) . $id);"), ("a.go", 'log.Printf("%d", len(password))'), ("a.go", 'fmt.Sprintf("%s", password)'), ("A.java", 'log.info("password is wrong");'),
                           ("a.rb", "logger.info user.id if user.email"), ("A.cs", '_logger.LogInformation("{{password}}");'), ("A.cs", "Console.WriteLine(user.Email);")):
            with self.subTest(name=name, code=code):
                self.line(name, code)


class Go(Base):
    SERVER = 'package web\nimport "fmt"\nfunc login(w http.ResponseWriter, r *http.Request) {\n%s\n}\n'

    def test_print_and_headers_on_a_server(self):
        for code, *expected in (("fmt.Println(password)", CRED), ('fmt.Printf("x %s\\n", u.Password)', CRED), ('fmt.Fprintf(os.Stderr, "x %s", apiKey)', CRED), ("fmt.Fprintln(os.Stdout, password)", CRED), ("println(password)", CRED),
                                ("log.Println(r.Header)", WHOLE), ('log.Printf("%v", req.Header)', WHOLE), ('slog.Info("in", "h", c.Request.Header)', WHOLE), ("fmt.Println(r.Header)", WHOLE), ("log.Println(r.PostForm)", WHOLE),
                                ('log.Println(r.Header.Get("Authorization"))', CRED)):
            self.line("web/login.go", self.SERVER % code, *expected)

    def test_a_command_answers_its_user(self):
        for name, head in (("cmd/login.go", "package cmd\n"), ("main.go", "package main\n"), ("internal/login.go", 'package internal\nimport "github.com/spf13/cobra"\n')):
            self.line(name, head + "func run() {\n\tfmt.Println(password)\n}\n", ("MEDIUM", "credential-in-log"))
        self.line("cmd/server/main.go", (self.SERVER % "fmt.Println(password)").replace("package web", "package main"), CRED)

    def test_look_alikes_stay_quiet(self):
        for code in ("fmt.Fprintln(w, password)", 'fmt.Fprintf(w, "%v", r.Header)', 'x := fmt.Sprintf("%s", password)', 'fmt.Errorf("bad %s", password)', "log.Println(resp.Header)", "log.Println(len(r.Header))", 'log.Println(r.Header.Get("Accept"))',
                     'fmt.Println("password changed")', "fmt.Println(len(password))", "fmt.Println(user.Email)", "// fmt.Println(password)", "w.Header().Set(k, password)", "fmt.Println(r.URL.Path)", "log.Println(logging.HashPassword, err)", 'slog.Info("x", "code", wire.LoginErrInvalidUsernameOrPassword)'):
            self.line("web/login.go", self.SERVER % code)


class Whole(Base):
    def test_never_prints_the_line(self):
        output = self.check({"a.py": "logger.info('mail someone@corp.test pw=%s', password)  # hunter2\n"})[1]
        self.assertIn("`password`", output)
        self.assertNotIn("someone@", output)
        self.assertNotIn("hunter2", output)

    def test_trackers_and_tests(self):
        code, output = self.check({"index.html": '<script src="https://www.googletagmanager.com/gtag/js"></script>\n<a href="https://github.com/a">x</a>\n', "package.json": '{"dependencies": {"posthog-js": "1", "left-pad": "1"}}',
                                   "tests/a.py": "logger.info(password)\n", "README.md": "https://hotjar.com\n", "app.py": "x = 1\n"})
        self.assertEqual(self.rules(output), [("LOW", "tracker"), ("LOW", "tracker-sdk")], output)
        self.assertEqual(code, 0)

    def test_input(self):
        self.assertEqual(self.check({"readme.txt": "x"})[0], 2)
        self.assertEqual(self.check({"my söurce/a b.py": "def broken(:\n"})[0], 2)
        code, output = self.check({"my söurce/a b.py": "logger.info(password)\n"})
        self.assertEqual(code, 1)
        self.assertIn("my söurce/a b.py:1", output)
        self.assertEqual(self.check({}, "missing.py")[0], 2)

    def test_allow_marker(self):
        self.assertEqual(self.rules(self.check({"a.py": "# apei-allow: audit log, access is restricted\nlogger.info(user.email)\n"})[1]), [])


class Change(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        write(self.root, {"app.py": "logger.info(password)\nURL = 'https://api.known.dev/x'\n", "models.py": "id = Column(Integer)\n", "package.json": '{\n  "dependencies": {\n    "a": "1"\n  }\n}\n'})
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")

    def test_only_what_the_branch_added(self):
        code, output = self.check({"other.py": "x = 1\n"}, "--base", "main")
        self.assertEqual((code, self.rules(output)), (0, []), output)
        code, output = self.check({"other.py": "logger.info(\n    user.email,\n)\nA = 'https://eu.known.dev/y'\nB = 'https://collect.new-place.io/v1'\nC = 'https://cdn.segment.com/a'\nD = 'https://example.com'\n"}, "--base", "main")
        self.assertEqual(self.rules(output), [("LOW", "new-outbound-host"), PERSON, ("MEDIUM", "tracker")], output)
        self.assertIn("collect.new-place.io is new", output)

    def test_new_sdk(self):
        output = self.check({"package.json": '{\n  "dependencies": {\n    "a": "1",\n    "@sentry/node": "9"\n  }\n}\n'}, "--base", "main")[1]
        self.assertEqual(self.rules(output), [("MEDIUM", "tracker-sdk")], output)

    def test_personal_column(self):
        column = {"migrations/2.sql": "ALTER TABLE users\n  ADD COLUMN date_of_birth date,\n  ADD COLUMN email_verified boolean;\n"}
        output = self.check(column, "--base", "main")[1]
        self.assertEqual(self.rules(output), [("LOW", "personal-column")], output)
        self.assertIn("date_of_birth", output)
        self.assertNotIn("email_verified", output)
        self.assertEqual(self.rules(self.check({"docs.md": "We erase it: see account deletion and retention.\n"}, "--base", "main")[1]), [])

    def test_unknown_base(self):
        self.assertEqual(self.check({}, "--base", "nope")[0], 2)


if __name__ == "__main__":
    unittest.main()
