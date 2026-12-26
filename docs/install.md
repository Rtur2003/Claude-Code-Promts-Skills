# Install, update, remove

The library is made for Claude Code. The skills also run in other tools, because `SKILL.md` is an [open format](https://agentskills.io/specification). The rest does not travel:

| Part | Claude Code | Codex | Copilot CLI | Cursor / Grok Build | Gemini CLI | Tools that only read skills |
|---|---|---|---|---|---|---|
| Skills and their scripts | yes | yes | yes | yes | yes | yes |
| Safety hooks | yes | no | no | no | no | no |
| Review agents | yes | no | no | no | no | no |
| Workflows, output style | yes | no | no | no | no | no |
| `find-prompt` and the prompt library | yes | yes | yes | yes | no | no |
| `apei-all` (installs all packs) | yes | no | no | no | no | no |

**Without the hooks nothing stops a dangerous command.** Use your tool's own approval settings.

What we ran ourselves: Claude Code 2.1.358, on Linux, from a local clone. For the other tools the commands come from their documentation or source code on 24 December 2026. We did not run them. If one is wrong, please open an issue.

## Claude Code

In a session, one line per plugin ([docs](https://code.claude.com/docs/en/plugins/install)):

```text
/plugin install apei --marketplace Rtur2003/Claude-Code-Promts-Skills
/plugin install apei-backend@claude-code-prompts
```

The first line also registers the marketplace, which is called `claude-code-prompts`. If the answer says so, type `/reload-plugins`. In a shell the same works with `claude plugin install ...`. For a whole team, add `--scope project` and commit `.claude/settings.json`; each person then runs the same command once.

| Plugin | For |
|---|---|
| `apei` | The core: checks for finished work, safety hooks, review agents, prompts |
| `apei-quality`, `apei-backend`, `apei-web`, `apei-infra`, `apei-apps`, `apei-ai` | Fields of software work |
| `apei-data`, `apei-office`, `apei-research` | Data, office documents, research and teaching |
| `apei-all` | All of them. Read [context-cost.md](context-cost.md) first |

### Update

```bash
claude plugin marketplace update claude-code-prompts
claude plugin update apei@claude-code-prompts
```

There is one update command per plugin. To update all at once, use **Update marketplace** on the **Marketplaces** tab of `/plugin`. Automatic updates are off for marketplaces like this one; you can turn them on there ([docs](https://code.claude.com/docs/en/plugins/install#keep-plugins-updated)). Open sessions need `/reload-plugins`.

If you had the plugin under its old name `claude-code-prompts`, the update moves you to `apei`.

### Remove

```bash
claude plugin uninstall apei-backend@claude-code-prompts   # one plugin
claude plugin uninstall apei-all --prune                   # the bundle and the parts that came with it
claude plugin marketplace remove claude-code-prompts       # everything, with saved options and data
```

`claude plugin disable <name>` switches a plugin off and keeps it. A part of `apei-all` cannot be disabled while the bundle is enabled.

### Versions

Every plugin has a `version` in its `plugin.json`, and all of them are released together with the same number. You get new content only when that number goes up. Our bundle asks for no particular version, so it takes what the marketplace has.

If your own plugin depends on one of ours and needs a fixed version, Claude Code looks for a git tag named `<plugin>--v<version>`, for example `apei-quality--v4.0.1` ([docs](https://code.claude.com/docs/en/plugins/dependencies#tag-plugin-releases-for-version-resolution)). Without such a tag it takes the current copy and refuses to load your plugin if the version does not fit. To stay on one state of the whole library, add the marketplace with a tag or commit: `claude plugin marketplace add Rtur2003/Claude-Code-Promts-Skills#<ref>`.

## Codex

```bash
codex plugin marketplace add Rtur2003/Claude-Code-Promts-Skills
codex plugin add apei@claude-code-prompts
codex plugin add apei-web@claude-code-prompts
```

Codex reads `.agents/plugins/marketplace.json` ([docs](https://developers.openai.com/codex/plugins/build.md)); `plugin add` is in its [command line source](https://github.com/openai/codex/blob/main/codex-rs/cli/src/plugin_cmd.rs). Update with `codex plugin marketplace upgrade claude-code-prompts`, remove with `codex plugin remove apei@claude-code-prompts`.

Codex starts plugin hooks from a portable `plugin.json` only when the plugin asks for it there. We do not, because the hooks are tested with Claude Code only.

## GitHub Copilot CLI

```bash
copilot plugin marketplace add Rtur2003/Claude-Code-Promts-Skills
copilot plugin install apei@claude-code-prompts
copilot plugin install apei-web@claude-code-prompts
```

Copilot reads the same `.claude-plugin/marketplace.json` as Claude Code ([docs](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)). Update with `copilot plugin update --all`, remove with `copilot plugin uninstall apei`.

## Cursor and Grok Build

Open **Customize**, choose **From GitHub Repository**, enter `Rtur2003/Claude-Code-Promts-Skills`, and pick the plugins ([docs](https://docs.grok.com/build/agents-window/skills.md)). They are listed in `.cursor-plugin/marketplace.json`.

## Gemini CLI

One command per plugin:

```bash
gemini skills install https://github.com/Rtur2003/Claude-Code-Promts-Skills --path skills
gemini skills install https://github.com/Rtur2003/Claude-Code-Promts-Skills --path plugins/apei-web/skills
```

Add `--scope workspace` to install for one project only. Run the command again to update, and use `gemini skills uninstall <name>` to remove ([docs](https://geminicli.com/docs/cli/using-agent-skills.md), `--path` from its [source](https://github.com/google-gemini/gemini-cli/blob/main/packages/cli/src/commands/skills/install.ts)).

**Why there is no Gemini extension here:** an extension also loads `hooks/hooks.json` and `agents/` from the same folder ([docs](https://geminicli.com/docs/extensions/reference.md)). Ours are in the format of Claude Code. Gemini CLI would warn about each hook event at every start and reject the agents.

**Antigravity CLI**, which replaces Gemini CLI for personal Google plans, reads `.agents/skills/` in a project ([docs](https://www.antigravity.google/docs/cli/gcli-migration)). Use one of the two installers below.

## Every other tool that reads skills

Two installers copy the skill folders to the right place, for Amp, Antigravity, Cline, Devin Desktop (Windsurf), OpenCode, Warp, and others:

```bash
gh skill install Rtur2003/Claude-Code-Promts-Skills --agent opencode      # choose from a list
npx skills add Rtur2003/Claude-Code-Promts-Skills --list                  # look first
npx skills add Rtur2003/Claude-Code-Promts-Skills --skill diff-integrity
```

`gh skill` is part of newer [GitHub CLI](https://cli.github.com/manual/gh_skill_install) releases (2.89.0 does not have it) and updates with `gh skill update`. `npx skills` is a [tool by Vercel](https://github.com/vercel-labs/skills) and needs Node.js 22.20 or newer; it updates with `npx skills update` and removes with `npx skills remove`.

By hand: copy the skill folder, with its `scripts/`, to `.agents/skills/` in your project. Most tools read that folder. In OpenCode you can instead add a path to a clone to the `skills` list in `opencode.json` ([docs](https://opencode.ai/docs/skills.md)).

Two things to know when you copy single skills:

- `${CLAUDE_SKILL_DIR}` in a `SKILL.md` is the folder of that file. Claude Code fills it in. Other tools leave it as it is, and the text next to each command says so.
- `find-prompt` reads the `prompts/` folder of this repository, so on its own it has nothing to route to. Read the [prompt index](../prompts/english/INDEX.md) instead.

## For maintainers

The manifests of the other tools are generated. Edit only `.claude-plugin/plugin.json` of a plugin, then run `python3 tools/build_manifests.py`. With `--check` it reports what is out of date, versions that differ, plugins missing from a marketplace, and skills that other tools would refuse. The portable `plugin.json` names version 1.0.0 of the [Agent Plugins schema](https://agent-plugins.org/specification) although 1.1.0 exists, because Codex accepts only 1.0.0.

A release is a commit that raises `version` in every `plugin.json`. After it is on the main branch:

```bash
git tag v4.0.1 && git push origin v4.0.1      # the GitHub Action and the pre-commit hooks are used by this tag
claude plugin tag --push                      # in each plugin folder; creates apei--v4.0.1 and so on
```

Without the first tag, every workflow that was copied from the README fails.
