"""The credential rules in secrets.awk, and the hooks that use them: writes, shell writes, reads.

    python -m unittest discover -s tests

Every credential here is made up at run time, so that this file holds none.
"""

import base64
import json
import random
import string
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_hooks import BASH, SCRIPTS, decision, run_hook  # noqa: E402

LIB = (SCRIPTS / "lib").as_posix()
RANDOM = random.Random(20261223)
ALNUM = string.ascii_letters + string.digits
HEX = "0123456789abcdef"


def rnd(length, chars=ALNUM):
    """Random text with at least one digit, and one of each letter case where they are allowed."""
    while True:
        text = "".join(RANDOM.choice(chars) for _ in range(length))
        if any(c.isdigit() for c in text) and (chars != ALNUM or any(c.islower() for c in text) and any(c.isupper() for c in text)):
            return text


def jwt(payload):
    part = lambda value: base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")
    return ".".join((part({"alg": "HS256", "typ": "JWT"}), part(payload), rnd(43)))


def labels(texts):
    """find_secret() on many texts with one awk process."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        main = Path(tmp) / "main.awk"
        main.write_text('BEGIN { RS = "\\036" }\n{ label = find_secret($0); print (label == "" ? "-" : label) }\n', encoding="utf-8", newline="\n")
        result = subprocess.run([BASH, "-c", 'LC_ALL=C awk -f "$0/secrets.awk" -f "$1"', LIB, main.as_posix()],
                                input="\036".join(texts).encode(), capture_output=True, timeout=120, check=True)
    return result.stdout.decode().splitlines()


FOUND = {
    "AWS secret access key": "aws_secret_access_key = " + rnd(38) + "/x",
    "Azure storage": "DefaultEndpointsProtocol=https;AccountName=shop;Account" + "Key=" + rnd(86) + "==;EndpointSuffix=core.windows.net",
    "Azure client secret": "value: " + rnd(3) + "8Q" + "~" + rnd(34),
    "Google OAuth client secret": '"client_secret": "GOC' + "SPX-" + rnd(28) + '"',
    "Cloudflare user token": "cf" + "ut_" + rnd(48),
    "Cloudflare account token": "cf" + "at_" + rnd(48),
    "Vercel": "vc" + "p_" + rnd(48),
    "DigitalOcean": "do" + "p_v1_" + rnd(64, HEX),
    "Pulumi": "pu" + "l-" + rnd(40, HEX),
    "Tailscale": "tsk" + "ey-auth-" + rnd(11) + "-" + rnd(32),
    "Replicate": "r" + "8_" + rnd(37),
    "Perplexity": "pp" + "lx-" + rnd(48),
    "LangSmith": "ls" + "v2_pt_" + rnd(32, HEX) + "_" + rnd(10, HEX),
    "Pinecone": "pc" + "sk_" + rnd(6) + "_" + rnd(60),
    "GitLab deploy": "gl" + "dt-" + rnd(20),
    "GitLab runner": "gl" + "rt-" + rnd(20),
    "RubyGems": "ruby" + "gems_" + rnd(48, HEX),
    "Docker": "dckr" + "_pat_" + rnd(27),
    "Supabase access token": "sb" + "p_" + rnd(40, HEX),
    "Neon": "na" + "pi_" + rnd(64, string.ascii_lowercase + string.digits),
    "PlanetScale": "psc" + "ale_pw_" + rnd(43),
    "Databricks": "da" + "pi" + rnd(32, HEX),
    "Vault": "hv" + "s." + rnd(90),
    "Doppler personal": "dp." + "pt." + rnd(43),
    "Doppler service": "dp." + "st.prd_api." + rnd(43),
    "age": "AGE-SECRET-" + "KEY-1" + rnd(58, "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L"),
    "Sentry organization": "sntr" + "ys_" + rnd(150) + "_" + rnd(43),
    "Sentry personal": "sntr" + "yu_" + rnd(64, HEX),
    "Grafana": "gl" + "sa_" + rnd(32) + "_" + rnd(8, HEX),
    "Linear": "lin" + "_api_" + rnd(40),
    "Notion": "nt" + "n_" + rnd(11, string.digits) + rnd(35),
    "Atlassian": "ATA" + "TT3" + rnd(180) + "=" + rnd(8, HEX.upper()),
    "Mapbox": "sk" + ".eyJ" + rnd(80) + "." + rnd(22),
    "Discord webhook": "https://discord.com/api/web" + "hooks/" + rnd(19, string.digits) + "/" + rnd(68),
    "Telegram": "TELEGRAM=" + "7" + rnd(9, string.digits) + ":A" + "A" + rnd(33),
    "Postgres URL": "postgres" + "://app:" + rnd(16) + "@db.shop-prod.net:5432/app",
    "SQLAlchemy psycopg": 'DATABASE_URL="postgresql' + '+psycopg://svc:NqVwYS81' + 'VP7Hb1D@db.prod.acme.com/app"',
    "SQLAlchemy psycopg2": "url = 'postgresql" + "+psycopg2://svc:" + rnd(15) + "@db.prod.acme.com/app'",
    "SQLAlchemy asyncpg": "postgresql" + "+asyncpg://svc:" + rnd(15) + "@db.prod.acme.com/app",
    "SQLAlchemy psycopg_async": "postgresql" + "+psycopg_async://svc:" + rnd(15) + "@db.prod.acme.com/app",
    "SQL Server ODBC": "mssql" + "+pyodbc://svc:" + rnd(15) + "@sql.prod.acme.com/app",
    "JDBC": "jdbc:postgresql" + "://svc:" + rnd(15) + "@db.prod.acme.com/app",
    "internal host": "postgresql" + "://svc:NqVwYS81" + "VP7Hb1D@prod-db.acme.internal/app",
    "private address": "mysql" + "://svc:" + rnd(20) + "@10.2.0.4:3306/app",
    "service name": "postgres" + "://svc:" + rnd(24) + "@db:5432/app",
    "Mongo URL": 'mongodb+srv' + '://admin:' + rnd(14) + '@cluster0.ab1cd.mongodb.net/app',
    "Redis URL": "REDIS_URL=rediss" + "://default:" + rnd(24) + "@eu1-shop.upstash.io:6379",
    "Git URL": "git clone https" + "://bot:" + rnd(20) + "@git.shop-prod.net/a/b.git",
    "service_role 0": jwt({"iss": "supabase", "ref": "abcdefghijklmnopqrst", "role": "service_" + "role", "iat": 1}),
    "service_role 1": jwt({"iss": "supabase", "ref": "abcdefghijklmnopqrstu", "role": "service_" + "role", "iat": 1}),
    "service_role 2": jwt({"iss": "supabase", "ref": "abcdefghijklmnopqrstuv", "role": "service_" + "role", "iat": 1}),
    "JWT secret": "JWT_SECRET=" + rnd(48),
    "hex key": "export ENCRYPTION_KEY='" + rnd(64, HEX) + "'",
    "Twilio": "TWILIO_AUTH_TOKEN=" + rnd(32, HEX),
    "JSON": '{"sessionSecret": "' + rnd(40) + '"}',
    "YAML": "  api_key: " + rnd(40),
    "Python": 'STRIPE_WEBHOOK_SECRET = "' + rnd(32) + '"',
    "TypeScript": "const apiKey: string = 1; const clientSecret = `" + rnd(36) + "`;",
    "wallet key": "PRIVATE_KEY=0x" + rnd(64, HEX),
    "wallet phrase": 'MNEMONIC="' + "ladder ocean violin crystal garden marble anchor pepper sunset bridge copper planet" + '"',
}

QUIET = {
    "environment lookups": "const apiKey = process.env.API_KEY; token = os.environ['TOKEN_FOR_CI_BUILD_1234']; key: ${{ secrets.DEPLOY_KEY_PROD_2024 }}",
    "a call": "const token = generateTokenForUser1234567890(user)",
    "a member": "client_secret = settings.oauth2.clientSecretFromVault99",
    "placeholders": "API_KEY=your-api-key-goes-here-123456\nSECRET_KEY=change-me-please-0123456789ab\nTOKEN=<token-from-dashboard-12345>",
    "word-like values": 'secret_key = "my-super-secret-development-key-2024"\napi_token = "test-token-for-integration-suite-1"',
    "camel case words": 'const tokenKey = "currentUserAccessTokenStorageKeyV2"',
    "a file name": "private_key = config/keys/production/service-account-2024.json",
    "public by design": "NEXT_PUBLIC_POSTHOG_KEY=ph" + "c_" + rnd(43) + "\nVITE_PUBLIC_API_KEY=" + rnd(32) + "\npublishableKey: 'pk" + "_live_" + rnd(40) + "'",
    "Firebase for Android": '{"mobilesdk_app_id": "1:2:android:3", "current_key": "AI' + 'za' + rnd(35) + '"}',
    "identifiers": '"alert_key": "' + rnd(32, HEX) + '"\npush_key: "' + rnd(43) + '"',
    "UUID": "PROJECT_TOKEN=3f2504e0-4f89-41d3-9a0c-0305e82c3301",
    "lock file": '"integrity": "sha512-' + rnd(86) + '=="',
    "commit": "commit: " + rnd(40, HEX) + "\nsha256 = '" + rnd(64, HEX) + "'",
    "contract address": 'TOKEN=0x' + rnd(40, HEX) + '\ntx_key: "0x' + rnd(64, HEX) + '"',
    "cache and page keys": 'cacheKey = "' + rnd(40) + '"\nnext_page_token: "' + rnd(40) + '"\nidempotency_key: "' + rnd(32) + '"',
    "local databases": "postgres" + "://postgres:postgres@localhost:5432/app\nredis://:pass1234word@redis:6379\nmysql" + "://root:Xk29dkeL2@127.0.0.1/app",
    "defaults on an internal host": "postgres" + "://app:app12345@db:5432/app\nmysql" + "://root:Rootpass123@mysql.svc/app\npostgresql" + "+psycopg://shop:ShopDatabase2024@postgres:5432/shop\namqp" + "://guest:Guest1234@10.0.0.5",
    "random on this machine": "postgres" + "://svc:" + rnd(20) + "@localhost:5432/app\npostgresql" + "+asyncpg://svc:" + rnd(20) + "@127.0.0.1/app\nredis" + "://:" + rnd(20) + "@host.docker.internal",
    "driver without a password": "postgresql" + "+psycopg://svc@db.prod.acme.com/app and postgresql" + "+psycopg://db.prod.acme.com/app",
    "documentation URLs": "postgres" + "://user:p4ssw0rd@db.shop.io/app postgres" + "://user:Sup3rS3cret!@host.shop.io/x https" + "://user:pass1234@example.com",
    "templated URLs": "postgres" + "://${USER}:${PASS1234}@db.shop.io/app and postgres" + "://u:{password1}@db.shop.io https" + "://u:<token12345>@git.shop.io",
    "an at sign in a path": "https://medium.com/@someone/article-1234567890 and https://cdn.shop.io/npm/@scope/pkg@1.2.3/a.js:12:34@x.y",
    "anon JWT": "SUPABASE_ANON_KEY=" + jwt({"iss": "supabase", "ref": "abcdefghijklmnopqrst", "role": "anon", "iat": 1}),
    "local Supabase key": "SERVICE_KEY=" + jwt({"iss": "supabase-" + "demo", "role": "service_" + "role", "exp": 1983812996}),
    "test phrase": 'MNEMONIC="' + "test " * 11 + 'junk"',
    "Anvil account 0": "PRIVATE_KEY=0xac0974be" + rnd(56, HEX),
    "Telegram docs": "110201543" + ":AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw",
    "similar prefixes": "napi_create_reference_with_some_long_name_1 vcp_something_else2 r8_uint_format_unorm hvs.example.com/path/to/some/thing",
    "documentation tokens": "gh" + "p_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx and lin" + "_api_your-key-here and dop" + "_v1_" + "0" * 64,
    "a sentence": "The API key: rotate it every 90 days, the token = short-lived and the secret: never logged in 2024.",
    "a schema": '{"name": "api_key", "type": "string", "description": "secret: 32 characters"}',
    "a regular expression": "SECRET = re.compile(r'(gh" + "p_|sk-)[A-Za-z0-9]{36,}')",
}


@unittest.skipUnless(BASH, "bash is required")
class Rules(unittest.TestCase):
    def test_formats_that_must_be_found(self):
        for (name, text), label in zip(FOUND.items(), labels(list(FOUND.values()))):
            with self.subTest(name=name):
                self.assertNotEqual(label, "-")

    def test_ordinary_text_stays_quiet(self):
        lines = [(name, line) for name, text in QUIET.items() for line in text.split("\n")]
        for (name, line), label in zip(lines, labels([line for _, line in lines])):
            with self.subTest(name=name, line=line):
                self.assertEqual(label, "-")

    def test_random_values_are_found_and_words_are_not(self):
        """The entropy test has to hold for any random value, not for the few above."""
        values = [f"API_SECRET={rnd(length, chars)}" for length, chars in ((24, ALNUM), (32, ALNUM), (43, ALNUM + "-_"), (32, HEX), (64, HEX)) for _ in range(100)]
        found = labels(values)
        self.assertGreaterEqual(sum(label != "-" for label in found), 480, "more than 4% of random secrets are missed")
        words = "alpha bravo user account token primary storage default service build cache index report handler value client server module".split()
        names = ["".join(RANDOM.choice(words).capitalize() for _ in range(5)) + str(RANDOM.randrange(9)) for _ in range(150)]
        names += ["-".join(RANDOM.choice(words) for _ in range(5)) + f"-{RANDOM.randrange(99)}" for _ in range(150)]
        quiet = labels([f'token = "{name}"' for name in names])
        self.assertEqual([name for name, label in zip(names, quiet) if label != "-"], [])

    def test_generated_passwords_on_internal_hosts(self):
        found = labels([f"postgresql+psycopg://svc:{rnd(length)}@db/app" for length in (16, 20, 32) for _ in range(100)])
        self.assertGreaterEqual(sum(label != "-" for label in found), 270)
        words = "Alpha Bravo User Shop Data Primary Storage Local Service Build Cache Report Root Value".split()
        typed = ["".join(RANDOM.choice(words) for _ in range(2)) + str(RANDOM.randrange(1, 9999)) for _ in range(300)]
        self.assertEqual([v for v, label in zip(typed, labels([f"postgres://svc:{v}@db/app" for v in typed])) if label != "-"], [])

    def test_position_in_a_large_file(self):
        key = "gh" + "p_" + rnd(36)
        filler = "const total = items.map((item) => item.price * item.count);\n" * 2000
        one_line = "a.b(c);" * 20000
        self.assertEqual(labels([filler + key, one_line + f'x.apiKey="{rnd(40)}"' + one_line, filler + one_line]), ["GitHub token", "random value in apikey", "-"])

    def test_time_is_linear(self):
        """A large write used to run into the hook's time limit of 30 seconds, which blocks the write."""
        for text in ('const a = "x";\n' * 130_000, 'a("sk-", "token:", "eyJ", ":AA", "://", "hf_");' * 20_000):      # 2 MB and 1 MB
            payload = {"tool_name": "Write", "tool_input": {"file_path": "a.ts", "content": text}}
            started = time.monotonic()
            self.assertEqual(decision("block-secret-writes.sh", payload), "allow")
            self.assertLess(time.monotonic() - started, 25)


