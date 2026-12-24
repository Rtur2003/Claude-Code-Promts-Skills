"""Tests for plugins/apei-infra/skills/slo-check. The numbers in Workbook come from the public SRE workbook,
chapter "Alerting on SLOs": https://sre.google/workbook/alerting-on-slos/ (opened 2026-12-23)."""

import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plan_risk import load
from test_scripts import TempCase, call_main, write

tool = load("slo-check", "check_slo.py")
DAY, HOUR, MONTH = 86400, 3600, 30 * 86400


def out(*args):
    return call_main(tool, *args)


class Workbook(unittest.TestCase):
    """Worked examples from the SRE workbook."""

    def test_table_5_4_time_to_exhaustion(self):
        slo = tool.objective("99.9")
        for rate, error, days in ((1, "0.1%", 30), (2, "0.2%", 15), (10, "1%", 3)):
            self.assertEqual(tool.percent(rate * (1 - slo)), error)
            self.assertEqual(Fraction(MONTH) / rate, days * DAY)
        self.assertEqual(tool.span(Fraction(MONTH) / 1000), "43m 12s")  # the book rounds to 43 minutes

    def test_burn_rate_for_a_share_of_the_budget(self):
        self.assertEqual(tool.needed_burn(Fraction(5, 100), HOUR, MONTH), 36)  # "five percent ... over one hour requires a burn rate of 36"
        for severity, long, short, share in tool.WORKBOOK:  # table 5-8
            expected = {"1h": Fraction("14.4"), "6h": 6, "3d": 1}[long]
            self.assertEqual(tool.needed_burn(share, tool.seconds(long), MONTH), expected)
            self.assertEqual(tool.seconds(long) / tool.seconds(short), 12)

    def test_ten_minutes_of_small_errors(self):
        rate = tool.burn_rate(tool.objective("99.9"), 1, 1000)
        self.assertEqual(tool.percent(round(rate * 600 / MONTH, 4)), "0.02%")

    def test_low_traffic(self):
        """10 requests per hour: one failure is 10% errors and 13.9% of the 30-day budget."""
        code, output = out("burn", "--slo", "99.9", "--at", "1h=1/10", "--at", "5m=1/1", "--rule", "1h,5m,14.4")
        self.assertEqual(code, 1)
        self.assertIn("(10%), burn rate 100, 13.89% of the 30d budget", output)
        self.assertIn("a single failure fires this alert", output)


class Calculators(unittest.TestCase):
    def test_budget(self):
        code, output = out("budget", "--slo", "99.9", "--bad", "4200", "--total", "10000000", "--elapsed", "12d")
        self.assertEqual(code, 0)
        for text in ("43m 12s", "25,000 bad events", "16.8% of the budget", "Burn rate: 0.42"):
            self.assertIn(text, output)
        self.assertEqual(out("budget", "--slo", "99.9", "--bad", "50m")[0], 1)
        self.assertIn("gone in 12d", out("budget", "--slo", "99", "--bad", "200", "--total", "10000", "--elapsed", "3d")[1])

    def test_windows_other_than_thirty_days(self):
        code, output = out("burn", "--slo", "99.9", "--window", "28d", "--at", "1h=341/24000", "--at", "5m=40/2000")
        self.assertEqual(code, 1)  # 1.42% is over 13.44 x 0.1%, but under the 14.4 of a 30-day window
        self.assertIn("burn rate 13.44", output)
        self.assertEqual(out("burn", "--slo", "99.9", "--at", "1h=341/24000", "--at", "5m=40/2000", "--rule", "1h,5m,14.4")[0], 0)

    def test_short_window_has_recovered(self):
        code, output = out("burn", "--slo", "99.9", "--at", "1h=500/24000", "--at", "5m=0/2000", "--rule", "1h,5m,14.4")
        self.assertEqual(code, 0)
        self.assertIn("5m has recovered", output)

    def test_impossible_and_missing(self):
        self.assertIn("can never fire", out("burn", "--slo", "90", "--at", "1h=1/2", "--at", "5m=1/2", "--rule", "1h,5m,14.4")[1])
        self.assertEqual(out("burn", "--slo", "99.9", "--at", "1h=1/24000")[0], 2)
        self.assertEqual(out("burn", "--slo", "99.9", "--at", "1h=5/2")[0], 2)
        self.assertEqual(out("budget", "--slo", "100")[0], 2)
        self.assertEqual(tool.objective("0.995"), Fraction(995, 1000))
        self.assertEqual(tool.seconds("1h30m"), 5400)


