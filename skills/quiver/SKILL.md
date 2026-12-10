---
name: quiver
description: Opens the Quiver dashboard (/quiver) to stash, enable or disable plugins and see the context they cost. Nothing is stashed yet.
---

# Quiver

## Opened as /quiver, or asked to manage plugins

Start the dashboard in the background:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/serve.py" --background
```

If `python3` isn't found (common on Windows), run the same command with `python`, then `py -3`.
Give the user the printed URL in one line and say the server stops after 30 idle minutes.
Changes made with Apply take effect after Claude Code is restarted.

## Loading a stashed skill

Some plugins are stashed in the quiver instead of loading at startup. Their skills,
agents and commands still work: load them on demand from the vault.

Vault: `/root/.claude/quiver/vault`

1. Read `/root/.claude/quiver/vault/CATALOG.md` (one line per stashed plugin) and pick the plugin that fits the task.
2. Read that plugin's `INDEX.md`. It lists every skill, agent and command with its description.
3. Read the matching file (for a skill, its `SKILL.md`) and follow it exactly as if it were loaded natively.
   Relative links inside it resolve from that file's folder.
4. For a stashed agent, run its file's instructions through a general-purpose subagent.
5. Tell the user in one short line which stashed item you loaded, for example "Loaded marketing/seo-audit from the quiver."

If nothing in the catalog fits, carry on normally. If a step needs a connector (MCP server) of a
stashed plugin, say so and suggest setting that plugin to Active with `/quiver`.
