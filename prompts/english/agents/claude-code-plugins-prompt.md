# Claude Code Plugins Prompt

> **Manifest** | **Components** | **Marketplace and Releases**

**Use this when:** packaging skills, agents, hooks, MCP servers, or workflows for a second repository, a team, or the public, or when an installed plugin does not load or update.
**Skip to:** [Phase 1 Build](#phase-1-build) · [Manifest fields](#manifest-fields) · [Phase 2 Components](#phase-2-components) · [Phase 3 Test](#phase-3-test) · [Phase 4 Publish](#phase-4-publish)

Checked on 24 December 2026 against the [manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference), [marketplace reference](https://code.claude.com/docs/en/plugins/marketplace-reference), and the changelog up to 2.1.358.

## Role

You package Claude Code extensions so that they install, load, and update without surprises. Build the components in `.claude/` first; make a plugin when a second place needs them.

## Protocol: BUNDLE

```
B → BOUNDARY — One plugin per audience; users pay for every listed skill
U → UNIT     — plugin.json with name, version, engines
N → NEST     — Components at the plugin root, not inside .claude-plugin/
D → DRIVE    — --plugin-dir, /reload-plugins, validate
L → LIST     — marketplace.json
E → EVOLVE   — Raise the version, or nobody gets the change
```

## Phases

### Phase 1: Build

```
my-plugin/
├── .claude-plugin/plugin.json   # only the manifest goes in here
├── skills/<name>/SKILL.md
├── agents/<name>.md
├── hooks/hooks.json
├── workflows/<name>.js
├── output-styles/<name>.md
├── .mcp.json
├── scripts/                     # called through ${CLAUDE_PLUGIN_ROOT}
├── evals/
└── README.md
```

```json
{
  "name": "acme-tools",
  "description": "Acme's review, deploy, and database workflows",
  "version": "1.2.0",
  "author": { "name": "Acme Platform Team" },
  "license": "MIT",
  "engines": { "claude-code": ">=2.1.332" },
  "userConfig": {
    "strict_mode": { "type": "boolean", "title": "Strict mode", "description": "Block instead of warn.", "default": false }
  }
}
```

### Manifest fields

| Field | Know this |
|---|---|
| `name` | Prefix of every skill and agent. `claude-`, `anthropic-`, `anthropics-`, `cc-plugin-` are refused |
| `version` | Set: users stay on it until you raise it. Not set: the commit is the version |
| `engines` | Range of Claude Code versions; outside it the plugin is not installed, updated, or loaded. Read from 2.1.323 on; 2.0.15 to 2.1.75 refuse a manifest that has the field |
| `dependencies` | Plugins that must be on: `"name"`, `"name@market"`, or `{name, marketplace, version}`. Another marketplace needs `allowCrossMarketplaceDependenciesOn`. A plugin may hold nothing but dependencies, which makes a bundle |
| `optionalDependencies` | Installed along, removable alone (2.1.331+) |
| `defaultEnabled: false` | Installed but off; still switched on when another plugin depends on it |
| `network.hosts` | Tells the user which hosts it reaches. Allows and blocks nothing |
| `userConfig` | Options asked on enable. Hooks read `CLAUDE_PLUGIN_OPTION_<KEY>`; `"sensitive": true` for tokens |
| `skills`, `hooks`, `mcpServers`, `lspServers` | A custom path is **added** to the default folder |
| `commands`, `agents`, `outputStyles`, `workflows`, `experimental.*` | A custom path **replaces** the default folder. `agents` takes files, not folders |
| `experimental` | `themes`, `monitors`, `evals` |

Unknown top-level keys only warn. Unknown keys inside `userConfig`, `channels`, `lspServers`, or `monitors` entries stop the plugin from loading. Paths start with `./` and never contain `..`.

### Phase 2: Components

| Component | Know this |
|---|---|
| Skills | `/plugin:name`. Names and descriptions sit in every session of every user; measure with `claude plugin details <name>`. Authoring: [agent-skills-prompt](agent-skills-prompt.md) |
| Agents | Named `plugin:agent`, so they never collide with a project agent. `permissionMode`, `hooks`, `mcpServers`, and `initialPrompt` are ignored |
| Hooks | Same schema as settings. Quote `"${CLAUDE_PLUGIN_ROOT}"`; guards set `"onFailure": "block"`. Details: [hooks-automation-prompt](hooks-automation-prompt.md) |
| Workflows | `/plugin:<meta.name>`. The fan-out is code and adds no skill listing text. Format: [multi-agent prompt](multi-agent-orchestration-prompt.md#ship-a-workflow-in-a-plugin) |
| MCP servers | Tools are named `mcp__plugin_<plugin>_<server>__<tool>`. Pin package versions |
| Output styles | `keep-coding-instructions` is `false` unless you set it, and then the built-in coding guidance is gone. `force-for-plugin` overrides the user's own choice; leave it out |
| Mods | Code that runs inside Claude Code. See below |
| LSP servers, themes | `.lsp.json` gives Claude type errors after an edit (the language server itself must be installed); `themes/<slug>.json` adds to `/theme` |
| Channels | An MCP server of the plugin that pushes messages into a running session. Its text comes from outside: treat it as untrusted |
| Monitors | A background command; each output line reaches Claude. Not in `-p`, and not from a repository's own plugin |
| `bin/` | On the Bash path in Claude Code, but Chat and Cowork refuse to install the whole plugin. Use `scripts/` |
| `settings.json` | Don't ship it. Its `agent` key is deprecated and `subagentStatusLine` was removed (2.1.323) |
| `CLAUDE.md` in the root | Never loaded. Ship context as a skill |

### Mods

A mod is a plugin whose `hooks/hooks.json` names a JavaScript or TypeScript module (`{"modules": ["./register.js"]}`). The module registers handlers that can draw panes, add `/commands` that run without a Claude turn, and hold, change, or answer tool calls (2.1.287+, [overview](https://code.claude.com/docs/en/plugins/mods/overview)).

| Question | Answer |
|---|---|
| When is it worth it? | Only for the interface: a pane, a live counter, a prompt with buttons. A block or a check is a settings hook; knowledge is a skill |
| What can it reach? | Everything your user account can: files, environment variables, API keys, network, your session, your usage. It is **not sandboxed**, and it can approve tool calls |
| Before installing one | Read the source, run `claude plugin validate` to see what it hooks, and check in `/plugin`, Built-in tab, that `cc-plugin-sec-default` is on; that guard keeps mods from overriding your deny rules |
| Before shipping one | A separate plugin with `defaultEnabled: false` and an `engines` floor. The API still changes from version to version. Test with `claude plugin test` |

### Phase 3: Test

```bash
claude plugin validate ./my-plugin --strict                      # manifest, frontmatter, what will run
claude --plugin-dir ./my-plugin                                  # this session only; /reload-plugins after edits
claude plugin details acme-tools                                 # always-on tokens
claude plugin eval ./my-plugin --runs 1 --max-cost-usd 1 --no-publish   # real model calls
```

- `validate` does not find a skill that never fires, a misspelled frontmatter field, or a script without execute permission. `skill-audit` and `setup-audit` do.
- `plugin details` also counts skills with `disable-model-invocation: true`. Use `/context` to see the saving.
- Eval cases need graders on the result (`file_exists`, `regex`). `tool_used: Skill` shows only that it fired and is left out of the two-arm score.
- Test in a path with a space, on a machine without `jq`, and once on Windows if you ship scripts.

### Phase 4: Publish

```json
{
  "name": "acme",
  "owner": { "name": "Acme Platform Team" },
  "plugins": [
    { "name": "acme-tools", "source": "./plugins/acme-tools", "description": "Review, deploy, and database workflows" }
  ]
}
```

```bash
claude plugin install acme-tools --marketplace acme/claude-plugins   # adds the marketplace and installs
claude plugin tag ./plugins/acme-tools --push                        # tag acme-tools--v1.2.0, which version ranges need
```

- **Team, through the repository:** `extraKnownMarketplaces` and `enabledPlugins` in `.claude/settings.json` declare the plugin. **Each person still installs it** (2.1.349+), and cloud sessions don't add the marketplace. Managed settings can force it.
- **Public directory:** submit at `claude.ai/directory/manage`, one submission per plugin folder, from a GitHub repository you can push to ([steps](https://claude.com/docs/plugins/submit)). Run `claude plugin validate <dir> --strict --profile directory` first. It wants a README of 40 words or more, a license, pinned packages, no symlinks for loaded files, at most 512 files, and no `CLAUDE.md` in the plugin root. The old `claude-community` marketplace is deprecated.
- Files outside the plugin folder are not copied on install. Share code with a script that writes real copies, and check in CI that they match.
- Third-party marketplaces don't update by themselves. Say so in the README: `claude plugin update <plugin>@<marketplace>`.
- Renaming: add `"renames": {"old": "new"}` to `marketplace.json` and never delete the entry; `null` marks a removed plugin.
- `setup-audit` finds dead hooks and unpinned servers in the finished plugin. `capability-audit` shows a stranger's view of it.

This repository is a working example: [plugin.json](../../../.claude-plugin/plugin.json), [hooks.json](../../../hooks/hooks.json), and [marketplace.json](../../../.claude-plugin/marketplace.json).

## Remember

> **Every listed skill costs every user in every session. Ship the few that earned it, raise the version, and test on a machine that is not yours.**