class Parser(unittest.TestCase):
    def test_real_shapes(self):
        for text in ('sum by (job) (rate(a_total{code=~"5.."}[5m])) / ignoring(code) group_left sum(rate(a_total[5m])) > (14.4 * 0.001)', "max_over_time(a[1h:5m] offset 1d) >= bool 2", 'absent(up{job="x"}) == 1 or vector(0)',
                     "sum(x) BY (a, b) > 1 # comment", "a[6h:]", '{"http.requests", a="b"}', "-a ^ 2 ^ -1", "topk(3, sum without(i) (a:b:c)) unless on(x) y", "rate(a[5m] @ end())", "1e3 * 0x1F > inf"):
            tool.PromQL(text).parse()
        for text in ('{app="x"} |= "error"', "sum(", "a[5]b", "rate({{ .Values.x }}[5m])", ""):
            with self.assertRaises(ValueError):
                tool.PromQL(text).parse()


RULE = """groups:
  - name: a
    rules:
      - %s: X
        expr: %s
        for: 5m
        annotations: {runbook_url: 'https://wiki.example.com/x'}
"""


class RuleCase(TempCase):
    def check(self, files, *args):
        write(self.root, files)
        code, output = out(self.root, "--format", "json", *args)
        self.data = json.loads(output)
        return {(f["severity"], f["rule"]) for f in self.data["findings"]}, code

    def one(self, expr, kind="alert", files=()):
        write(self.root, dict(files))
        return self.check({"rules/ä.yml": RULE % (kind, json.dumps(expr))})[0]


