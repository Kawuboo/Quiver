#!/usr/bin/env python3
"""Move plugins into the quiver (vault) and back.

    python3 stash.py stash <plugin-id|name|path>   # copy into the vault (re-run to resync)
    python3 stash.py unstash <name>                # remove from the vault
    python3 stash.py resync                        # re-copy every stashed plugin from its source
    python3 stash.py list

Stashing only copies files and rebuilds the indexes. Enabling or disabling the
original plugin is done by apply.py (or the dashboard) through `claude plugin`.
"""
import argparse
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scanner  # noqa: E402
from common import gatekeeper_path, read_json, tokens, vault_dir, write_json  # noqa: E402

META = ".quiver.json"
ROOT_VARS = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}|\$CLAUDE_PLUGIN_ROOT\b|%CLAUDE_PLUGIN_ROOT%")
TEXT_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".sh", ".py", ".js", ".mjs", ".cjs", ".ts",
            ".html", ".css", ".cmd", ".bat", ".ps1", ".xml", ".csv", ""}
SKIP = shutil.ignore_patterns(".git", ".in_use", "node_modules", "__pycache__", ".DS_Store")
DESC_LIMIT = 1024  # Claude Code's cap on a skill description


def _rewrite_paths(dest):
    """Point ${CLAUDE_PLUGIN_ROOT} at the plugin's copy in the vault. Returns the rewritten files."""
    target = dest.resolve().as_posix()
    changed = []
    for f in dest.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in TEXT_EXT or f.name == META:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        new = ROOT_VARS.sub(target, text)
        if new != text:
            f.write_text(new, encoding="utf-8")
            changed.append(f)
    return changed


def _index(info):
    lines = [f"# {info['name']}", "", info["description"] or "", "",
             "Read the file for the item that matches the task, then follow it exactly as if it were loaded natively.",
             "Paths are relative to this folder.", ""]
    for title, key in (("Skills", "skills"), ("Agents", "agents"), ("Commands", "commands")):
        if info[key]:
            lines += [f"## {title}", ""]
            lines += [f"- **{c['name']}** ({c['path']}): {c['description']}" for c in info[key]]
            lines.append("")
    if info["mcp"]:
        lines += ["## Connectors", "",
                  "This plugin's MCP connectors (" + ", ".join(info["mcp"]) + ") are not loaded while it is stashed. "
                  "If a step needs one, tell the user to set the plugin to Active in /quiver.", ""]
    return "\n".join(lines)


def resolve(target):
    """A plugin id, name or folder -> (path, id)."""
    p = Path(target).expanduser()
    if (p / ".claude-plugin" / "plugin.json").exists():
        return p, None
    for inst in scanner.installed():
        if target in (inst["id"], inst["id"].split("@")[0]):
            return Path(inst["installPath"]), inst["id"]
    raise SystemExit(f"No installed plugin or plugin folder matches {target!r}.")


def stash(source, plugin_id=None, force=False):
    source = Path(source)
    info = scanner.scan_plugin(source, plugin_id)
    if not info["stashable"] and not force:
        why = "hooks" if info["hooks"] else "local MCP servers" if info["mcp_local"] else "nothing to load"
        raise ValueError(f"{info['name']} can't be stashed: it has {why}. Use Active or Disabled instead.")
    dest = vault_dir() / info["name"]
    if dest.exists():  # re-stash = resync from the source
        shutil.rmtree(dest)
    shutil.copytree(source, dest, ignore=SKIP)
    _rewrite_paths(dest)
    copy = scanner.scan_plugin(dest, info["id"])  # paths now point inside the vault
    (dest / "INDEX.md").write_text(_index(copy), encoding="utf-8")
    write_json(dest / META, {"id": info["id"], "source": str(source.resolve()), "stashed_at": int(time.time()),
                             "cost": info["cost"], "mcp": info["mcp"]})
    regenerate()
    return dest


def unstash(name):
    dest = vault_dir() / name
    if not dest.is_dir():
        raise ValueError(f"{name} is not in the quiver.")
    shutil.rmtree(dest)
    regenerate()


