"""Run with: python3 -m unittest discover -s tests"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
sys.path.insert(0, str(HERE.parent / "scripts"))

import apply as apply_mod  # noqa: E402
import scanner  # noqa: E402
import stash  # noqa: E402


class Sandbox(unittest.TestCase):
    """Each test gets its own QUIVER_HOME and gatekeeper file."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["QUIVER_HOME"] = str(self.tmp / "home")
        os.environ["QUIVER_GATEKEEPER"] = str(self.tmp / "skills" / "quiver" / "SKILL.md")
        self.plugins = shutil.copytree(FIX, self.tmp / "plugins")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.pop("QUIVER_HOME", None)
        os.environ.pop("QUIVER_GATEKEEPER", None)

    def scan(self, name):
        return scanner.scan_plugin(self.plugins / name)


class ScannerTests(Sandbox):
    def test_skills_only(self):
        p = self.scan("skilly")
        self.assertEqual([s["name"] for s in p["skills"]], ["outline", "polish"])
        self.assertEqual([a["name"] for a in p["agents"]], ["editor"])
        self.assertEqual([c["name"] for c in p["commands"]], ["wordcount"])
        self.assertEqual(p["commands"][0]["description"], "Count words in the current file.")
        self.assertFalse(p["hooks"])
        self.assertEqual(p["mcp"], [])
        self.assertTrue(p["stashable"])
        self.assertIsNone(p["icon"])

    def test_cost_is_chars_over_four(self):
        p = self.scan("skilly")
        listing = "".join(f"- skilly:{c['name']}: {c['description']}\n" for c in p["skills"] + p["agents"] + p["commands"])
        self.assertEqual(p["cost"], (len(listing) + 3) // 4)

    def test_hooks(self):
        p = self.scan("hooky")
        self.assertTrue(p["hooks"])
        self.assertFalse(p["stashable"])

    def test_hooks_declared_in_manifest(self):
        m = self.plugins / "skilly" / ".claude-plugin" / "plugin.json"
        data = json.loads(m.read_text())
        data["hooks"] = "./extra-hooks.json"
        m.write_text(json.dumps(data))
        self.assertTrue(self.scan("skilly")["hooks"])

    def test_local_mcp(self):
        p = self.scan("localmcp")
        self.assertEqual(p["mcp"], ["db"])
        self.assertTrue(p["mcp_local"])
        self.assertFalse(p["stashable"])

    def test_remote_mcp_in_manifest(self):
        p = self.scan("remotemcp")
        self.assertEqual(p["mcp"], ["crm"])
        self.assertFalse(p["mcp_local"])
        self.assertTrue(p["stashable"])

    def test_icon_from_manifest(self):
        self.assertEqual(Path(self.scan("iconic")["icon"]).name, "brand.svg")

    def test_icon_from_common_file(self):
        self.assertEqual(Path(self.scan("logofile")["icon"]).name, "logo.svg")

    def test_icon_outside_plugin_is_ignored(self):
        m = self.plugins / "iconic" / ".claude-plugin" / "plugin.json"
        data = json.loads(m.read_text())
        data["icon"] = "../logofile/logo.svg"
        m.write_text(json.dumps(data))
        self.assertIsNone(self.scan("iconic")["icon"])

    def test_scan_dir(self):
        names = {p["name"] for p in scanner.scan_all(self.plugins)}
        self.assertEqual(names, {"skilly", "hooky", "localmcp", "remotemcp", "iconic", "logofile"})


class StashTests(Sandbox):
    def test_round_trip(self):
        dest = stash.stash(self.plugins / "skilly", "skilly@fixtures")
        self.assertTrue((dest / "skills" / "outline" / "SKILL.md").exists())
        self.assertTrue((dest / "INDEX.md").exists())
        catalog = (stash.vault_dir() / "CATALOG.md").read_text()
        self.assertIn("**skilly**", catalog)
        self.assertIn("skilly/INDEX.md", catalog)
        gate = Path(os.environ["QUIVER_GATEKEEPER"]).read_text()
        self.assertIn("skilly", gate.split("---")[1])  # named in the description
        self.assertTrue(scanner.scan_all(self.plugins)[[p["name"] for p in scanner.scan_all(self.plugins)].index("skilly")]["stashed"])

        stash.unstash("skilly")
        self.assertFalse(dest.exists())
        self.assertNotIn("skilly", (stash.vault_dir() / "CATALOG.md").read_text())
        self.assertIn("Nothing is stashed yet", Path(os.environ["QUIVER_GATEKEEPER"]).read_text())
        # the source plugin is untouched
        self.assertIn("${CLAUDE_PLUGIN_ROOT}", (self.plugins / "skilly/skills/outline/SKILL.md").read_text())

    def test_every_rewritten_path_exists(self):
        dest = stash.stash(self.plugins / "skilly")
        root = dest.resolve().as_posix()
        found = []
        for f in dest.rglob("*"):
            if f.is_file() and f.suffix in (".md", ".json", ".sh"):
                text = f.read_text()
                self.assertNotIn("CLAUDE_PLUGIN_ROOT", text, f)
                found += re.findall(re.escape(root) + r"[\w./-]*", text)
        self.assertGreaterEqual(len(found), 3)
        for path in found:
            self.assertTrue(Path(path.rstrip(".")).exists(), path)

    def test_index_paths_exist(self):
        dest = stash.stash(self.plugins / "skilly")
        for rel in re.findall(r"\(([\w./-]+\.md)\)", (dest / "INDEX.md").read_text()):
            self.assertTrue((dest / rel).exists(), rel)

    def test_restash_resyncs(self):
        stash.stash(self.plugins / "skilly")
        skill = self.plugins / "skilly/skills/polish/SKILL.md"
        skill.write_text(skill.read_text().replace("Polish prose", "Tighten prose"))
        (self.plugins / "skilly/skills/polish/extra.md").write_text("new")
        dest = stash.stash(self.plugins / "skilly")
        self.assertIn("Tighten prose", (dest / "skills/polish/SKILL.md").read_text())
        self.assertTrue((dest / "skills/polish/extra.md").exists())
        self.assertIn("Tighten prose", (dest / "INDEX.md").read_text())

    def test_hook_and_local_mcp_refused(self):
        for name in ("hooky", "localmcp"):
            with self.assertRaises(ValueError):
                stash.stash(self.plugins / name)
        self.assertFalse((stash.vault_dir() / "hooky").exists())

    def test_remote_mcp_index_warns_about_connectors(self):
        dest = stash.stash(self.plugins / "remotemcp")
        self.assertIn("crm", (dest / "INDEX.md").read_text())

    def test_gatekeeper_description_fits(self):
        for name in ("skilly", "remotemcp", "iconic", "logofile"):
            stash.stash(self.plugins / name)
        items = stash.stashed()
        items = items * 40  # simulate a crowded quiver
        self.assertLessEqual(len(stash.gatekeeper_description(items)), stash.DESC_LIMIT)


class ApplyTests(Sandbox):
    def plugins_view(self):
        ps = scanner.scan_all(self.plugins)
        for p in ps:
            p["id"] = p["name"] + "@fixtures"
        return ps

    def test_hook_and_mcp_never_offer_stashed(self):
        ps = self.plugins_view()
        actions, errors = apply_mod.plan(ps, {"hooky@fixtures": "stashed", "localmcp@fixtures": "stashed"})
        self.assertEqual(actions, [])
        self.assertEqual(len(errors), 2)
        offered = {p["name"]: p["stashable"] for p in ps}
        self.assertFalse(offered["hooky"])
        self.assertFalse(offered["localmcp"])

    def test_plan_steps(self):
        ps = self.plugins_view()
        actions, errors = apply_mod.plan(ps, {"skilly@fixtures": "stashed", "iconic@fixtures": "disabled",
                                               "logofile@fixtures": "active"})
        self.assertEqual(errors, [])
        steps = {a["name"]: a["steps"] for a in actions}
        self.assertEqual(steps, {"skilly": ["stash", "disable"], "iconic": ["disable"]})
        self.assertEqual(apply_mod.settings_diff(actions), ['+ "skilly@fixtures": false', '+ "iconic@fixtures": false'])

    def test_apply_and_back(self):
        calls = []
        cli = lambda verb, pid: (calls.append((verb, pid)) or (True, "ok"))
        ps = self.plugins_view()
        actions, _ = apply_mod.plan(ps, {"skilly@fixtures": "stashed"})
        res = apply_mod.apply(ps, actions, cli=cli)
        self.assertTrue(res["results"][0]["ok"])
        self.assertEqual(calls, [("disable", "skilly@fixtures")])
        self.assertTrue((stash.vault_dir() / "skilly").exists())

        ps = self.plugins_view()
        for p in ps:
            p["enabled"] = p["name"] != "skilly"
        self.assertEqual(apply_mod.current_state(next(p for p in ps if p["name"] == "skilly")), "stashed")
        actions, _ = apply_mod.plan(ps, {"skilly@fixtures": "active"})
        self.assertEqual(actions[0]["steps"], ["unstash", "enable"])
        apply_mod.apply(ps, actions, cli=cli)
        self.assertFalse((stash.vault_dir() / "skilly").exists())

    def test_failed_disable_rolls_back_stash(self):
        ps = self.plugins_view()
        actions, _ = apply_mod.plan(ps, {"skilly@fixtures": "stashed"})
        res = apply_mod.apply(ps, actions, cli=lambda v, p: (False, "nope"))
        self.assertFalse(res["results"][0]["ok"])
        self.assertFalse((stash.vault_dir() / "skilly").exists())

    def test_backup_copies_settings(self):
        home = self.tmp / "userhome"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text('{"enabledPlugins":{}}')
        old = os.environ.get("HOME")
        os.environ["HOME"] = str(home)
        try:
            folder, saved = apply_mod.backup(cwd=self.tmp)
        finally:
            if old is not None:
                os.environ["HOME"] = old
        self.assertEqual(len(saved), 1)
        self.assertEqual(Path(saved[0]).read_text(), '{"enabledPlugins":{}}')


class NoCliTests(Sandbox):
    """Machines where Claude Code runs only inside the desktop app have no `claude` on PATH."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "userhome"
        self.old = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)
        plugins = self.home / ".claude" / "plugins"
        synced = plugins / "synced" / "org" / "abc"
        shutil.copytree(self.plugins / "skilly", synced)
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
            "iconic@market": [{"scope": "user", "installPath": str(self.plugins / "iconic")}]}}))
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {"iconic@market": False}}))

    def tearDown(self):
        os.environ["HOME"] = self.old
        super().tearDown()

    def test_lists_installed_and_synced_from_disk(self):
        found = {p["id"]: p["enabled"] for p in scanner._from_disk()}
        self.assertEqual(found, {"iconic@market": False, "skilly@synced": True})

    def test_settings_write_matches_cli(self):
        settings = self.home / ".claude" / "settings.json"
        ok, _ = apply_mod._settings_write("disable", "skilly@synced")
        self.assertTrue(ok)
        self.assertEqual(json.loads(settings.read_text())["enabledPlugins"],
                         {"iconic@market": False, "skilly@synced": False})
        apply_mod._settings_write("enable", "iconic@market")
        self.assertEqual(json.loads(settings.read_text())["enabledPlugins"], {"skilly@synced": False})


    def test_desktop_app_plugins(self):
        """The desktop app keeps catalog plugins in APPDATA/Claude/rpm with no on/off flag on disk."""
        org = self.tmp / "appdata" / "Claude" / "rpm" / "acct" / "org"
        shutil.copytree(self.plugins / "skilly", org / "plugin_01x")
        (org / "manifest.json").write_text(json.dumps({"plugins": [
            {"id": "01x", "displayName": "Skilly"}, {"id": "gone"}]}))
        os.environ["APPDATA"] = str(self.tmp / "appdata")
        try:
            app = scanner._from_app()
            self.assertEqual([(p["id"], p["label"], p["enabled"]) for p in app], [("skilly@app", "Skilly", True)])
            plugins = [scanner.scan_plugin(app[0]["installPath"], "skilly@app") | {"managed": "app", "label": "Skilly"}]
            calls = []
            res = apply_mod.apply(plugins, apply_mod.plan(plugins, {"skilly@app": "stashed"})[0],
                                  cli=lambda *a: calls.append(a) or (True, ""))
            self.assertEqual(calls, [])  # the app owns the toggle: never touch the CLI or settings
            self.assertEqual(res["manual"], [{"name": "Skilly", "turn": "off"}])
            self.assertTrue(scanner._from_app()[0]["enabled"])  # Quiver can't switch it off, so it never claims to
        finally:
            os.environ.pop("APPDATA", None)


class ServerTests(Sandbox):
    def test_endpoints_and_token(self):
        import serve
        st = serve.State(self.plugins)
        st.scan()
        httpd = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(st))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            self.assertIn(b"Quiver", urllib.request.urlopen(base + "/").read())
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(base + "/api/state")
            self.assertEqual(cm.exception.code, 403)
            req = urllib.request.Request(base + "/api/state", headers={"X-Quiver-Token": st.token})
            data = json.loads(urllib.request.urlopen(req).read())
            by = {p["name"]: p for p in data["plugins"]}
            self.assertFalse(by["hooky"]["stashable"])
            self.assertTrue(by["iconic"]["has_icon"])
            self.assertNotIn("path", by["iconic"])
            icon = urllib.request.urlopen(base + "/icon?id=iconic").read()
            self.assertIn(b"<svg", icon)
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + "/../scripts/serve.py")
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
