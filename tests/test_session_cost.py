"""Tests for the transcript reader of the session-cost skill. Every transcript here is made up."""

import datetime
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_claude_api_scan import load  # noqa: E402
from test_scripts import TempCase, call_main  # noqa: E402

tool = load("session-cost", "read_sessions")
START = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
PRIVATE = "the-private-sentence"


class Transcript:
    def __init__(self, session="aaaa1111-0000"):
        self.session, self.rows, self.clock, self.count = session, [], 0, 0

    def at(self, seconds):
        self.clock += seconds
        return (START + datetime.timedelta(seconds=self.clock)).isoformat().replace("+00:00", "Z")

    def reply(self, model="claude-opus-5-6", tokens=(0, 0, 0, 0, 0), blocks=(), wait=1, side=False, **usage):
        """tokens: input, 5-minute write, 1-hour write, read, output"""
        self.count += 1
        new, short, long, read, out = tokens
        self.rows.append({"type": "assistant", "sessionId": self.session, "isSidechain": side, "timestamp": self.at(wait), "uuid": f"u{self.session}{self.count}", "message": {
            "id": f"msg_{self.session}{self.count}", "model": model, "content": list(blocks) or [{"type": "text", "text": PRIVATE}],
            "usage": {"input_tokens": new, "output_tokens": out, "cache_read_input_tokens": read, "cache_creation_input_tokens": short + long, "cache_creation": {"ephemeral_5m_input_tokens": short, "ephemeral_1h_input_tokens": long}, **usage}}})
        return self

    def call(self, name, given, result, seconds=1, failed=False, **more):
        number = f"toolu_{self.session}{self.count}"
        self.reply(blocks=[{"type": "tool_use", "id": number, "name": name, "input": given}], **more)
        self.rows.append({"type": "user", "sessionId": self.session, "timestamp": self.at(seconds), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": number, "content": result, "is_error": failed}]}})
        return self


class Reading(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.root / "prøjects dir"

    def save(self, transcript, name=None, extra=""):
        path = self.root / "-home-x-project" / (name or f"{transcript.session}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r) for r in transcript.rows) + "\n" + extra, encoding="utf-8")

    def read(self, *words):
        code, output = call_main(tool, self.root, *words, "--format", "json")
        self.assertEqual(0, code, output)
        self.assertNotIn(PRIVATE, output)
        return json.loads(output)

    def test_cost(self):
        self.save(Transcript().reply(tokens=(1_000_000, 0, 0, 0, 0)).reply(tokens=(0, 1_000_000, 0, 0, 0)).reply(tokens=(0, 0, 1_000_000, 0, 0)).reply(tokens=(0, 0, 0, 1_000_000, 0)).reply(tokens=(0, 0, 0, 0, 1_000_000)))
        result = self.read()
        self.assertEqual({"input": 4, "cache_write_5m": 5, "cache_write_1h": 8, "cache_read": 0.2, "output": 20}, result["cost_by_kind"])
        self.assertAlmostEqual(37.2, result["cost_usd"])

    def test_special_prices(self):
        self.save(Transcript().reply("claude-haiku-5-5", (100_000, 0, 0, 0, 0)))
        self.assertAlmostEqual(0.01, self.read()["cost_usd"])
        self.save(Transcript().reply("claude-haiku-5-5", (100_000, 0, 0, 1, 0)))
        self.assertAlmostEqual(0.05, self.read()["cost_usd"], 4)
        self.save(Transcript().reply("claude-opus-5-5", (1_000_000, 0, 0, 0, 0), speed="fast"))
        self.assertAlmostEqual(8, self.read()["cost_usd"])
        self.save(Transcript().reply("claude-opus-5-5", (1_000_000, 0, 0, 0, 0), inference_geo="us"))
        self.assertAlmostEqual(4.4, self.read()["cost_usd"])
        self.save(Transcript().reply("claude-opus-5-5", server_tool_use={"web_search_requests": 100}))
        self.assertAlmostEqual(1, self.read()["cost_usd"])

    def test_steps_that_the_totals_leave_out(self):
        """The advisor, a compaction on the server, and a declined attempt stand only in usage.iterations."""
        step = lambda kind, new, out, **more: {"type": kind, "input_tokens": new, "output_tokens": out, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, **more}
        self.save(Transcript().reply("claude-sonnet-5-6", (1_000_000, 0, 0, 0, 0), iterations=[step("message", 1_000_000, 0), step("advisor_message", 1_000_000, 100_000, model="claude-opus-5-6")]))
        result = self.read()
        self.assertAlmostEqual(2 + 4 + 2, result["cost_usd"])
        self.assertEqual({"times": 1, "cost_usd": 6}, result["steps_inside_requests"]["advisor"])
        self.assertEqual(1_000_000, result["models"]["claude-opus-5-6"]["input"])
        self.save(Transcript().reply(tokens=(0, 0, 0, 0, 0), iterations=[step("compaction", 1_000_000, 0), step("message", 0, 0)]))
        self.assertAlmostEqual(4, self.read()["cost_usd"])
        attempts = lambda out: [step("message", 1_000_000, out, model="claude-opus-5-5"), step("fallback_message", 1_000_000, 0, model="claude-opus-5")]
        self.save(Transcript().reply("claude-opus-5", (1_000_000, 0, 0, 0, 0), iterations=attempts(100_000)))
        self.assertAlmostEqual(5 + 4 + 2, self.read()["cost_usd"])
        self.save(Transcript().reply("claude-opus-5", (1_000_000, 0, 0, 0, 0), iterations=attempts(0)))
        self.assertAlmostEqual(5, self.read()["cost_usd"])
        self.save(Transcript().reply(tokens=(1_000_000, 0, 0, 0, 0), iterations=None))
        self.assertAlmostEqual(4, self.read()["cost_usd"])

    def test_unknown_model_is_named_and_not_guessed(self):
        self.save(Transcript().reply("some-other-model", (1_000_000, 0, 0, 0, 0)).reply("claude-opus-9", (5, 0, 0, 0, 5)))
        result = self.read()
        self.assertEqual((0, {"some-other-model": 1, "claude-opus-9": 1}), (result["cost_usd"], result["unpriced_requests"]))
        self.assertIn("claude-opus-9", " ".join(result["notes"]))

    def test_model_names_of_other_platforms(self):
        for name in ("us.anthropic.claude-opus-4-6-v1:0", "claude-opus-4-6[1m]", "claude-opus-4-6@20260101", "claude-opus-4-6-20260101", "anthropic/claude-opus-4-6"):
            self.assertEqual("claude-opus-4-6", tool.plain(name), name)

    def test_a_reply_in_several_lines_or_files_counts_once(self):
        t = Transcript().reply(tokens=(0, 0, 0, 0, 1000))
        t.rows.append(json.loads(json.dumps(t.rows[0])))
        t.rows[0]["message"]["usage"]["output_tokens"] = 3
        self.save(t)
        self.save(t, "bbbb-fork.jsonl")
        result = self.read()
        self.assertEqual((1, 1000), (result["requests"], result["models"]["claude-opus-5-6"]["output"]))

    def test_subagents(self):
        main, sub = Transcript().reply(tokens=(0, 0, 0, 0, 1000)), Transcript()
        sub.count = 50
        sub.reply(tokens=(0, 0, 0, 0, 3000), side=True)
        self.save(main)
        self.save(sub, "aaaa1111-0000/subagents/agent-7.jsonl")
        result = self.read()
        self.assertEqual((0.75, 1), (result["subagents"]["share"], len(result["sessions"])))
        self.assertIn("Subagents cost 75%", str(result["advice"]))

    def test_repeats(self):
        t = Transcript()
        for _ in range(3):
            t.call("Bash", {"command": f"npm test -- {PRIVATE}"}, "1 failed", failed=True)
        for number in range(3):
            t.call("Bash", {"command": "git status"}, f"state {number}")
        for _ in range(3):
            t.call("Read", {"file_path": "/x/secret-plan.py"}, "code").call("Edit", {"file_path": "/x/secret-plan.py"}, "ok")
        self.save(t)
        result = self.read()
        self.assertEqual([("Bash", 3, True)], [(r["tool"], r["times"], r["failed"]) for r in result["repeats"]])
        self.assertTrue(result["repeats"][0]["what"].startswith("npm"))
        self.assertIn("failed 3 times", str(result["advice"]))

    def test_paths_and_commands_stay_hidden(self):
        fake = "ghp_" + "a1" * 12
        t = Transcript().call("Read", {"file_path": "/home/x/secret-plan.py"}, "y" * 90_000, 1).call("Bash", {"command": f"TOKEN={fake} curl https://internal.example"}, "z" * 60_000, 45)
        self.save(t)
        text = json.dumps(self.read())
        for word in ("secret-plan", "internal.example", fake):
            self.assertNotIn(word, text)
        self.assertIn("*.py", text)
        self.assertIn("curl", text)
        shown = json.dumps(self.read("--show-paths"))
        self.assertIn("secret-plan.py", shown)
        self.assertIn("internal.example", shown)
        self.assertNotIn(fake, shown)

    def test_big_results_and_slow_calls(self):
        image = [{"type": "image", "source": {"data": "A" * 900_000}}, {"type": "text", "text": "ok"}]
        self.save(Transcript().call("Bash", {"command": "cat log"}, "y" * 80_000, 90).call("Read", {"file_path": "a.png"}, image).call("Agent", {"prompt": "x"}, "done", 900))
        result = self.read()
        self.assertEqual([("Bash", 20_000)], [(r["tool"], r["tokens_about"]) for r in result["biggest_results"]])
        self.assertEqual([("Bash", 90)], [(r["tool"], r["seconds"]) for r in result["slowest"]])

    def test_cache_misses(self):
        def causes(second_model="claude-opus-5-6", wait=10, read=0, compact=False, write=60_000):
            t = Transcript().reply(tokens=(10, 50_000, 0, 0, 10))
            if compact:
                t.rows.append({"type": "system", "subtype": "compact_boundary", "uuid": "c1", "sessionId": t.session, "timestamp": t.at(1), "compactMetadata": {"trigger": "auto"}})
            self.save(t.reply(second_model, (10, write, 0, read, 10), wait=wait))
            return self.read()["cache_misses"]
        self.assertEqual(1, len([c for c in causes() if "changed" in c]))
        self.assertEqual(["another model"], list(causes("claude-sonnet-5-6")))
        self.assertEqual(1, len([c for c in causes(wait=600) if "pause" in c]))
        self.assertEqual({}, causes(read=50_000, write=500))
        self.assertEqual({}, causes(compact=True))
        self.assertEqual({}, causes(write=900))
        self.assertAlmostEqual(50_000 * (5 - 0.2) / 1e6, sum(c["cost_usd"] for c in causes().values()))

    def test_errors_and_own_figure(self):
        t = Transcript().reply(tokens=(0, 0, 0, 0, 1000))
        t.reply("<synthetic>")
        t.rows[-1].update(isApiErrorMessage=True, error="rate_limit")
        t.rows.append({"type": "cost-state", "sessionId": t.session, "totalCostUSD": 0.02})
        self.save(t)
        result = self.read()
        self.assertEqual((1, {"rate_limit": 1}, 0.02, 0.02), (result["requests"], result["api_errors"], result["claude_code_cost_usd"], result["cost_usd"]))

    def test_unknown_lines_are_tolerated_and_counted(self):
        t = Transcript().reply(tokens=(0, 0, 0, 0, 10))
        t.rows += [{"type": "something-new", "x": [1]}, {"type": "assistant", "message": {"content": "text", "model": "m"}}, {"type": "user", "message": "text"}, [1, 2], {"type": "assistant", "message": None}]
        self.save(t, extra="{broken\n")
        self.assertIn("1 broken line(s), 1 repl(ies)", " ".join(self.read()["notes"]))

    def test_days_session_and_folder(self):
        old = Transcript("cccc-old").reply(tokens=(0, 0, 0, 0, 10))
        old.rows[0]["timestamp"] = "2020-01-01T00:00:00Z"
        self.save(old)
        self.save(Transcript().reply(tokens=(0, 0, 0, 0, 10)))
        self.assertEqual(1, self.read()["requests"])
        self.assertEqual(2, self.read("--days", 0)["requests"])
        self.assertEqual(["cccc-old"], [s["id"] for s in self.read("--session", "cccc")["sessions"]])
        self.assertEqual("-home-x-my-project", tool.folder_name("/home/x/my_project"))
        config = self.root.parent / "config"
        with mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(config)}):
            place = config / "projects" / tool.folder_name(Path.cwd().resolve())
            place.mkdir(parents=True)
            self.assertEqual(2, call_main(tool)[0])
            (place / "s.jsonl").write_text(json.dumps(Transcript().reply(tokens=(0, 0, 0, 0, 10)).rows[0]))
            self.assertEqual(0, call_main(tool)[0])

    def test_old_price_table(self):
        self.save(Transcript().reply(tokens=(0, 0, 0, 0, 10)))
        with mock.patch.dict(tool.PRICES, checked_on="2020-01-01"):
            self.assertIn("days old", " ".join(self.read()["notes"]))

    def test_nothing_to_read(self):
        self.assertEqual(2, call_main(tool, self.root)[0])
        self.save(Transcript())
        self.assertEqual(2, call_main(tool, self.root)[0])

    def test_text_output(self):
        self.save(Transcript().call("Bash", {"command": "cat log"}, "y" * 80_000, 90, tokens=(10, 0, 0, 0, 100)))
        code, output = call_main(tool, self.root)
        self.assertEqual(0, code)
        for word in ("claude-opus-5-6", "Biggest results", "Slowest calls", "What to try", "not a bill"):
            self.assertIn(word, output)


if __name__ == "__main__":
    unittest.main()
