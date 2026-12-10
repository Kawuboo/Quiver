<p align="center"><img src="assets/quiver-wordmark.svg" alt="Quiver" height="48"></p>

<p align="center"><strong>Keep every plugin. Load only what you use.</strong><br>
A Claude Code plugin that keeps your other plugins out of the context window until a task needs them.</p>

![The Quiver dashboard](assets/screenshot-light.png)

## Why

Plugins are great until you have a lot of them. Every enabled plugin puts the descriptions of its
skills, agents and commands, and the instructions and tools of its MCP connectors, into **every**
session, before you type a single word. With 30 plugins that is tens of thousands of tokens on every
new conversation:

- **You pay for it every time.** The same descriptions are sent again on each new session.
- **Claude chooses worse.** Claude Code caps the list of skills it shows the model. Past that cap,
  descriptions get cut short, so the right skill is harder to pick.
- **You end up uninstalling** plugins you'd like to keep, just to make room.

## What Quiver does

Quiver puts plugins you don't need all the time into a **quiver**: a vault on your disk. Only one small
skill stays loaded. Its description names every stashed skill, so when you ask for something a stashed
plugin does, Claude opens the quiver and loads that one skill, in full, right then.

- **Nothing to uninstall.** Every plugin stays one request away.
- **Lighter sessions from the first message.** Stashed plugins cost nothing at startup.
- **A dashboard to decide.** See what each plugin costs, pick a profile, review the exact change,
  apply. Your choice holds for every session after that.

## Proof

A new session in the Claude desktop app with 30 plugins installed, before and after the *Minimal*
profile, measured with Claude Code's own `/context` command:

![Before and after Quiver, measured with /context](assets/before-after.png)

- **9.2k fewer tokens** on the lines plugins add, on every new session (−21%).
- **88 fewer MCP tools** loaded and 94k fewer deferred tool definitions for Claude to search.
- **Agents cut from 27 to 13.**
- Skills drop less, by design: the list was full and truncated before, so the room freed goes to
  complete descriptions of the skills that remain.
- **Stashed skills still work.** In that light session, asking *"run an SEO audit of my site"* made
  Claude answer *"Loaded marketing/seo-audit from the quiver"* and follow the full workflow.

How much you save depends on your plugins. The dashboard shows the estimate for your own setup before
you apply anything.

## Install

Quiver needs **Python 3** (standard library only). On Windows: `winget install Python.Python.3.12`.

**Claude desktop app**

1. Plug-ins › *Add from a repository* › `Kawuboo/quiver`, then install **Quiver**.
2. Quit the app completely (tray icon › Quit) and reopen it.

**Claude Code CLI**

```
claude plugin marketplace add Kawuboo/quiver
claude plugin install quiver@quiver
```

Then restart Claude Code. To try it without installing: `claude --plugin-dir /path/to/quiver`.

## Quick start

Claude loads plugins when a session starts, so Quiver changes take effect from the **next** session.
Set it up once, before you start a project:

1. In any session, type **`/quiver`**. The dashboard opens in your browser.
2. Pick a profile, or set each plugin yourself, then click **Review and apply**.
3. **Restart** Claude (desktop app: tray icon › Quit, then reopen) and start a **new** session.
4. Work as usual. When you ask for something a stashed plugin does, Quiver loads it.

Want to see the difference? Type `/context` in a new session before and after.

You only come back to `/quiver` to change your setup: after installing new plugins, or to make a plugin
*Active* again when you need its connectors.

## The three states

| State | At session start | When a task needs it |
|---|---|---|
| **Active** | Loaded, costs tokens | Ready, with its MCP connectors |
| **Stashed** | Not loaded | Quiver loads the skill from the vault |
| **Disabled** | Not loaded | Unavailable until you make it Active |

A stashed plugin brings back its **skills, agents and commands**, not its MCP connectors. Plugins that
need to run at startup can only be Active or Disabled, and the dashboard says why:

| Plugin has | States offered |
|---|---|
| Skills, agents or commands only | Active · Stashed · Disabled |
| Remote MCP connectors (http) | Active · Stashed · Disabled, **MCP** label: connectors stay off while stashed |
| Hooks | Active · Disabled, **hook** label: hooks must run at session start |
| Local MCP servers | Active · Disabled, **MCP** label: the server must start with the session |

## Profiles

- **Current**: what's on disk right now.
- **All**: everything Active.
- **Dev**: coding plugins Active, the rest stashed.
- **Minimal**: everything that can be stashed is stashed.
- **Your own**: set things up, then *Save profile*. Switch in one click, for example a profile per project.

## The dashboard

- A live gauge: tokens loaded at startup against everything enabled, and the share saved.
- One row per plugin with its icon, description, skill, agent and command counts, cost, and state.
- Search, light and dark themes (or follow the system), keyboard accessible, works down to 360 px wide.
- **Review and apply** lists every change and the exact settings diff, asks you to confirm, backs up
  your settings, applies, and reminds you to restart.

It runs on a small local server: Python standard library, `127.0.0.1` only, a random port, a secret
token in the URL, and it stops after 30 idle minutes. Using the dashboard costs no tokens: only typing
`/quiver` does, once.

## How it works

```
session start ──> quiver skill (one description naming every stashed skill)
                        │  task matches, e.g. "SEO audit"
                        ▼
              vault/CATALOG.md          one line per stashed plugin
                        ▼
              vault/marketing/INDEX.md  every skill, agent and command
                        ▼
              vault/marketing/skills/seo-audit/SKILL.md   loaded and followed
```

- **Stash** copies the whole plugin into `~/.claude/quiver/vault`, rewrites `${CLAUDE_PLUGIN_ROOT}` so
  its scripts and references point at the copy, rebuilds the catalog and the gatekeeper's description,
  then turns the original off so its descriptions stop loading.
- **Unstash** removes the copy and turns the plugin back on.
- **On and off** go through `claude plugin enable|disable`, or write `enabledPlugins` in
  `~/.claude/settings.json` when there's no `claude` command. Plugins from the desktop app's catalog
  are turned off for Claude Code sessions with `"<name>@inline": false`; the app's own Plug-ins page
  may still show them on.
- Settings files are backed up to `~/.claude/quiver/backups/` before every apply.

## Good to know

- **First use of a stashed skill:** Claude Code asks permission to read the vault. Approve it, or add
  `"Read(~/.claude/quiver/**)"` to `permissions.allow` in `~/.claude/settings.json` to skip the prompt.
- **Updating Quiver:** the desktop app doesn't refresh marketplaces on its own. Sync the `quiver`
  marketplace (or `claude plugin marketplace update quiver`), remove and reinstall Quiver, then restart.
  The dashboard footer shows the version that's running.
- **Updating a stashed plugin:** the vault keeps a copy, so run `stash.py resync` after the original
  updates.
- **Costs** in the dashboard use 4 characters per token. `/context` uses a real tokenizer and reads
  somewhat higher; the ratios between plugins hold.
- Stashed agents run through a general-purpose subagent with the agent's instructions.

## Command line

```
python3 scripts/scanner.py              # cost table of installed plugins (--json for data)
python3 scripts/stash.py stash marketing@synced
python3 scripts/stash.py unstash marketing
python3 scripts/stash.py resync         # re-copy every stashed plugin from its source
python3 scripts/serve.py                # the dashboard, in the foreground
```

The stash commands only move files: turn the original off with `claude plugin disable <plugin>`
(the dashboard does both). On Windows, use `python` or `py -3` instead of `python3`.

## Tests

```
python3 -m unittest discover -s tests
```

Fixture plugins cover skills-only plugins, hooks, local and remote MCP, icons and desktop-app plugins.
The tests check the scanner, the stash and unstash round trip, that every rewritten path exists, that
plugins with hooks or local MCP are never offered *Stashed*, and the settings writes.

## Credits

Typeface: [Mona Sans](https://github.com/github/mona-sans), SIL Open Font License 1.1
(`dashboard/fonts/OFL.txt`). Code: MIT, see `LICENSE`.