class Expressions(RuleCase):
    def test_rate_and_sum(self):
        self.assertEqual(self.one("rate(sum(http_requests_total)[5m:]) > 1"), {("HIGH", "sum-before-rate")})
        self.assertEqual(self.one("sum(rate(http_requests_total[5m])) > 1"), set())
        self.assertEqual(self.one("max_over_time(sum(rate(http_requests_total[5m]))[1h:]) > 1"), set())

    def test_rate_over_a_recorded_sum(self):
        text = "groups: [{name: a, rules: [{record: 'job:hits:sum', expr: 'sum(hits_total)'}, {record: 'job:hits:rate5m', expr: 'rate(job:hits:sum[5m])'}]}]\n"
        self.assertEqual(self.check({"r.yml": text}), ({("HIGH", "sum-before-rate")}, 1))

    def test_rate_of_a_gauge(self):
        self.assertEqual(self.one("rate(worker_queue_length[5m]) > 1"), {("MEDIUM", "rate-of-gauge")})
        for name in ("rate(mysql_global_status_questions[5m]) > 1", "rate(node_network_receive_bytes_total[5m]) > 1", "rate(node_vmstat_pgmajfault[5m]) > 1", "rate(app_open_connections_total[5m]) > 1",
                     "rate(go_memstats_alloc_bytes_total[5m]) > 1", "rate(container_memory_failcnt[5m]) > 1", "rate(kube_pod_container_status_restarts_total[5m]) > 1", "rate(app_used_bytes_total[5m]) > 1"):
            self.assertEqual(self.one(name), set(), name)
        for name in ("queue_depth", "queue_size", "active_connections", "db_open_connections", "jobs_in_progress", "node_memory_MemAvailable_bytes", "node_filesystem_avail_bytes", "container_memory_rss", "kube_deployment_status_replicas_unavailable"):
            self.assertEqual(self.one(f"rate({name}[5m]) > 1"), {("MEDIUM", "rate-of-gauge")}, name)
        code = {"app/m.py": "from prometheus_client import Gauge\nG = Gauge('jobs_waiting', 'x')\n"}
        self.assertEqual(self.one("rate(jobs_waiting[5m]) > 1", files=code), {("HIGH", "rate-of-gauge")})

    def test_counters_without_rate(self):
        self.assertEqual(self.one("http_errors_total > 5"), {("MEDIUM", "raw-counter")})
        self.assertEqual(self.one("delta(http_errors_total[1h]) > 5"), {("MEDIUM", "gauge-function-on-counter")})
        for expr in ("http_errors_total - http_errors_total offset 1h > 5", "ceph_pg_total > 5", "changes(app_restarts_total[1h]) > 1", "count(http_errors_total) > 3", "increase(http_errors_total[1h]) > 5"):
            self.assertEqual(self.one(expr), set(), expr)

    def test_quantile(self):
        self.assertEqual(self.one("histogram_quantile(0.9, sum by (job) (rate(h_seconds_bucket[5m]))) > 1"), {("HIGH", "quantile-without-le")})
        self.assertEqual(self.one("histogram_quantile(0.9, sum by (job, le) (rate(h_seconds_bucket[5m]))) > 1"), set())
        self.assertEqual(self.one("histogram_quantile(0.9, sum by (job) (rate(h_seconds[5m]))) > 1"), set())  # native histogram

    def test_unknown_recording_rule(self):
        text = "groups: [{name: a, rules: [{record: 'job:errors:ratio_rate5m', expr: 'sum(rate(e_total[5m]))'}, {alert: A, expr: 'job:errors:ratio_rate_5m > 1', for: 1m, annotations: {runbook: x.md}}]}]\n"
        self.assertEqual(self.check({"r.yml": text, "x.md": "x"})[0], {("MEDIUM", "unknown-recording-rule")})

    def test_labels_in_recording_rules(self):
        self.assertEqual(self.one("sum by (user_id) (rate(a_total[5m]))", "record"), {("MEDIUM", "high-cardinality")})
        self.assertEqual(self.one("sum by (route, method) (rate(a_total[5m]))", "record"), set())

    def test_range_shorter_than_two_scrapes(self):
        config = {"prometheus.yml": "global:\n  scrape_interval: 1m\nscrape_configs: []\n"}
        self.assertEqual(self.one("rate(a_total[1m]) > 1", files=config), {("HIGH", "short-range")})
        self.assertEqual(self.one("rate(a_total[5m]) > 1", files=config), set())


