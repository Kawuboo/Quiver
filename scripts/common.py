"""Shared helpers for Quiver: paths, frontmatter parsing, token estimates."""
import json
import os
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def claude_home():
    """Claude Code's config folder: $CLAUDE_CONFIG_DIR, else the one Quiver itself was installed into
    (<config>/plugins/cache/...; the desktop app may not use ~/.claude), else ~/.claude."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"])
    parts = PLUGIN_ROOT.parts
    for i in range(len(parts) - 2, 0, -1):
        if parts[i] == "plugins" and parts[i + 1] == "cache":
            return Path(*parts[:i])
    return Path.home() / ".claude"


def quiver_home():
    """Where the vault, profiles and backups live. Outside the plugin folder so plugin updates don't wipe it."""
    return Path(os.environ.get("QUIVER_HOME") or claude_home() / "quiver")


def gatekeeper_path():
    """The always-loaded skill whose description Quiver rewrites."""
    return Path(os.environ.get("QUIVER_GATEKEEPER") or PLUGIN_ROOT / "skills" / "quiver" / "SKILL.md")


def vault_dir():
    return quiver_home() / "vault"


def tokens(text):
    """Rough token estimate: 4 characters per token."""
    return (len(text) + 3) // 4


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


_FM = re.compile(r"\A---\s*\n(.*?)\n---\s*(\n|\Z)", re.S)


def frontmatter(text):
    """Parse the simple YAML frontmatter used by skills, agents and commands.

    shortcut: handles `key: value`, quoted values and `>`/`|` block scalars only;
    switch to PyYAML if plugins start using nested frontmatter we need to read.
    """
    m = _FM.match(text)
    if not m:
        return {}
    out, lines, i = {}, m.group(1).splitlines(), 0
    while i < len(lines):
        km = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", lines[i])
        i += 1
        if not km:
            continue
        key, val = km.group(1), km.group(2).strip()
        if val in (">", "|", ">-", "|-", ">+", "|+"):
            block = []
            while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            val = (" " if val.startswith(">") else "\n").join(b for b in block if b)
        elif len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        out[key] = val
    return out


def body_first_line(text):
    """First non-empty, non-heading line after the frontmatter (commands without a description)."""
    text = _FM.sub("", text, count=1)
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            return s[:200]
    return ""
