import unittest, tempfile, runpy, tkinter as tk
from pathlib import Path
from unittest.mock import patch
import hub, plugins as pl, library, skill_center as sc, switchboard


class Plugins(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        hub.atomic(r / "Config/servers.json", hub.encode(dict(servers={}, managed={})), None)
        self.h = h = hub.Hub(r, r / "home", r / "app", False)
        h.active = {"codex", "claude", "agy", "code"}
        self.source = r / "example"
        self.write(self.source / "plugin.json", dict(name="demo", version="1.0"))
        for name in ("test-a", "test-b"):
            self.write(
                self.source / "skills" / name / "SKILL.md",
                f"---\nname: {name}\ndescription: demo\n---\nhello",
            )
        self.key = pl.prepare(self.source)[1]
        self.path = pl.ingest(h, self.source, self.key)
        self.shared = ("共享包", self.key, self.path)

    def write(self, p, text):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode() if isinstance(text, str) else hub.encode(text))

    def apply(self, ops):
        pl.submit(self.h, ops, pl.plan(self.h, ops))

    def test_multi(self):
        clients = library.clients(self.h)
        self.assertEqual(len(clients), 4)
        self.apply({("Plugins", c, self.shared): True for c in clients})
        for c in clients:
            for p in pl.bundle(self.path)[2]:
                dest = sc.roots(self.h)[c] / p.name
                if c == "Antigravity":
                    self.assertFalse(dest.exists())
                    self.assertTrue(pl.controls.connected(dest, p))
                else:
                    self.assertTrue(dest.is_junction() and dest.resolve() == p)
        self.apply({("Plugins", c, self.shared): False for c in clients})
        self.assertTrue((self.path / "skills/test-a/SKILL.md").exists())
        self.assertFalse(any(sc.records(self.h).values()))

    def test_rollback(self):
        import controls

        original = controls.create_link

        def fail(p, d):
            if p.name == "test-b":
                raise ValueError("stop")
            original(p, d)

        with patch.object(controls, "create_link", fail), self.assertRaises(ValueError):
            self.apply({("Plugins", "Codex", self.shared): True})
        self.assertFalse(sc.nonempty(sc.roots(self.h)["Codex"] / "test-a"))

    def test_conflict(self):
        self.write(sc.roots(self.h)["Codex"] / ".system/test-a/SKILL.md", "protected")
        with self.assertRaises(ValueError):
            self.apply({("Plugins", "Codex", self.shared): True})

    def test_disable_changed(self):
        key = ("Plugins", "Codex", self.shared)
        self.apply({key: True})
        self.write(self.path / "skills/test-a/SKILL.md", "changed")
        self.apply({key: False})
        self.assertFalse(sc.nonempty(sc.roots(self.h)["Codex"] / "test-a"))
        self.assertEqual((self.path / "skills/test-a/SKILL.md").read_text(), "changed")
        with self.assertRaises(ValueError):
            self.apply({key: True})

    def test_tamper(self):
        self.write(self.path / "skills/test-a/SKILL.md", "changed")
        with self.assertRaises(ValueError):
            self.apply({("Plugins", "Codex", self.shared): True})
        self.write(self.source / "skills/test-a/exec.py", "pass")
        with self.assertRaises(ValueError):
            pl.prepare(self.source)

    def native(self):
        h = self.h
        self.write(
            h.paths["codex"],
            '# test\n[plugins."a@local"]\nenabled = false # keep\n[plugins."z@openai-bundled"]\nenabled = true\n',
        )
        for name, market in (("a", "local"), ("z", "openai-bundled")):
            self.write(
                h.home / f".codex/plugins/cache/{market}/{name}/1/.codex-plugin/plugin.json",
                dict(name=name),
            )
        self.write(h.targets["agy_plugins"], dict(plugins={"b": {"enabled": False}}, other=1))
        self.write(h.home / ".gemini/config/plugins/b/plugin.json", dict(name="b"))
        p = h.home / ".claude/plugins/cache/local/c/1"
        self.write(p / ".claude-plugin/plugin.json", dict(name="c"))
        self.write(
            h.home / ".claude/plugins/installed_plugins.json",
            dict(plugins={"c@local": [dict(scope="user", installPath=str(p))]}),
        )
        self.write(h.targets["claude_plugins"], dict(enabledPlugins={"c@local": False}, other=2))
        h.refresh()
        return {
            ("Plugins", c, k): True
            for k, n, c, _, st in pl.native_rows(h, pl.NATIVE)
            if st[c] == "关"
        }

    def test_native(self):
        ops = self.native()
        self.assertEqual(len(ops), 3)
        self.apply(ops)
        self.assertIn("true # keep", self.h.paths["codex"].read_text())
        self.assertEqual(pl.prefs(self.h, "Claude Code")[1]["other"], 2)
        self.assertEqual(pl.prefs(self.h, "Antigravity")[1]["other"], 1)
        self.h.commit(*self.h.rollback_plan(self.h.history()[0]))
        self.assertIn("false # keep", self.h.paths["codex"].read_text())

    def test_stale(self):
        ops = self.native()
        preview = pl.plan(self.h, ops)
        self.write(self.h.paths["codex"], "# edited")
        with self.assertRaises(ValueError):
            pl.submit(self.h, ops, preview)
        self.assertFalse(pl.prefs(self.h, "Claude Code")[2]["c@local"])

    def test_ui(self):
        self.native()
        r = tk.Tk()
        r.withdraw()
        self.addCleanup(r.destroy)
        a = runpy.run_path(str(Path(__file__).with_name("app.pyw")))["App"](r, self.h)
        a.show(6)
        r.update()
        board = next(
            w
            for p in a.body.winfo_children()
            for w in p.winfo_children()
            if isinstance(w, switchboard.Board)
        )
        board.stage("Codex", True, [0])
        self.assertEqual(len(a.pending), 1)
        board.stage("Codex", False, [0])
        self.assertFalse(a.pending)

    def setup_original(self):
        import controls

        h = self.h
        p = pl.original(h, "demo")
        self.write(p / "plugin.json", dict(name="demo", version="1.0"))
        self.write(p / "skills/test-a/SKILL.md", "test")
        live = h.home / ".gemini/config/plugins/demo"
        live.parent.mkdir(parents=True)
        controls.create_link(p, live)
        self.write(h.targets["agy_plugins"], dict(plugins=dict(demo=dict(enabled=True))))
        meta = pl.read(self.path / "bundle.json")
        source = meta.pop("source")
        meta["native_hash"] = pl.signature(p)
        key = "demo-" + hub.fp(meta)[:16]
        self.write(self.path / "bundle.json", dict(meta, source=source))
        self.path = self.path.rename(self.path.with_name(key))
        self.shared = ("共享包", key, self.path)
        return p

    def test_original(self):
        p = self.setup_original()
        rows = list(pl.rows(self.h, library.clients(self.h)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][4]["Antigravity"], "开")
        self.apply(
            {
                ("Plugins", "Antigravity", self.shared): False,
                ("Plugins", "Codex", self.shared): True,
            }
        )
        self.assertFalse(pl.prefs(self.h, "Antigravity")[2]["demo"]["enabled"])
        self.apply(
            {
                ("Plugins", "Antigravity", self.shared): True,
                ("Plugins", "Codex", self.shared): False,
            }
        )
        self.assertTrue(pl.prefs(self.h, "Antigravity")[2]["demo"]["enabled"])
        self.write(p / "skills/test-a/SKILL.md", "external change")
        with self.assertRaises(ValueError):
            self.apply({("Plugins", "Codex", self.shared): True})
        self.apply({("Plugins", "Antigravity", self.shared): False})
        self.assertFalse(pl.prefs(self.h, "Antigravity")[2]["demo"]["enabled"])

    def test_original_failure(self):
        self.setup_original()
        with patch.object(self.h, "commit", side_effect=ValueError("stop")), self.assertRaises(
            ValueError
        ):
            self.apply(
                {
                    ("Plugins", "Antigravity", self.shared): False,
                    ("Plugins", "Codex", self.shared): True,
                }
            )
        self.assertFalse(sc.nonempty(sc.roots(self.h)["Codex"] / "test-a"))
        self.assertFalse(sc.records(self.h))

    def test_agy_prefs_and_discovery(self):
        import conflicts

        h = self.h
        base = h.home / ".gemini/config"
        p = base / "plugins/local"
        self.write(p / ".gemini-plugin/plugin.json", {"disabled": True})
        self.write(p / "mcp_config.json", {"mcpServers": {"demo": {"command": "x"}}})
        self.write(p / "skills/inactive/SKILL.md", "x")
        self.write(base / "config.json", '{"retain":  [1,  2], "plugins" : {}}')
        self.assertNotIn("demo", hub.plugins(h.home))
        self.assertNotIn(("Antigravity", "inactive"), conflicts.catalog(h, ["Antigravity"]))
        self.assertEqual(
            dict((n, on) for n, _, on, _ in pl.installed(h, "Antigravity")), {"local": False}
        )
        before, after = pl.render(h, "Antigravity", {"local": True})
        self.assertIn(b'"retain":  [1,  2]', after)
        hub.atomic(base / "config.json", after, before)
        self.assertIn("demo", hub.plugins(h.home))
        self.assertIn(("Antigravity", "inactive"), conflicts.catalog(h, ["Antigravity"]))

    def test_agy_external(self):
        h = self.h
        base = h.home / ".gemini/config"
        self.write(base / "plugins.json", {"inherits": [{"path": "external.json"}]})
        self.write(
            base / "external.json", {"entries": [{"path": "~/extras", "exclude": ["ignore"]}]}
        )
        for name in ["ok", "ignore"]:
            self.write(h.home / "extras" / name / ".antigravity-plugin/plugin.json", {})
        self.assertEqual(
            [(n, on, lock) for n, _, on, lock in pl.installed(h, "Antigravity")],
            [("ok", True, True)],
        )

    def test_agy_alias(self):
        import conflicts

        p = self.h.root / "Skills/grill-me"
        self.write(
            p / "SKILL.md",
            '---\nname: grill-me\ndisable-model-invocation: true\n---\nCall the Skill tool with "grilling".',
        )
        with self.assertRaisesRegex(ValueError, "grilling"):
            library.submit(self.h, {("Antigravity", p): True}, {})
        self.assertFalse(conflicts.lookup(self.h, {}, "Codex", p, "关"))

    def test_agy_real_entry(self):
        h = self.h
        p = h.root / "Skills/sample"
        self.write(p / "SKILL.md", "sample")
        self.write(p / "scripts/task.py", "pass")
        library.submit(h, {("Antigravity", p): True}, {})
        live = h.home / ".gemini/config/skills/sample"
        self.assertFalse(live.exists())
        self.assertTrue(pl.controls.connected(live, p))
        self.write(live / "SKILL.md", "edit")
        with self.assertRaises(ValueError):
            library.submit(h, {("Antigravity", p): False}, {})
        self.assertEqual((p / "SKILL.md").read_text(), "sample")

    def test_direct_source_and_independent_off(self):
        import agy_adapter

        h = self.h
        base = h.root / "Skills"
        p = base / "report"
        for name in ("report", "other", "off"):
            self.write(base / name / "SKILL.md", f"---\nname: {name}\ndescription: old\n---\nbody")
        clients = library.clients(h)
        self.assertEqual(len(clients), 4)
        config = h.home / ".gemini/config/skills.json"
        self.write(config, {"entries": [{"path": "~/personal"}], "inherits": []})
        library.submit(
            h, {(c, p): True for c in clients} | {("Antigravity", base / "other"): True}, {}
        )
        initial = config.read_bytes()
        hub.atomic(
            p / "SKILL.md",
            b"---\nname: report\ndescription: new\n---\nchanged",
            (p / "SKILL.md").read_bytes(),
        )
        self.write(p / "new.txt", "added")
        for c in clients:
            self.assertEqual(library.status(h, c, p, sc.records(h)), "开")
            live = sc.roots(h)[c] / p.name
            if c == "Antigravity":
                paths = set(agy_adapter.declared(h.home, config))
                self.assertEqual(paths, {p, base / "other"})
                self.assertFalse(live.exists())
                live = next(x for x in paths if x.name == p.name)
            self.assertTrue((p / "SKILL.md").samefile(live / "SKILL.md"))
            self.assertIn("new", (live / "SKILL.md").read_text())
            self.assertEqual((live / "new.txt").read_text(), "added")
        self.assertEqual(config.read_bytes(), initial)
        library.submit(h, {("Antigravity", p): False}, {})
        self.assertEqual(set(agy_adapter.declared(h.home, config)), {base / "other"})
        for c in clients:
            self.assertEqual(
                library.status(h, c, p, sc.records(h)), "关" if c == "Antigravity" else "开"
            )
        library.submit(h, {("Antigravity", base / "other"): False}, {})
        self.assertEqual(pl.read(config), {"entries": [{"path": "~/personal"}], "inherits": []})
        self.assertTrue(p.is_dir())

    def test_allowlist_rollback(self):
        h = self.h
        config = h.home / ".gemini/config/skills.json"
        self.write(config, '{ "entries": [] }')
        p = h.root / "Skills/report"
        self.write(p / "SKILL.md", "report")
        with patch("controls.create_link", side_effect=OSError), self.assertRaises(OSError):
            library.submit(h, {("Antigravity", p): True, ("Codex", p): True}, {})
        self.assertEqual(config.read_text(), '{ "entries": [] }')
        self.assertFalse(sc.records(h))

    def test_manual_registration_protected(self):
        h = self.h
        p = h.root / "Skills/report"
        self.write(p / "SKILL.md", "report")
        cfg = h.home / ".gemini/config/skills.json"
        self.write(cfg, dict(entries=[dict(path=str(p.parent), include_only=["report"])]))
        before = cfg.read_bytes()
        with self.assertRaises(ValueError):
            library.submit(h, {("Antigravity", p): True}, {})
        self.assertEqual(before, cfg.read_bytes())

    def test_shared_native_claude(self):
        import controls

        h = self.h
        ident = "demo@local"
        root = h.home / ".claude/plugins/cache/local/demo/1.0"
        root.parent.mkdir(parents=True)
        self.write(
            h.home / ".claude/plugins/installed_plugins.json",
            {"plugins": {ident: [dict(scope="user", version="1.0", installPath=str(root))]}},
        )
        self.write(h.targets["claude_plugins"], dict(enabledPlugins={ident: True}))
        data = pl.read(self.path / "bundle.json")
        self.write(self.path / "bundle.json", dict(data, source=str(root)))
        self.write(self.path / ".claude-plugin/plugin.json", dict(name="demo", version="1.0"))
        controls.create_link(self.path, root)
        personal = sc.roots(h)["Claude Code"] / "test-a" / "SKILL.md"
        self.write(personal, "personal version")
        rows = list(pl.rows(h, library.clients(h)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][4]["Claude Code"], "开")
        self.apply(
            {
                ("Plugins", "Claude Code", self.shared): False,
                ("Plugins", "Codex", self.shared): True,
            }
        )
        self.assertFalse(pl.prefs(h, "Claude Code")[2][ident])
        self.apply({("Plugins", "Claude Code", self.shared): True})
        self.assertTrue(pl.prefs(h, "Claude Code")[2][ident])
        self.assertTrue(
            (root / "skills/test-a/SKILL.md").samefile(self.path / "skills/test-a/SKILL.md")
        )
        self.assertEqual(personal.read_text(), "personal version")
        self.assertTrue((sc.roots(h)["Codex"] / "test-a").is_junction())
