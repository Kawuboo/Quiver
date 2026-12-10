#!/usr/bin/env python3
"""Serve the Quiver dashboard on 127.0.0.1 at a random port and open it in the browser.

    python3 serve.py               # run in the foreground (Ctrl+C to stop)
    python3 serve.py --background  # start detached, print the URL, return at once

The server stops by itself after 30 minutes without requests. Every API call must carry
the session token from the URL, so other local pages can't drive it.
"""
import argparse
import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apply as apply_mod  # noqa: E402
import scanner  # noqa: E402
import stash as stash_mod  # noqa: E402
from common import PLUGIN_ROOT, quiver_home, read_json, write_json  # noqa: E402

STATIC = PLUGIN_ROOT / "dashboard"
IDLE_SECONDS = 30 * 60


class State:
    def __init__(self, plugin_dir=None):
        self.plugin_dir = plugin_dir
        self.token = secrets.token_urlsafe(18)
        self.lock = threading.Lock()
        self.last = time.time()
        self.plugins = []

    def scan(self):
        self.plugins = scanner.scan_all(self.plugin_dir)
        return self.plugins


def payload(state):
    plugins = state.scan()
    gate = stash_mod.gatekeeper_cost()
    view = [{k: v for k, v in p.items() if k not in ("path", "icon")} | {
        "state": apply_mod.current_state(p), "has_icon": bool(p["icon"]),
        "skills": len(p["skills"]), "agents": len(p["agents"]), "commands": len(p["commands"]),
    } for p in plugins]
    return {"plugins": view, "gatekeeper_cost": max(gate, 60),
            "profiles": read_json(quiver_home() / "profiles.json", {}),
            "searched": [] if view else scanner.searched(),
            "version": read_json(PLUGIN_ROOT / ".claude-plugin" / "plugin.json", {}).get("version"),
            "root": str(PLUGIN_ROOT)}


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self):
            return secrets.compare_digest(self.headers.get("X-Quiver-Token", ""), state.token)

        def do_GET(self):
            state.last = time.time()
            url = urlparse(self.path)
            if url.path.startswith("/api/"):
                if not self._authorized():
                    return self._send(403, {"error": "bad token"})
                if url.path == "/api/state":
                    with state.lock:
                        return self._send(200, payload(state))
                return self._send(404, {"error": "not found"})
            if url.path == "/icon":
                pid = parse_qs(url.query).get("id", [""])[0]
                p = next((p for p in state.plugins if p["id"] == pid and p["icon"]), None)
                if not p:
                    return self._send(404, b"", "text/plain")
                ctype = mimetypes.guess_type(p["icon"])[0] or "application/octet-stream"
                return self._send(200, Path(p["icon"]).read_bytes(), ctype)
            rel = "index.html" if url.path in ("/", "") else url.path.lstrip("/")
            f = (STATIC / rel).resolve()
            if not f.is_relative_to(STATIC.resolve()) or not f.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if f.suffix == ".woff2":
                ctype = "font/woff2"
            return self._send(200, f.read_bytes(), ctype)

        def do_POST(self):
            state.last = time.time()
            if not self._authorized():
                return self._send(403, {"error": "bad token"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
            except ValueError:
                return self._send(400, {"error": "invalid JSON"})
            path = urlparse(self.path).path
            with state.lock:
                if path == "/api/preview":
                    return self._send(200, apply_mod.preview(state.scan(), body.get("states", {})))
                if path == "/api/apply":
                    plugins = state.scan()
                    actions, errors = apply_mod.plan(plugins, body.get("states", {}))
                    if errors:
                        return self._send(400, {"errors": errors})
                    return self._send(200, apply_mod.apply(plugins, actions))
                if path == "/api/profiles":
                    profiles = read_json(quiver_home() / "profiles.json", {})
                    name = str(body.get("name", "")).strip()[:40]
                    if not name:
                        return self._send(400, {"error": "name required"})
                    if body.get("delete"):
                        profiles.pop(name, None)
                    else:
                        profiles[name] = {k: v for k, v in body.get("states", {}).items()
                                          if v in apply_mod.STATES}
                    write_json(quiver_home() / "profiles.json", profiles)
                    return self._send(200, {"profiles": profiles})
            return self._send(404, {"error": "not found"})

    return Handler


def run(plugin_dir=None, open_browser=True, announce=print):
    state = State(plugin_dir)
    state.scan()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    url = f"http://127.0.0.1:{server.server_address[1]}/#t={state.token}"

    def reaper():
        while time.time() - state.last < IDLE_SECONDS:
            time.sleep(30)
        server.shutdown()

    threading.Thread(target=reaper, daemon=True).start()
    announce(url)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return url


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--background", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--dir", help="show plugin folders inside this directory instead of installed plugins")
    a = ap.parse_args()
    if a.background:
        args = [sys.executable, __file__] + (["--no-browser"] if a.no_browser else []) + (["--dir", a.dir] if a.dir else [])
        kw = {"creationflags": 0x00000008 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
        child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                 text=True, **kw)
        print(f"Quiver dashboard: {child.stdout.readline().strip()}")
        print("It stops by itself after 30 idle minutes.")
        return

    def announce(url):
        print(url, flush=True)
        sys.stdout = open(os.devnull, "w")  # the parent stops reading after the URL

    run(a.dir, not a.no_browser, announce)


if __name__ == "__main__":
    main()
