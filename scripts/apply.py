#!/usr/bin/env python3
"""Turn a set of desired plugin states into actions, preview them, and carry them out.

States: "active", "stashed", "disabled".
Enable/disable goes through Claude Code's own CLI (`claude plugin enable|disable <id>`),
which records the choice under `enabledPlugins` in the matching settings file.
Settings files are backed up before anything is written.
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scanner  # noqa: E402
import stash as stash_mod  # noqa: E402
from common import claude_home, quiver_home, read_json, write_json  # noqa: E402

STATES = ("active", "stashed", "disabled")


def current_state(p):
    if p.get("stashed"):
        return "stashed"
    return "active" if p.get("enabled", True) else "disabled"


def plan(plugins, desired):
    """Ordered list of {id, name, from, to, steps} for every plugin whose state changes."""
    by_id = {p["id"]: p for p in plugins}
    actions, errors = [], []
    for pid, to in desired.items():
        p = by_id.get(pid)
        if not p:
            errors.append(f"Unknown plugin {pid}.")
            continue
        if to not in STATES:
            errors.append(f"{p['name']}: unknown state {to!r}.")
            continue
        frm = current_state(p)
        if to == frm:
            continue
        if to == "stashed" and not p["stashable"]:
            errors.append(f"{p['name']} has {'hooks' if p['hooks'] else 'local MCP servers'} and can't be stashed.")
            continue
        steps = []
        if frm == "stashed":
            steps.append("unstash")
        if to == "stashed":
            steps.append("stash")
        want_enabled = to == "active"
        if want_enabled != p.get("enabled", True):
            steps.append("enable" if want_enabled else "disable")
        actions.append({"id": pid, "name": p["name"], "from": frm, "to": to, "steps": steps})
    return actions, errors


def settings_files(cwd=None):
    """Settings files `claude plugin enable/disable` may write to."""
    cwd = Path(cwd or Path.cwd())
    return [f for f in (claude_home() / "settings.json",
                        cwd / ".claude" / "settings.json",
                        cwd / ".claude" / "settings.local.json") if f.exists()]


def settings_diff(actions):
    """Predicted change to `enabledPlugins`, as diff-style lines."""
    lines = []
    for a in actions:
        if "disable" in a["steps"]:
            lines.append(f'+ "{a["id"]}": false')
        elif "enable" in a["steps"]:
            lines.append(f'- "{a["id"]}": false')
    return lines


def backup(cwd=None):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = quiver_home() / "backups" / stamp
    saved = []
    for f in settings_files(cwd):
        target = dest / (("user-" if f.parent == claude_home() else "project-") + f.name)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        saved.append(str(target))
    return str(dest), saved


def _settings_write(verb, pid):
    """What `claude plugin enable|disable` does at user scope, for machines without the CLI."""
    path = claude_home() / "settings.json"
    data = read_json(path, {}) if path.exists() else {}
    if not isinstance(data, dict):
        return False, f"{path} is not valid JSON; left untouched."
    plugins = data.setdefault("enabledPlugins", {})
    if verb == "disable":
        plugins[pid] = False
    else:
        plugins.pop(pid, None)
    write_json(path, data)
    return True, f"{verb}d {pid} in {path}"


def _cli(verb, pid):
    exe = scanner.claude_cli()
    if not exe:
        return _settings_write(verb, pid)
    r = subprocess.run([exe, "plugin", verb, pid, "--json"], capture_output=True, text=True, timeout=120)
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
        return out.get("outcome") == "ok", out.get("message", "")
    except (ValueError, IndexError):
        return r.returncode == 0, (r.stderr or r.stdout).strip()


def _remember_app_state(pid, step):
    """The desktop app doesn't expose a plugin's on/off state on disk, so remember what we asked for."""
    path = quiver_home() / "app_states.json"
    states = read_json(path, {}) or {}
    states[pid] = "disabled" if step == "disable" else "enabled"
    write_json(path, states)


def manual_steps(plugins, actions):
    """App-managed plugins the user must still switch on or off in the Claude app."""
    by_id = {p["id"]: p for p in plugins}
    return [{"name": by_id[a["id"]].get("label") or a["name"], "turn": "on" if "enable" in a["steps"] else "off"}
            for a in actions if by_id[a["id"]].get("managed") == "app" and {"enable", "disable"} & set(a["steps"])]


def apply(plugins, actions, cli=_cli):
    """Back up settings, then carry out the plan. Stops a plugin's steps at its first failure."""
    by_id = {p["id"]: p for p in plugins}
    folder, saved = backup()
    results = []
    for a in actions:
        p, ok, msgs = by_id[a["id"]], True, []
        for step in a["steps"]:
            try:
                if step in ("enable", "disable") and p.get("managed") == "app":
                    _remember_app_state(p["id"], step)
                    msgs.append(f"manual: turn {'on' if step == 'enable' else 'off'} {p.get('label') or p['name']} "
                                "in the Claude app, Settings > Plugins")
                    continue
                if step == "stash":
                    stash_mod.stash(p["path"], p["id"])
                elif step == "unstash":
                    stash_mod.unstash(p["name"])
                else:
                    good, msg = cli(step, p["id"])
                    if not good:
                        raise RuntimeError(msg or f"claude plugin {step} failed")
                msgs.append(f"{step} ok")
            except Exception as e:  # report and move on to the next plugin
                ok = False
                msgs.append(f"{step} failed: {e}")
                if step == "disable" and "stash" in a["steps"]:
                    stash_mod.unstash(p["name"])  # don't leave a plugin both loaded and stashed
                    msgs.append("rolled back stash")
                break
        results.append({**a, "ok": ok, "messages": msgs})
    return {"backup": folder if saved else None, "results": results, "manual": manual_steps(plugins, actions)}


def preview(plugins, desired):
    actions, errors = plan(plugins, desired)
    app = {p["id"] for p in plugins if p.get("managed") == "app"}
    return {"actions": actions, "errors": errors, "settings": [str(f) for f in settings_files()],
            "diff": settings_diff([a for a in actions if a["id"] not in app]),
            "manual": manual_steps(plugins, actions)}


if __name__ == "__main__":
    # python3 apply.py states.json   (a {"plugin@marketplace": "stashed", ...} file); prints the plan only
    plugins = scanner.scan_all()
    print(json.dumps(preview(plugins, read_json(sys.argv[1], {})), indent=2))