class Alerts(RuleCase):
    def alert(self, expr, extra=""):
        return f"groups:\n  - name: a\n    rules:\n      - alert: A\n        expr: {expr}\n{extra}"

    def test_for_and_runbook(self):
        page = "        labels: {severity: critical}\n"
        self.assertEqual(self.check({"r.yml": self.alert("up == 0", page)})[0], {("MEDIUM", "no-for"), ("MEDIUM", "no-runbook")})
        self.assertEqual(self.check({"r.yml": self.alert("up == 0", page + "        for: 0m\n        annotations: {runbook_url: 'https://a.example'}\n")})[0], {("LOW", "no-for")})
        burning = "job:errors:ratio_rate1h > (14.4 * 0.001) and job:errors:ratio_rate5m > (14.4 * 0.001)"
        self.assertEqual(self.check({"r.yml": self.alert(burning)})[0], {("LOW", "no-runbook")})

    def test_runbook_files(self):
        notes = "        for: 5m\n        annotations: {runbook_url: '%s'}\n"
        page = {"docs/runbooks/a.md": "# A\n\n## First, look here!\n"}
        for link, expected in (("docs/runbooks/a.md", set()), ("../docs/runbooks/a.md#first-look-here", set()), ("docs/runbooks/b.md", {("HIGH", "dead-runbook")}), ("docs/runbooks/a.md#gone", {("MEDIUM", "dead-runbook")}),
                               ("https://wiki.example.com/b.md", set()), ("docs/{{ $labels.alertname }}.md", set())):
            self.assertEqual(self.check({**page, "alerts/r.yml": self.alert("up == 0", notes % link)})[0], expected, link)

    def test_repository_links_are_checked_on_disk(self):
        self.git("init", "-q")
        self.git("remote", "add", "origin", "git@github.com:acme/shop.git")
        notes = "        for: 5m\n        annotations: {runbook_url: 'https://github.com/acme/%s/blob/main/runbooks/x.md'}\n"
        self.assertEqual(self.check({"r.yml": self.alert("up == 0", notes % "shop")})[0], {("HIGH", "dead-runbook")})
        self.assertEqual(self.check({"r.yml": self.alert("up == 0", notes % "other")})[0], set())

    def test_would_it_fire(self):
        burning = "(max(slo:e:ratio_rate5m > (14.4 * 0.001)) without (w) and max(slo:e:ratio_rate1h > (14.4 * 0.001)) without (w))"
        write(self.root, {"r.yml": self.alert(burning)})
        code, output = out(self.root, "--slo", "99.9", "--at", "5m=30/2000", "--at", "1h=400/24000")
        self.assertIn("A: WOULD FIRE; 5m over 1.44% (burn rate 14.4, 0.1667% of the budget), 1h over 1.44% (burn rate 14.4, 2% of the budget)", output)
        self.assertEqual(code, 1)  # as `burn` does
        self.assertEqual(json.loads(out(self.root, "--slo", "99.9", "--at", "5m=30/2000", "--at", "1h=400/24000", "--format", "json")[1])["exit_code"], 1)
        self.assertIn("A: would not fire", out(self.root, "--slo", "99.9", "--at", "5m=1/2000", "--at", "1h=400/24000")[1])
        code, output = out(self.root, "--slo", "99.9", "--at", "5m=30/2000")
        self.assertEqual(code, 2)
        self.assertIn("a window has no counts", output)

    def test_threshold_that_comes_too_late(self):
        write(self.root, {"r.yml": self.alert("sum(rate(errors_total[3d])) / sum(rate(requests_total[3d])) > 0.05")})
        code, output = out(self.root, "--slo", "99.9")
        self.assertEqual(code, 1)
        self.assertIn("500% of the 30d budget is gone before the alert can fire", output)

    def test_prometheus_rule_object_and_unreadable_files(self):
        text = "apiVersion: monitoring.coreos.com/v1\nkind: PrometheusRule\nspec:\n  " + self.alert("http_errors_total > 1", "        for: 1m\n        annotations: {runbook_url: 'https://a.example'}\n").replace("\n", "\n  ")
        self.assertEqual(self.check({"r.yaml": text}), ({("MEDIUM", "raw-counter")}, 0))
        self.assertEqual(self.check({"r.yaml": self.alert('\'{app="x"} |= "e"\'', "        for: 1m\n")})[1], 2)
        self.assertEqual(self.check({"r.yaml": "groups:\n  - rules:\n      - alert: a\n        expr: {{ .Values.x }}\n     - b\n"})[1], 2)


