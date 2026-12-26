---
name: tool-audit
description: Checks the tools you give an agent, from MCP servers, Anthropic tools arrays, and SDK code. Finds vague descriptions, look-alike tools, untyped parameters, missing destructive hints, secrets as parameters, and token cost. Use when writing an MCP server, or when Claude picks the wrong tool or passes wrong arguments.
argument-hint: "[path | tools.json | -] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/audit_tools.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/audit_tools.py" *)
---

# Tool audit

A model sees a tool as a name, a description, and a schema, and nothing else. When it calls the wrong one, the cause is often in those three. This script reads the definitions the way the model gets them, from a saved tool list or straight from the code, and starts no server.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_tools.py"                     # every tool defined in the project
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_tools.py" src/server.ts       # one file or folder
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_tools.py" tools.json          # an MCP tools/list answer or a tools array
python3 "${CLAUDE_SKILL_DIR}/scripts/audit_tools.py" --base main         # tools that this branch touched
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = no tool was found, or something could not be read. A comment `apei-allow: reason` accepts a finding.

It understands FastMCP and the MCP SDKs for Python, TypeScript, Go (also mcp-go), and Rust, `@beta_tool`, `betaZodTool`, the Agent SDK's `tool()`, plain `tools` arrays, Zod schemas, and Python signatures with docstrings. A server in C#, Java, Kotlin, Ruby, PHP, or Swift is named as not read, with exit code 2. The best input is still the list your server really sends, because frameworks add to it: save the `tools/list` answer and check that file.

## What the findings mean

| Group | Findings |
|---|---|
| The API or the client rejects it | `bad-name`, `duplicate-name`, `schema-not-object`, `required-mismatch`, `strict-schema`, `strict-limits`, `all-deferred` |
| The model cannot tell what it does | `no-description` (HIGH), `thin-description`, `long-description`, `same-description`, `similar-names` |
| The model has to guess an argument | `undocumented-parameter`, `untyped-parameter`, `enum-in-prose`, `deep-schema` |
| It can do harm | `secret-parameter`, `wrong-hint` (HIGH), `silent-danger`, `no-hints` |
| It costs too much context | `too-many-tools`, `unbounded-result` |

The last lines count the tools and estimate their size. That sum is paid in every request, or read from the cache in every request.

## How to write the fix

1. **Description**: what it does, when to use it and when to use another tool instead, what comes back, and its limits. Three or four sentences are normal; Anthropic calls them [by far the most important factor](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools#best-practices-for-tool-definitions).
2. **Parameters**: `customer_id`, not `id`. Give the format and say where the value comes from ("the `id` field of `search_customers`"). Known values belong into an `enum`.
3. **Fewer tools**: one tool per task a person would name, not one per endpoint. Merge `get_x_by_id`, `get_x_by_name`, and `list_x` when they answer the same question.
4. **Results**: names next to ids, a page size, and a `response_format` with `concise` and `detailed` ([Anthropic's guide](https://www.anthropic.com/engineering/writing-tools-for-agents)). An error message says what to change in the call.
5. **Hints**: `readOnlyHint: true` on tools that only read, `destructiveHint: true` on those that delete or send. Without hints, a client has to expect the worst. `wrong-hint` compares the hint with the verb: `cancel_order` or `send_email` that "only reads" is HIGH; `create_`, `update_`, or `set_` is MEDIUM, because the result may be only a text.
6. **Secrets**: never a parameter. The server reads them from its environment.

Do not rename a published tool only because of `similar-names`: users have permission rules with the old name. Improve the description first.

## Many tools

| Situation | Use |
|---|---|
| Fewer than about 10 tools | Load all of them |
| 10 or more, or more than 10,000 tokens of definitions | [Tool search](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool): `defer_loading: true` on the rest, the few that are always needed stay loaded |
| Many calls whose raw results nobody needs to read | [Programmatic tool calling](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling): the model writes code that calls the tools and returns the summary |
| An MCP server in Claude Code | Nothing to do in most cases: [tool search is built in](https://code.claude.com/docs/en/mcp), and short, distinct descriptions make it find the tool |

## Traps

- A hint is a statement by the server, not protection. A client should trust it only from a server it trusts.
- `strict: true` guarantees the format, not a sensible value. Some keywords are rejected with it, and up to the 5.5 models a request may hold 20 strict tools, 24 optional parameters, and 16 unions.
- More text is not always better. Two tools with long, similar descriptions are harder to tell apart than two short ones that name their difference.
- [MCP events](https://code.claude.com/docs/en/mcp#subscribe-to-events-from-an-mcp-server) (public beta in Claude Code) bring text from others into a session that can act on it. Offer few of them, and keep tools that change something behind an approval.
- Changing a tool list invalidates the prompt cache from the first token on.

## Limits and better tools

- It judges definitions, not behavior. Whether the model picks the right tool shows only in runs: write 20 real requests, and score them with the skill `agent-eval`.
- Tools that are built in a loop from an API specification are counted only when their list is saved to a file.
- `unbounded-result` looks at names and parameters, not at what the server returns.
- For the protocol itself (transport, errors, capabilities) use the MCP Inspector. Token numbers are characters divided by 4; `messages.count_tokens` gives the real ones.

## Measured

On 24 December 2026:

- 113 skill and plugin repositories: 21 define tools, 1,485 in total. 10 HIGH, all `secret-parameter` (`bootstrapSecret`, `bearer_token`) and all true on reading; 163 MEDIUM, most of them identical descriptions, dotted or slashed names, and parameters without an explanation.
- 20 MCP servers and SDKs, 10 of them looked at only once after the rules were done: 13 define tools that it can read, 1,465 in total, among them GitHub's server in Go with 125. 4 HIGH, all `no-description`, all true. No false `wrong-hint` among the HIGH ones.

## Remember

> If a new colleague could not choose between two of your tools by reading them, the model cannot either.
