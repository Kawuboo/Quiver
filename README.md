<p align="center"><img src="assets/quiver-wordmark.svg" alt="Quiver" height="48"></p>

# Quiver

Keeps Claude Code plugins out of your context until they're needed.

Every installed plugin loads the descriptions of its skills, agents and commands at the start of each
session. With 28 plugins that comes to about 21,000 tokens before you've typed anything. Quiver
moves skill-based plugins into a **quiver** (a vault on disk). Only one small skill stays loaded, and
when a task needs a stashed skill it opens the quiver and loads the full skill.

![Quiver dashboard](assets/screenshot-light.png)

## Before and after

Measured on a real setup of 28 plugins (chars ÷ 4 of what Claude Code preloads):

| Setup | Loaded at every session start |
|---|---|
| Everything enabled | **21,451 tokens** |
| *Dev* profile (dev plugins active, 8 stashed) | **11,807 tokens** (45% saved) |
| *Minimal* profile (all 21 stashable plugins stashed) | **7,270 tokens** (66% saved) |

Checked with `/context` in the Claude desktop app on Windows (30 plugins from the app's catalog),
a new session before and after *Minimal*:

| `/context` line | Before | After |
|---|---|---|
| MCP server instructions | 9.2k | 4.8k |
| Custom agents | 3.8k (27) | 1.2k (13) |
| Skills | 9.9k | 8.6k |
| MCP tools loaded | 20.6k (365) | 19.7k (277) |
| MCP tools deferred | 240.6k | 146.3k |

About 9k tokens less at every session start. Skills barely move because Claude Code caps the skills
list: with 30 plugins it was full and truncated, so the space freed goes to fuller descriptions.
After that, asking for an SEO audit loaded `marketing/seo-audit` from the vault.

What remains in *Minimal* is the plugins that can't be lazy-loaded (hooks or local MCP servers,
4,488 of them from one plugin) plus the gatekeeper skill (about 250 tokens).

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

- **Stash** copies the whole plugin into the vault (`~/.claude/quiver/vault`), rewrites
  `${CLAUDE_PLUGIN_ROOT}` so scripts and references point at the copy, rebuilds both index levels and the
  gatekeeper's description, then **disables** the original plugin so its descriptions stop loading.
  Stashing again resyncs the copy.
- **Unstash** removes the copy and re-enables the plugin.
- **Enable / disable** go through Claude Code's own CLI (`claude plugin enable|disable <plugin>`), which
  records the choice under `enabledPlugins` in your settings file. Quiver backs up settings files to
  `~/.claude/quiver/backups/` before every apply.

### What can be stashed

| Plugin has | States offered |
|---|---|
| Skills, agents or commands only | Active · Stashed · Disabled |
| Remote MCP connectors (http) | Active · Stashed · Disabled, with an **MCP** label: its connectors don't load while stashed, its skills still work |
| Hooks | Active · Disabled (**hook** label): hooks must run at startup |
| Local MCP servers | Active · Disabled (**MCP** label): the server must start with the session |

## Install

You need Python 3 (Windows: `winget install Python.Python.3.12`).

**Claude desktop app:** Plug-ins › Add from a repository › `Kawuboo/quiver`, install **Quiver**, then quit
the app completely (tray icon › Quit) and reopen it.

**Claude Code CLI:**

```
claude plugin marketplace add Kawuboo/quiver
claude plugin install quiver@quiver
```

Restart Claude Code. To try it without installing: `claude --plugin-dir /path/to/quiver`.

**Updating:** the app doesn't refresh the marketplace on its own. Sync the `quiver` marketplace
(or `claude plugin marketplace update quiver`), remove and reinstall Quiver, then restart. The
dashboard footer shows the version that's running.

## Quick start

Plugins are loaded when a session starts, so Quiver works *between* sessions, not during one.
Set it up once, before you start working on a project:

1. Open any session and type **`/quiver`**. The dashboard opens in your browser.
2. Pick a profile (*Minimal* stashes everything that can be stashed) or set each plugin yourself,
   then **Review and apply**.
3. **Quit and reopen** Claude (in the desktop app, from the tray icon), then start a **new** session.
   Type `/context` before and after to see the difference.
4. Work as usual. Ask for something a stashed plugin does ("run an SEO audit of my site") and Quiver
   loads that skill from the vault on the spot.

Your choice is saved: every later session starts light. Come back to `/quiver` only to change it,
for example to make a plugin *Active* again when you need its connectors (stashed plugins bring back
their skills, not their MCP connectors), or after installing new plugins.

| State | At session start | When you need it |
|---|---|---|
| **Active** | loaded (costs tokens) | ready |
| **Stashed** | not loaded | Quiver loads the skill from the vault |
| **Disabled** | not loaded | not available until you make it Active |

## Use it

Type **`/quiver`**. Claude starts a small local server (Python standard library
only, `127.0.0.1`, random port, stops after 30 idle minutes) and opens the dashboard:

- a live gauge of tokens loaded at startup against everything enabled;
- profiles (*Current*, *All*, *Dev*, *Minimal* and your own saved ones) and search;
- one row per plugin with its icon (or a monogram), description, counts, token cost and state;
- **Review and apply** shows every change and the exact settings diff, asks for confirmation, applies,
  and reminds you to **restart Claude Code**.

Light, dark and system themes; keyboard accessible; works down to 360 px wide.

The first time a stashed skill is used, Claude Code asks permission to read the vault. Approve it, or add
`"Read(~/.claude/quiver/**)"` to `permissions.allow` in `~/.claude/settings.json` to skip the prompt.

### Command line

```
python3 scripts/scanner.py              # cost table of installed plugins (--json for data)
python3 scripts/stash.py stash marketing@synced
python3 scripts/stash.py unstash marketing
python3 scripts/stash.py resync         # re-copy every stashed plugin from its source
python3 scripts/serve.py                # the dashboard, in the foreground
```

The CLI stash commands only move files. Disable the original yourself with
`claude plugin disable <plugin>` (the dashboard does both).

On Windows use `python` or `py -3` in place of `python3`.

## Notes

- No `claude` command on PATH (Claude Code used only in the desktop app)? Quiver reads plugins from `~/.claude` and writes `enabledPlugins` in `~/.claude/settings.json` itself, exactly as `claude plugin enable|disable` does, after the same backup.
- Plugins installed from the Claude desktop app's catalog (kept in `%APPDATA%\Claude\rpm` on Windows, `~/Library/Application Support/Claude/rpm` on macOS) show up too, and can be stashed. The app keeps its own on/off switch in your account, so Quiver turns them off for Claude Code sessions with `"<name>@inline": false` in `~/.claude/settings.json`. The app's Plug-ins page may still show them as on.
- Costs use 4 characters per token. `claude plugin details <plugin>` uses a real tokenizer and reads
  about 15% higher; the ratios between plugins hold.
- The vault lives in `~/.claude/quiver` (or `$QUIVER_HOME`), so updating Quiver doesn't lose it.
  Updating a stashed plugin's source doesn't update the copy: run `stash.py resync`.
- Stashed agents run through a general-purpose subagent with the agent's instructions.

## Tests

```
python3 -m unittest discover -s tests
```

Fixture plugins cover a skills-only plugin, hooks, a local MCP server, remote MCP connectors and icons.
The tests check the scanner, the stash/unstash round trip, that every rewritten path exists, and that
plugins with hooks or local MCP are never offered *Stashed*.

## Credits

Typeface: [Mona Sans](https://github.com/github/mona-sans), SIL Open Font License 1.1
(`dashboard/fonts/OFL.txt`). Code: MIT, see `LICENSE`.