def stashed():
    """[(name, meta, scan)] for every plugin in the vault."""
    if not vault_dir().exists():
        return []
    out = []
    for d in sorted(vault_dir().iterdir()):
        if d.is_dir() and (d / META).exists():
            meta = read_json(d / META, {})
            out.append((d.name, meta, scanner.scan_plugin(d, meta.get("id"))))
    return out


def _domains(items):
    parts = []
    for name, _, info in items:
        words = ", ".join(c["name"].replace("-", " ") for c in (info["skills"] + info["agents"] + info["commands"])[:6])
        parts.append(f"{name} ({words})" if words else name)
    return parts


def gatekeeper_description(items):
    if not items:
        return ("The quiver is empty. Plugins stashed with /quiver will be listed here so they can be "
                "loaded on demand.")
    head = "Opens the quiver of stashed plugins and loads the one the task needs. Use for: "
    tail = ". Check the quiver before saying a capability is unavailable."
    domains, desc = _domains(items), ""
    for n in range(len(domains), 0, -1):  # drop the detail of the last domains until it fits
        listed = domains[:n] + [d.split(" (")[0] for d in domains[n:]]
        desc = head + "; ".join(listed) + tail
        if len(desc) <= DESC_LIMIT:
            return desc
    return desc[:DESC_LIMIT - 1] + "."


SKILL_TEMPLATE = """---
name: quiver
description: {description}
---

# Quiver

Some plugins are stashed in the quiver instead of loading at startup. Their skills,
agents and commands still work: load them on demand from the vault.

Vault: `{vault}`

## How to use it

1. Read `{vault}/CATALOG.md` (one line per stashed plugin) and pick the plugin that fits the task.
2. Read that plugin's `INDEX.md`. It lists every skill, agent and command with its description.
3. Read the matching file (for a skill, its `SKILL.md`) and follow it exactly as if it were loaded natively.
   Relative links inside it resolve from that file's folder.
4. For a stashed agent, run its file's instructions through a general-purpose subagent.
5. Tell the user in one short line which stashed item you loaded, for example "Loaded marketing/seo-audit from the quiver."

If nothing in the catalog fits, carry on normally. If a step needs a connector (MCP server) of a
stashed plugin, say so and suggest setting that plugin to Active with `/quiver`.
"""


def regenerate():
    """Rebuild CATALOG.md and the gatekeeper skill from what is in the vault."""
    items = stashed()
    vault = vault_dir()
    vault.mkdir(parents=True, exist_ok=True)
    lines = ["# Quiver catalog", "", "One line per stashed plugin. Open `<plugin>/INDEX.md` for its contents.", ""]
    for name, _, info in items:
        counts = ", ".join(f"{len(info[k])} {k}" for k in ("skills", "agents", "commands") if info[k])
        lines.append(f"- **{name}** ({counts}): {info['description']} → `{name}/INDEX.md`")
    (vault / "CATALOG.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    desc = gatekeeper_description(items).replace("\n", " ")
    gate = gatekeeper_path()
    gate.parent.mkdir(parents=True, exist_ok=True)
    gate.write_text(SKILL_TEMPLATE.format(description=desc, vault=vault.resolve().as_posix()),
                          encoding="utf-8")
    return tokens(f"- quiver:quiver: {desc}\n")


def gatekeeper_cost():
    return tokens(f"- quiver:quiver: {gatekeeper_description(stashed())}\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stash")
    s.add_argument("plugin")
    u = sub.add_parser("unstash")
    u.add_argument("name")
    sub.add_parser("resync")
    sub.add_parser("list")
    a = ap.parse_args()
    try:
        if a.cmd == "stash":
            path, pid = resolve(a.plugin)
            print(f"Stashed {stash(path, pid).name}.")
        elif a.cmd == "unstash":
            unstash(a.name)
            print(f"Unstashed {a.name}.")
        elif a.cmd == "resync":
            for name, meta, _ in stashed():
                src = Path(meta.get("source", ""))
                if (src / ".claude-plugin" / "plugin.json").exists():
                    stash(src, meta.get("id"))
                    print(f"Resynced {name}.")
                else:
                    print(f"Skipped {name}: its source folder is gone.")
            regenerate()
        else:
            for name, meta, info in stashed():
                print(f"{name:<32} {meta.get('cost', info['cost']):>6} tokens saved")
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