@unittest.skipUnless(BASH, "bash is required")
class Writes(unittest.TestCase):
    KEY = "gh" + "p_" + rnd(36)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "a project"
        self.root.mkdir()

    def ask(self, tool, **tool_input):
        payload = {"tool_name": tool, "cwd": self.root.as_posix(), "tool_input": tool_input}
        out = run_hook("block-secret-writes.sh", payload)
        if out is None:
            return "allow"
        self.assertNotIn(self.KEY, json.dumps(out), "the credential itself must never be printed")
        return out["hookSpecificOutput"]["permissionDecision"]

    def test_env_file(self):
        env = (self.root / "app" / ".env.local").as_posix()
        self.assertEqual(self.ask("Write", file_path=env, content=f"TOKEN={self.KEY}\n"), "ask", "outside a repository nobody can tell who gets it")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.assertEqual(self.ask("Write", file_path=env, content=f"TOKEN={self.KEY}\n"), "deny", "git would take this file")
        (self.root / ".gitignore").write_text(".env*\n!.env.example\nconfig.json\n", encoding="utf-8")
        self.assertEqual(self.ask("Write", file_path=env, content=f"TOKEN={self.KEY}\n"), "allow")
        self.assertEqual(self.ask("Write", file_path=".env", content=f"TOKEN={self.KEY}\n"), "allow")
        self.assertEqual(self.ask("Bash", command=f"echo TOKEN={self.KEY} >> .env"), "allow")
        self.assertEqual(self.ask("Write", file_path=".env.example", content=f"TOKEN={self.KEY}\n"), "deny")
        self.assertEqual(self.ask("Write", file_path="config.json", content=f"TOKEN={self.KEY}\n"), "deny", "ignored, but not a file for secrets")

    def test_shell_writes(self):
        key = self.KEY
        cases = [
            (f"echo 'TOKEN={key}' > config.py", "deny"),
            (f"printf 'TOKEN=%s\\n' {key} >> src/settings.ts", "deny"),
            (f"cat > config.ts <<'EOF'\nexport const token = '{key}'\nEOF", "deny"),
            (f"cat <<EOF > config.ts\nexport const token = '{key}'\nEOF", "deny"),
            (f"tee config.ts <<EOF\n{key}\nEOF", "deny"),
            (f"echo {key} | tee -a notes.txt", "deny"),
            (f"sed -i 's/TOKEN/{key}/' config.ts", "deny"),
            (f"mkdir -p src && echo \"export TOKEN={key}\" > src/run.sh && chmod +x src/run.sh", "deny"),
            # The key is used, not written.
            (f"curl -H 'Authorization: Bearer {key}' https://api.example.com > out.json", "allow"),
            (f"GH_TOKEN={key} gh pr list > prs.txt 2>/dev/null", "allow"),
            (f"echo {key} | gh auth login --with-token", "allow"),
            (f"echo {key} > /dev/null", "allow"),
            (f"echo {key}", "allow"),
            (f"grep -rn {key} . > found.txt", "allow"),
            ("cat > config.ts <<'EOF'\nexport const token = process.env.TOKEN\nEOF", "allow"),
            ("echo 'API_KEY=your-api-key-goes-here-123456' > config.sample", "allow"),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(self.ask("Bash", command=command), expected)
        self.assertEqual(self.ask("PowerShell", command=f"Set-Content -Path config.ts -Value '{key}'"), "deny")
        self.assertEqual(self.ask("PowerShell", command=f"'{key}' | Out-File config.ts"), "deny")


@unittest.skipUnless(BASH, "bash is required")
class Reads(unittest.TestCase):
    ON = {"CLAUDE_PLUGIN_OPTION_GUARD_SECRET_READS": "true"}
    FILES = {
        "deny": [".env", "/w/app/.env.local", "C:\\w\\app\\.env.production", ".envrc", ".dev.vars", "~/.ssh/id_rsa", "/home/me/.ssh/id_ed25519",
                 "certs/server.key", "certs/private-key.pem", "privkey.pem", "~/.aws/credentials", "/home/me/.kube/config",
                 "/root/.config/gcloud/application_default_credentials.json", "~/.docker/config.json", "/Users/me/.npmrc", "~/.netrc",
                 "service-account.json", "~/.config/gh/hosts.yml", "~/.claude/.credentials.json"],
        "allow": [".env.example", ".env.sample", ".env.template", ".env.test", "src/env.ts", "environment.md", "~/.ssh/id_rsa.pub", "~/.ssh/config",
                  "certs/ca-bundle.pem", "public_key.pem", "i18n/en.key.json", "talk.key", ".npmrc", "~/.aws/config", "src/credentials.ts", "docs/kube/config.md",
                  ".docker/Dockerfile", "keyboard.ts", "service-account.md"],
    }
    COMMANDS = [
        ("cat .env", "deny"), ("cd app && cat .env.local | head", "deny"), ("grep API_KEY .env", "deny"), ("less ~/.aws/credentials", "deny"),
        ("sudo tail -n 5 /root/.netrc", "deny"), ("while read l; do echo $l; done; cat < .env", "deny"), ("base64 ~/.ssh/id_ed25519", "deny"),
        ("echo $(cat .env)", "deny"), ("awk -F= '{print $2}' .env", "deny"), ("jq . service-account.json", "deny"),
        ('cat .e""nv', "deny"), ("c\\at .en'v'", "deny"), ("cat .env*", "deny"), ("cat .env.{local,production}", "deny"), ("rg KEY -g '.env*'", "deny"),
        ("grep -rn KEY --include='.env*' .", "deny"), ("grep -rn KEY --include=.env .", "deny"), ("cat ~/.ssh/id_*", "deny"),
        ("cat *", "allow"), ("cat src/*.ts", "allow"), ("rg KEY -g '*.ts'", "allow"), ("rg KEY -g '!.env*'", "allow"), ("grep -rn --include='*.md' env .", "allow"),
        ("ls .env*", "allow"), ("cat package*.json", "allow"), ("awk '{print $1}' data/*.csv", "allow"),
        ("cut -d= -f1 .env", "allow"), ("cat .env.example", "allow"), ("source .env && npm test", "allow"), ("grep -q API_KEY .env", "allow"),
        ("ssh -i ~/.ssh/id_rsa host ls", "allow"), ("cp .env.example .env", "allow"), ("ls -la .env", "allow"), ("test -f .env || echo missing", "allow"),
        ("grep -rn '\\.env' src", "allow"), ("cat README.md | grep .env", "allow"), ("git commit -m 'cat .env is blocked now'", "allow"),
        ("docker run --env-file .env app", "allow"), ("cat <<'EOF' > notes.md\ncat .env\nEOF", "allow"),
    ]

    def ask(self, payload, env=None):
        out = run_hook("block-secret-reads.sh", payload, self.ON if env is None else env)
        return out["hookSpecificOutput"]["permissionDecision"] if out else "allow"

    def test_read_tool(self):
        for expected, paths in self.FILES.items():
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(self.ask({"tool_name": "Read", "tool_input": {"file_path": path}}), expected)

    def test_shell(self):
        for command, expected in self.COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(self.ask({"tool_name": "Bash", "tool_input": {"command": command}}), expected)
        self.assertEqual(self.ask({"tool_name": "PowerShell", "tool_input": {"command": "Get-Content .env"}}), "deny")

    def test_grep_tool(self):
        for mode, expected in (("content", "deny"), ("files_with_matches", "allow")):
            self.assertEqual(self.ask({"tool_name": "Grep", "tool_input": {"pattern": "KEY", "path": ".env", "output_mode": mode}}), expected)
            self.assertEqual(self.ask({"tool_name": "Grep", "tool_input": {"pattern": "KEY", "glob": ".env*", "output_mode": mode}}), expected)
        for glob, expected in ((".env", "deny"), ("**/.env", "deny"), (".env.*", "deny"), ("*.env", "deny"), ("{.env,.env.local}", "deny"), ("**/.env{,.production}", "deny"),
                               ("src/**,.env*", "deny"), ("*.key", "deny"), ("id_*", "deny"), ("*.ts", "allow"), ("*", "allow"), ("**/*", "allow"), ("*.{ts,tsx}", "allow"),
                               (".env.example", "allow"), ("!.env*", "allow"), ("*.md", "allow"), (".git*", "allow"), ("env*.ts", "allow"), ("**/environment/*", "allow"), ("config.*", "allow")):
            with self.subTest(glob=glob):
                self.assertEqual(self.ask({"tool_name": "Grep", "tool_input": {"pattern": "KEY", "path": "/w/app", "glob": glob, "output_mode": "content"}}), expected)

    def test_off_by_default(self):
        self.assertEqual(self.ask({"tool_name": "Read", "tool_input": {"file_path": ".env"}}, {"CLAUDE_PLUGIN_OPTION_GUARD_SECRET_READS": ""}), "allow")


if __name__ == "__main__":
    unittest.main()
