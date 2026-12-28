import unittest, tempfile, shutil, json
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
import controls, skill_center as s


class SwitchTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.h = SimpleNamespace(home=Path(d.name) / "用户", root=Path(d.name) / "管理器")
        self.rs = s.roots(self.h)
        self.h.root.mkdir()
        self.clients = ["Codex", "Claude Code"]
        for client in self.clients:
            p = self.rs[client] / "pdf"
            p.mkdir(parents=True)
            (p / "SKILL.md").write_text("---\nname: pdf\n---\n技能测试", encoding="utf8")
            (p / "test.py").write_text("pass")
        self.items = s.scan(self.h)

    def test_shared(self):
        b = controls.merge(self.h, self.items)
        source = next(p for p in s.scan(self.h) if p.client == s.LIB)
        for c in self.clients:
            self.assertTrue(s.owned(self.h, c, self.rs[c] / "pdf"))
            self.assertEqual(s.inspect_dir(b / c / "pdf"), source.sums)
        s.change_link(self.h, source, "Codex", "取消链接")
        self.assertTrue((self.rs["Claude Code"] / "pdf/SKILL.md").is_file())
        self.assertFalse((self.rs["Codex"] / "pdf").exists())
        s.change_link(self.h, source, "Codex", "建立链接")
        self.assertTrue(
            (self.rs["Codex"] / "pdf/SKILL.md").samefile(self.rs["Claude Code"] / "pdf/SKILL.md")
        )
        for c in self.clients:
            s.change_link(self.h, source, c, "取消链接")

    def test_independent(self):
        a, b = self.items
        (a.path / "test.py").write_text("different")
        a, b = s.scan(self.h)
        self.assertEqual(a.state, "同名有差异")
        with self.assertRaises(ValueError):
            controls.merge(self.h, [a, b])
        controls.toggle_personal(self.h, a)
        self.assertTrue(b.path.is_dir())
        self.assertFalse(a.path.exists())
        off = next(t for t in s.scan(self.h) if t.kind == "已停用")
        controls.toggle_personal(self.h, off)
        self.assertEqual(s.inspect_dir(a.path), a.sums)

    def test_rollback(self):
        orig = controls._winapi.CreateJunction

        def fail(src, dst):
            if ".claude" in dst:
                Path(dst).mkdir()
                raise PermissionError("test")
            orig(src, dst)

        with patch.object(controls._winapi, "CreateJunction", fail):
            with self.assertRaises(PermissionError):
                controls.merge(self.h, self.items)
        for a in self.items:
            self.assertFalse(s.link(a.path))
            self.assertEqual(s.inspect_dir(a.path), a.sums)
        self.assertFalse(s.record_path(self.h).exists())

    def test_preserve_provider(self):
        a = self.items[0]
        a.kind = "内置"
        with self.assertRaises(ValueError):
            controls.toggle_personal(self.h, a)
        self.assertEqual(s.inspect_dir(a.path), a.sums)

    def test_race(self):
        (self.items[1].path / "test.py").write_text("changed")
        with self.assertRaises(ValueError):
            controls.merge(self.h, self.items)
        for a in self.items:
            self.assertTrue(a.path.is_dir())


if __name__ == "__main__":
    unittest.main()
