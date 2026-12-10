#!/usr/bin/env python3
"""Measure what each installed plugin costs in context at session start.

For every plugin: skills, agents and commands (with their descriptions), the
permanent token cost (chars / 4 of what Claude Code preloads), hooks, MCP
servers and an icon file if the plugin ships one.

    python3 scanner.py            # table of installed plugins
    python3 scanner.py --json     # machine-readable
    python3 scanner.py --dir DIR  # scan every plugin folder inside DIR instead
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import body_first_line, claude_home, frontmatter, read_json, tokens, vault_dir  # noqa: E402

ICON_EXT = (".svg", ".png", ".webp", ".jpg", ".jpeg", ".ico", ".gif")
ICON_FILES = ["icon", "logo", "assets/icon", "assets/logo", ".claude-plugin/icon", ".claude-plugin/logo",
              "images/icon", "images/logo", "static/icon", "static/logo"]
ICON_KEYS = ("icon", "logo", "iconPath", "logoPath")


def _paths(value):
    if not value:
        return []
    return [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)]


def _inside(root, rel):
    """Resolve a manifest-relative path, refusing anything that escapes the plugin folder."""
    try:
        p = (root / rel).resolve()
        p.relative_to(root.resolve())
        return p
    except (ValueError, OSError):
        return None


def _component_files(root, manifest, key, pattern):
    """Default folder plus any extra paths the manifest declares for this component type."""
    files, sources = [], [root / key] + [_inside(root, p) for p in _paths(manifest.get(key))]
    for src in sources:
        if not src or not src.exists():
            continue
        if src.is_file():
            files.append(src)
        else:
            files.extend(sorted(src.glob(pattern)))
    seen, out = set(), []
    for f in files:
        if f.resolve() not in seen:
            seen.add(f.resolve())
            out.append(f)
    return out


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _servers(data):
    if not isinstance(data, dict):
        return {}
    inner = data.get("mcpServers", data)
    return {k: v for k, v in inner.items() if isinstance(v, dict)} if isinstance(inner, dict) else {}


def mcp_servers(root, manifest):
    """{name: 'remote'|'local'} for every MCP server the plugin starts."""
    found = _servers(read_json(root / ".mcp.json", {}))
    decl = manifest.get("mcpServers")
    if isinstance(decl, dict):
        found.update(_servers(decl))
    for rel in _paths(decl):
        p = _inside(root, rel)
        if p:
            found.update(_servers(read_json(p, {})))
    return {n: ("remote" if (s.get("url") or s.get("type") in ("http", "sse", "ws")) else "local")
            for n, s in found.items()}


def has_hooks(root, manifest):
    if manifest.get("hooks"):
        return True
    data = read_json(root / "hooks" / "hooks.json")
    if isinstance(data, dict):
        return bool(data.get("hooks", data))
    return (root / "hooks").is_dir() and any((root / "hooks").iterdir())


def find_icon(root, manifest, name):
    """A local image the plugin ships as its icon, or None. Remote URLs are ignored: the dashboard works offline."""
    candidates = [manifest.get(k) for k in ICON_KEYS]
    market = read_json(root / ".claude-plugin" / "marketplace.json", {})
    for entry in (market.get("plugins") or []) if isinstance(market, dict) else []:
        if isinstance(entry, dict) and entry.get("name") == name:
            candidates += [entry.get(k) for k in ICON_KEYS]
    for c in candidates:
        if isinstance(c, str) and not c.startswith(("http:", "https:", "data:")):
            p = _inside(root, c)
            if p and p.is_file() and p.suffix.lower() in ICON_EXT:
                return p
    for stem in ICON_FILES:
        for ext in ICON_EXT:
            p = root / (stem + ext)
            if p.is_file():
                return p
    return None


def scan_plugin(root, plugin_id=None, enabled=True, scope=None):
    root = Path(root)
    manifest = read_json(root / ".claude-plugin" / "plugin.json", {}) or {}
    name = manifest.get("name") or root.name
    skills, agents, commands = [], [], []
    for f in _component_files(root, manifest, "skills", "*/SKILL.md"):
        fm = frontmatter(_read(f))
        skills.append({"name": fm.get("name") or f.parent.name, "description": fm.get("description", ""),
                       "path": f.relative_to(root).as_posix() if f.is_relative_to(root) else str(f)})
    for key, bucket in (("agents", agents), ("commands", commands)):
        for f in _component_files(root, manifest, key, "**/*.md"):
            text = _read(f)
            fm = frontmatter(text)
            bucket.append({"name": fm.get("name") or f.stem,
                           "description": fm.get("description") or body_first_line(text),
                           "path": f.relative_to(root).as_posix() if f.is_relative_to(root) else str(f)})
    # What Claude Code preloads: one "plugin:item: description" line per skill, agent and command.
    listing = "".join(f"- {name}:{c['name']}: {c['description']}\n" for c in skills + agents + commands)
    servers = mcp_servers(root, manifest)
    hooks = has_hooks(root, manifest)
    local_mcp = any(v == "local" for v in servers.values())
    icon = find_icon(root, manifest, name)
    return {
        "id": plugin_id or name,
        "name": name,
        "description": manifest.get("description", ""),
        "version": manifest.get("version", ""),
        "path": str(root),
        "scope": scope,
        "enabled": enabled,
        "skills": skills,
        "agents": agents,
        "commands": commands,
        "cost": tokens(listing),
        "hooks": hooks,
        "mcp": sorted(servers),
        "mcp_local": local_mcp,
        "icon": str(icon) if icon else None,
        # Hooks and local MCP servers must run at startup: such plugins can never be lazy-loaded.
        # Remote-only MCP plugins can be stashed; their connectors simply don't load while stashed.
        "stashable": not hooks and not local_mcp and bool(skills or agents or commands),
    }


def claude_cli():
    """The `claude` executable, or None (e.g. Claude Code used only through the desktop app)."""
    exe = shutil.which("claude")
    if exe:
        return exe
    for p in (Path.home() / ".local" / "bin" / "claude.exe", Path.home() / ".local" / "bin" / "claude"):
        if p.is_file():
            return str(p)
    return None


def _from_disk():
    """Installed plugins read from ~/.claude when the CLI isn't available."""
    base = claude_home()
    enabled = (read_json(base / "settings.json", {}) or {}).get("enabledPlugins", {}) or {}
    out = []
    data = read_json(base / "plugins" / "installed_plugins.json", {}) or {}
    for pid, entries in (data.get("plugins") or {}).items():
        for e in entries if isinstance(entries, list) else [entries]:
            if isinstance(e, dict) and e.get("installPath"):
                out.append({"id": pid, "scope": e.get("scope"), "installPath": e["installPath"],
                            "enabled": enabled.get(pid, True) is not False})
                break
    # Plugins synced from claude.ai live under plugins/synced/<org>/<plugin>/ and are named <name>@synced.
    for manifest in sorted((base / "plugins" / "synced").glob("*/*/.claude-plugin/plugin.json")):
        name = (read_json(manifest, {}) or {}).get("name")
        pid = f"{name}@synced"
        if name and not any(p["id"] == pid for p in out):
            out.append({"id": pid, "scope": "synced", "installPath": str(manifest.parent.parent),
                        "enabled": enabled.get(pid, True) is not False})
    return out