class CodeAndRunbooks(RuleCase):
    def test_labels_in_code(self):
        wide = {
            "a.py": "from prometheus_client import Counter\nC = Counter('hits', 'x', ['route', 'user_id'])\n",
            "b.go": 'package b\nimport "github.com/prometheus/client_golang/prometheus"\nvar c = prometheus.NewCounterVec(prometheus.CounterOpts{Name: "hits_total"}, []string{"route", "email"})\n',
            "c.js": "const client = require('prom-client');\nnew client.Counter({ name: 'hits_total', help: 'x', labelNames: ['request_id'] });\n",
        }
        for name, text in wide.items():
            (self.root / name).unlink(missing_ok=True)
            self.assertEqual(self.check({name: text})[0], {("MEDIUM", "high-cardinality")}, name)
            for label in ("user_id", "email", "request_id"):
                text = text.replace(label, "method")
            self.assertEqual(self.check({name: text}), (set(), 0), name)

    def test_stale_commands(self):
        files = {"Makefile": "restart:\n\techo\n", "package.json": '{"scripts": {"seed": "x"}}', "scripts/fail.sh": "x", "docs/runbooks/db.md":
                 "Run `make failover`, then `npm run seed`.\n\n```bash\n$ ./scripts/failover.sh --now\nbash scripts/fail.sh\ncurl https://example.com/scripts/x.sh\n```\n\nSee `scripts/old.sql` and make sure it works.\n"}
        found, code = self.check(files)
        self.assertEqual(code, 1)
        self.assertEqual([(f["line"], f["severity"]) for f in self.data["findings"]], [(1, "HIGH"), (4, "HIGH"), (9, "MEDIUM")])
        self.assertEqual(self.check({"docs/runbooks/db.md": "", "skills/x/runbook.md": "`make prepush`", "skills/x/SKILL.md": "x"}), (set(), 0))  # speaks about another repository
        self.assertEqual(self.check({"docs/runbooks/db.md": "Run `make restart`.\n```yaml\nrun: ./scripts/none.sh\n```\n`other/place.sh`\n"}), (set(), 0))

    def test_commands_that_cannot_be_compared_are_named(self):
        """Without a Makefile, a package.json, or the folder, nobody knows whether the command still works."""
        page = {"docs/runbooks/db.md": "```bash\nmake failover\nnpm run seed\n./scripts/failover.sh --now\nnode app/dist/index.js migrate\n```\n", "app/x": ""}
        self.assertEqual(self.check(page), (set(), 0))
        skipped = self.data["not_checked"]
        self.assertEqual([s["path"] for s in skipped], ["docs/runbooks/db.md"])
        self.assertIn("4 command(s) not compared", skipped[0]["reason"])
        self.assertIn("no Makefile", skipped[0]["reason"])
        self.assertEqual(self.check({**page, "Makefile": "failover:\n\techo\n", "package.json": '{"scripts": {"seed": "x"}}', "scripts/failover.sh": "x", "app/dist/index.js": "x"}), (set(), 0))
        self.assertEqual(self.data["not_checked"], [])

    def test_base_and_nothing(self):
        self.assertEqual(self.check({"a.yml": "a: 1\n"})[1], 2)
        self.assertEqual(self.check({"a.yml": "groups:\n  - name: a\n    rules: 5\n"})[1], 2)
        self.assertEqual(out(self.root / "nope")[0], 2)
        self.git("init", "-q", "-b", "trunk")
        write(self.root, {"runbooks/a.md": "```sh\n./runbooks/gone.sh\n```\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        write(self.root, {"runbooks/b.md": "```sh\n./runbooks/also-gone.sh\n```\n"})
        self.check({}, "--base", "trunk")
        self.assertEqual([f["path"] for f in self.data["findings"]], ["runbooks/b.md"])
        self.assertEqual(self.check({}, "--base", "nope")[1], 2)

    def test_base_sees_a_script_that_was_renamed(self):
        self.git("init", "-q", "-b", "trunk")
        write(self.root, {"runbooks/a.md": "```sh\n./runbooks/restart.sh\n./runbooks/gone.sh\n```\n", "runbooks/restart.sh": "x"})
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        self.git("mv", "runbooks/restart.sh", "runbooks/start.sh")
        self.assertEqual(self.check({}, "--base", "trunk"), ({("HIGH", "stale-command")}, 1))
        self.assertEqual([f["line"] for f in self.data["findings"]], [2])


if __name__ == "__main__":
    unittest.main()
