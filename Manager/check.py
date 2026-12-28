"""Run against disposable fixtures only. No real client is modified."""

import unittest, tempfile, json, sys
from pathlib import Path
import hub
from unittest.mock import patch


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "测试用户"
        self.paths = hub.paths(self.home, self.home / "AppData")
        cod = self.paths["codex"]
        cod.parent.mkdir(parents=True)
        cod.write_bytes(
            b'# retained\r\nmodel="my-model"\r\n[mcp_servers.demo]\r\ncommand="python"\r\nargs=["-m","demo.serve"]\r\n[mcp_servers.private]\r\ncommand="private"\r\n[mcp_servers.private.env]\r\nTOKEN="fake-secret"\r\n'
        )
        cla = self.paths["claude"]
        cla.write_bytes(
            b'\xef\xbb\xbf{\n  "retain": [1,2,3],\n  "other": {"mcpServers": {"z": 1}}\n}\n'
        )
        agy = self.paths["agy"]
        agy.parent.mkdir(parents=True)
        agy.write_text('{"mcpServers":{"demo":{"command":"other"}}}', encoding="utf8")
        reg = hub.init_config(self.home, self.paths)
        self.assertEqual(list(reg["servers"]), ["demo"])
        hub.atomic(root / "Config/servers.json", hub.encode(reg), None)
        self.h = hub.Hub(root, self.home, self.home / "AppData", False)

    def test_sync_and_restore(self):
        h = self.h
        old = {k: hub.raw(p) for k, p in h.targets.items()}
        changes = h.plan(
            {(k, "demo"): True for k in ["code", "claude", "gemini", "desktop", "cursor"]}
        )
        self.assertEqual(old, {k: hub.raw(p) for k, p in h.targets.items()})
        log = h.commit(*changes)
        self.assertEqual(h.state("code", "demo"), "已接入")
        self.assertEqual(h.live["claude"]["demo"]["type"], "stdio")
        self.assertIn(b'"retain": [1,2,3]', h.before["claude"])
        self.assertNotIn("my-model", log.read_text())
        h.commit(*h.rollback_plan(log))
        self.assertEqual(old, {k: hub.raw(p) for k, p in h.targets.items()})

    def test_no_clobber(self):
        with self.assertRaises(ValueError):
            self.h.plan({("agy", "demo"): True})
        op = self.h.plan({("claude", "demo"): True})
        self.paths["claude"].write_bytes(b'{"changed":true}')
        with self.assertRaises(ValueError):
            self.h.commit(*op)
        self.assertEqual(self.paths["claude"].read_bytes(), b'{"changed":true}')

    def test_codex(self):
        h = self.h
        old = h.before["codex"]
        h.edit("demo", "test", dict(command="python", args=["test.py"], env={"MODE": "abc"}), True)
        self.assertEqual(h.state("codex", "demo"), "待更新")
        act = h.commit(*h.plan({("codex", "demo"): True}))
        self.assertIn(b"# retained", h.before["codex"])
        self.assertIn(b'TOKEN="fake-secret"', h.before["codex"])
        self.assertNotIn("fake-secret", act.read_text())
        h.commit(*h.rollback_plan(act))
        self.assertEqual(h.before["codex"], old)
        h.commit(*h.plan({("codex", "demo"): False}))
        self.assertNotIn("demo", h.live["codex"])
        h.commit(*h.plan({("codex", "demo"): True}))
        self.assertEqual(h.live["codex"]["demo"]["args"], ["test.py"])

    def test_changed_rollback(self):
        h = self.h
        log = h.commit(*h.plan({("code", "demo"): True}))
        h.paths["code"].write_bytes(b"{}")
        with self.assertRaises(ValueError):
            h.rollback_plan(log)

    def test_recover_write_error(self):
        h = self.h
        original = h.before["claude"]
        orig = hub.atomic

        def fail(p, b, old):
            if p == h.cfg:
                raise PermissionError("test")
            orig(p, b, old)

        with patch("hub.atomic", fail):
            with self.assertRaises(PermissionError):
                h.commit(*h.plan({("claude", "demo"): True}))
        self.assertEqual(h.paths["claude"].read_bytes(), original)

    def test_plugin_conflicts(self):
        f = self.paths["agy"].parent / "plugins/demo/mcp_config.json"
        f.parent.mkdir(parents=True)
        f.write_text('{"mcpServers":{"mcp":{"command":"python","args":["-m","demo.serve"]}}}')
        self.paths["agy"].write_bytes(b"{}")
        self.h.refresh()
        self.assertEqual(self.h.state("agy", "demo"), "插件提供")
        with self.assertRaises(ValueError):
            self.h.plan({("agy", "demo"): True})

    def test_denied(self):
        with self.assertRaises(ValueError):
            self.h.edit("aa", "", {"command": "x", "env": {"API_KEY": "private"}})
        with self.assertRaises(ValueError):
            self.h.edit("demo", "", {"command": "xx"})
        with self.assertRaises(ValueError):
            hub.parse("code", b'{"servers":{},"servers":{}}')
        with self.assertRaises(ValueError):
            hub.parse("code", b'{//comments\n"servers":{}}')

    def test_json_roundtrip(self):
        for b in [
            b"{}",
            b'{ "mcpServers": {},"a":1 }',
            b'{"x":3,"y":{"x":2},"mcpServers":{"old":{"command":"a"}}}',
        ]:
            out = hub.render("claude", b, {"new": {"command": "b"}})
            self.assertEqual(hub.servers("claude", out)["new"]["command"], "b")

    def test_multi_service(self):
        h = self.h
        h.edit("sample", "sample", dict(command="node", args=["service.js"]))
        req = {(k, n): True for k in ("claude", "code") for n in ("demo", "sample")}
        log = h.commit(*h.plan(req))
        for k, n in req:
            self.assertEqual(h.state(k, n), "已接入")
        h.commit(*h.rollback_plan(log))
        for k, n in req:
            self.assertEqual(h.state(k, n), "未配置")

    def test_packages(self):
        import packages

        packages.validate("npm", "@example/mcp", "server", "1.0.0")
        packages.validate("pip", "test-mcp", "test-server", "")
        for val in ("../tool", "--option", "test && calc", "https://example.com/tool", ""):
            with self.assertRaises(ValueError):
                packages.validate("pip", val, "server", "")

    def test_update_protection(self):
        h = self.h
        h.commit(*h.plan({("code", "demo"): True}))
        h.paths["code"].write_bytes(b'{"servers":{"demo":{"command":"alternate"}}}')
        h.refresh()
        self.assertEqual(h.state("code", "demo"), "外部改动")
        with self.assertRaises(ValueError):
            h.plan({("code", "demo"): False})
        self.assertEqual(h.live["code"]["demo"]["command"], "alternate")


if __name__ == "__main__":
    unittest.main()