def app_dirs():
    """Where the Claude desktop app keeps plugins installed from its catalog."""
    roots = [Path(os.environ["APPDATA"]) / "Claude"] if os.environ.get("APPDATA") else []
    roots += [Path.home() / "Library" / "Application Support" / "Claude", Path.home() / ".config" / "Claude"]
    return [r / "rpm" for r in roots]


def _from_app():
    """Catalog plugins of the desktop app: rpm/<account>/<org>/manifest.json lists plugin_<id> folders.

    The app keeps its own on/off switch in the user's account; `"<name>@inline": false` in
    ~/.claude/settings.json makes Claude Code skip the plugin anyway (checked on Windows, app 18.5).
    """
    out, flags = [], (read_json(claude_home() / "settings.json", {}) or {}).get("enabledPlugins") or {}
    for root in app_dirs():
        for folder in sorted(root.glob("*/*/plugin_*")):
            # manifest ids may or may not carry the plugin_ prefix of the folder name
            names = {str(e.get("id", "")).removeprefix("plugin_"): e.get("displayName")
                     for e in (read_json(folder.parent / "manifest.json", {}) or {}).get("plugins") or []}
            label = names.get(folder.name.removeprefix("plugin_"))
            name = ((read_json(folder / ".claude-plugin" / "plugin.json", {}) or {}).get("name")
                    or (label or folder.name).lower().replace(" ", "-"))
            pid = f"{name}@inline"  # the id Claude Code gives plugins the app hands to a session
            out.append({"id": pid, "scope": "app", "installPath": str(folder), "managed": "app",
                        "label": label or name,
                        "enabled": flags.get(pid) is not False})
    return out


def installed():
    """Installed plugins: Claude Code's (CLI, else ~/.claude on disk) plus the desktop app's catalog plugins."""
    exe, found = claude_cli(), None
    if exe:
        out = subprocess.run([exe, "plugin", "list", "--json"], capture_output=True, text=True, timeout=60)
        if out.returncode == 0:
            found = [p for p in json.loads(out.stdout) if p.get("installPath")]
    found = _from_disk() if found is None else found
    names = {p["id"].split("@")[0] for p in found}
    return found + [p for p in _from_app() if p["id"].split("@")[0] not in names]


def searched():
    """Folders Quiver looks in, with how many plugins each holds: shown when nothing is found."""
    home = claude_home() / "plugins"
    out = [(home / "installed_plugins.json", len((read_json(home / "installed_plugins.json", {}) or {}).get("plugins") or {})),
           (home / "synced", len(list(home.glob("synced/*/*"))))]
    return [{"path": str(p), "found": n} for p, n in out] + [
        {"path": str(r), "found": len(list(r.glob("*/*/plugin_*")))} for r in app_dirs()]


def scan_all(plugin_dir=None):
    if plugin_dir:
        roots = [p for p in sorted(Path(plugin_dir).iterdir()) if (p / ".claude-plugin" / "plugin.json").exists()]
        plugins = [scan_plugin(r) for r in roots]
    else:
        plugins = [scan_plugin(p["installPath"], p["id"], p.get("enabled", True), p.get("scope"))
                   | {"managed": p.get("managed"), "label": p.get("label")} for p in installed()]
    stashed = {d.name for d in vault_dir().iterdir() if d.is_dir()} if vault_dir().exists() else set()
    for p in plugins:
        p["stashed"] = p["name"] in stashed
    return [p for p in plugins if p["name"] != "quiver"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dir", help="scan plugin folders inside this directory instead of installed plugins")
    a = ap.parse_args()
    plugins = scan_all(a.dir)
    if a.json:
        print(json.dumps(plugins, indent=2))
        return
    plugins.sort(key=lambda p: -p["cost"])
    for p in plugins:
        flags = " ".join(f for f, on in (("hook", p["hooks"]), ("MCP", p["mcp"]), ("stashed", p["stashed"])) if on)
        print(f"{p['cost']:>6}  {p['name']:<32} {len(p['skills']):>3} skills {len(p['agents']):>2} agents  {flags}")
    print(f"{sum(p['cost'] for p in plugins):>6}  total")


if __name__ == "__main__":
    main()
