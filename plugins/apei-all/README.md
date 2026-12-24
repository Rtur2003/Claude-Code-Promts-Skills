# apei-all

Installs every APEI plugin in one step. It has no skills of its own: its manifest lists the core plugin `apei` and all packs as [dependencies](https://code.claude.com/docs/en/plugins/dependencies), and Claude Code installs them with it.

```text
/plugin install apei-all --marketplace Rtur2003/Claude-Code-Promts-Skills
```

## Before you install everything

Each plugin adds the names and descriptions of its skills to every session, whether you use them or not. Claude Code reserves 1% of the model's context window for that list and drops descriptions when it is full, and a skill without a description is found less often ([how the list is cut](https://code.claude.com/docs/en/skills#skill-descriptions-are-cut-short)). With a 200,000-token model, all packs together do not fit; with a 1,000,000-token model they do. The measured size of each plugin is in [context-cost.md](https://github.com/Rtur2003/Claude-Code-Promts-Skills/blob/main/docs/context-cost.md).

If you work in one or two fields, install `apei` and those packs.

## Remove it

```bash
claude plugin uninstall apei-all --prune
```

`--prune` also removes the parts that came with it. Without it they stay installed. A part that you installed yourself always stays. While the bundle is enabled, Claude Code refuses to disable one of its parts.

License: [MIT](LICENSE).
