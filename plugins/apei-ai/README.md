# apei-ai

For people who build on the Claude API, write tools and prompts for agents, or work in Claude Code all day. Six skills with Python scripts that read your files. No install step, no network, no API call.

```text
/plugin install apei-ai --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Use it for |
|---|---|
| [`claude-api-scan`](skills/claude-api-scan/SKILL.md) | API calls that return 400 or 404, or behave differently, on the model they name: Python, TypeScript, Rust, Go, Java, C#, Ruby, PHP, and curl |
| [`tool-audit`](skills/tool-audit/SKILL.md) | Tool definitions that a model misreads: MCP servers in Python, TypeScript, Go, and Rust, `tools` arrays, SDK code |
| [`agent-eval`](skills/agent-eval/SKILL.md) | Whether a new prompt, skill, or model is better, or only luckier: `compare cases.jsonl old.jsonl new.jsonl` |
| [`enforce-rules`](skills/enforce-rules/SKILL.md) | Rules in `CLAUDE.md` that a linter, hook, or permission rule should hold, and `--emit` for a ready example |
| [`long-run`](skills/long-run/SKILL.md) | Work over hours or several sessions, where "done" needs a proof |
| [`session-cost`](skills/session-cost/SKILL.md) | Where the tokens of your Claude Code sessions went |

Claude loads the skill that fits when you ask, for example, "can we switch to Opus 5.6?" or "why did I hit the limit so early?".

## What a result looks like

From small made-up files, shortened:

```text
claude-api-scan: 5 high, 1 medium; 1 file checked
HIGH   app.py:12  [budget-tokens] `thinking` with `budget_tokens` returns 400 on `claude-opus-5-6`. Send `{"type": "adaptive"}` ...
HIGH   app.py:15  [first-block] `claude-opus-5-6` can start its answer with a `thinking` block, and `.text` of it is an error. ...
HIGH   app.py:19  [retired-model] `claude-3-7-sonnet-20250219` was retired on 2026-02-19: requests fail with 404. ...

HIGH   tools.json:4  [secret-parameter] `delete_customer` takes `api_key`. The model has to read and write that secret, ...
MEDIUM tools.json:4  [undocumented-parameter] Nothing explains `id` of `delete_customer`, and the name alone can mean ...
tools.json: 2 tools, about 125 tokens. Largest: search_orders 81, delete_customer 44

variant          cases  runs  pass rate  95% interval        pass@3  pass^3  cost/pass
old                 30    90      61.1%  43.4% to 76.3%       86.7%   36.7%    $0.0507
new                 30    90      82.2%  65.2% to 92.0%      100.0%   60.0%    $0.0535
  better in 15, worse in 3, the same in 12. p = 0.0075
  VERDICT: new is better.

HIGH   CLAUDE.md:2  [contradicts-config] The line asks for quotes "single", and Prettier is set to "double" in `.prettierrc`. ...
HIGH   CLAUDE.md:4  [dead-command] `npm run lint` does not exist in this project. An agent tries it, fails, and guesses. ...

older     1  Port the client  (proven 2026-12-24T15:47 on other code: `test -f client.py`)
todo      2  Port the webhook
blocked   3  Check the invoice page  (needs a sandbox key)
OPEN: 1 of 3 done, 1 proven on older code: run verify, 1 blocked.

Same call, same result
    40 x  Bash ls … #7bef  in s1
```

For the four checks (`claude-api-scan`, `tool-audit`, `enforce-rules`, `agent-eval`), exit code 0 means nothing blocking was found, 1 means a HIGH finding or a variant that got worse, and 2 means that something could not be checked, which is never a pass. `claude-api-scan`, `tool-audit`, and `enforce-rules` take `--base main` to report only what a branch changed, `--format github` for annotations, and `--format sarif` for a report.

## What it does not do

- It does not call a model, so it cannot tell whether an answer is good. `agent-eval` scores results that you produced elsewhere.
- It does not rewrite your calls. Claude Code's bundled skill `claude-api` does, with `/claude-api migrate`.
- `session-cost` reads transcripts on your machine and prints no message text. It shows list prices, not your bill.
- `long-run` runs the proof commands you gave it, and only when you call `prove` or `verify`.
- The tables of models and prices are of 24 December 2026. After 90 days the scripts say that they are old. `claude-api-scan --models` prints the table.

Requires Python 3.10 or newer. License: [MIT](LICENSE).
