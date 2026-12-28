import unittest, tempfile, json, sys
from pathlib import Path
from types import SimpleNamespace
import skill_center as s


class Tests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.h = SimpleNamespace(home=Path(t.name) / "用户", root=Path(t.name) / "工具中心")
        self.h.root.mkdir()
        self.rs = s.roots(self.h)
        self.src = self.rs["Codex"] / "demo"
        self.src.mkdir(parents=True)
        (self.src / "SKILL.md").write_text("---\nname: demo\ndescription: test\n---\n中文", "utf-8")
        (self.src / "tool.py").write_bytes(b"print(1)")
        (self.src / "__pycache__").mkdir()
        (self.src / "__pycache__/tmp.pyc").write_bytes(b"cache")
        self.a = s.scan(self.h)[0]

    def library(self):
        s.add_library(self.h, self.a)
        return next(t for t in s.scan(self.h) if t.kind == "共享")

    def test_library(self):
        a = self.library()
        self.assertFalse((a.path / "__pycache__").exists())
        self.assertEqual(a.state, "同名同内容")
        self.assertEqual(len(a.sums), 2)
        self.assertEqual(a.sums, s.inspect_dir(self.src))
        with self.assertRaises(FileExistsError):
            s.add_library(self.h, self.a)
        (a.path / "tool.py").write_bytes(b"print(2)")
        a, b = s.scan(self.h)
        self.assertEqual(a.state, "同名有差异")
        self.assertEqual(s.diff(a, b), ["不同   tool.py"])

    def test_link(self):
        a = self.library()
        for c in ("Claude Code", "Antigravity"):
            s.change_link(self.h, a, c, "建立链接")
            target = self.rs[c] / "demo"
            if c == "Antigravity":
                self.assertFalse(target.exists())
                import agy_adapter

                self.assertEqual(
                    list(agy_adapter.declared(self.h.home, target.parent.with_suffix(".json"))),
                    [a.path],
                )
            else:
                self.assertTrue(target.is_junction())
                self.assertEqual(target.resolve(), a.path)
                self.assertEqual((target / "tool.py").read_bytes(), b"print(1)")
            self.assertTrue(s.owned(self.h, c, target))
            with self.assertRaises(ValueError):
                s.change_link(self.h, a, c, "建立链接")
        for c in ("Claude Code", "Antigravity"):
            s.change_link(self.h, a, c, "取消链接")
            self.assertFalse((self.rs[c] / "demo").exists())
            self.assertEqual(s.inspect_dir(a.path), a.sums)
        self.assertEqual(s.inspect_dir(self.src), a.sums)

    def test_external(self):
        a = self.library()
        c = "Claude Code"
        self.rs[c].mkdir(parents=True)
        path = self.rs[c] / "demo"
        s._winapi.CreateJunction(str(a.path), str(path))
        with self.assertRaises(ValueError):
            s.change_link(self.h, a, c, "取消链接")
        self.assertTrue(path.is_junction())
        s.os.rmdir(path)

    def test_collision(self):
        a = self.library()
        with self.assertRaises(ValueError):
            s.attach_plan(self.h, a, "Codex")
        d = self.rs["Claude Code"] / "other"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_bytes((a.path / "SKILL.md").read_bytes())
        with self.assertRaises(ValueError):
            s.attach_plan(self.h, a, "Claude Code")

    def test_readonly(self):
        d = self.h.home / ".gemini/config/plugins/test/skills/probe"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_bytes(b"hello")
        a = next(t for t in s.scan(self.h, True) if t.kind == "插件目录")
        self.assertEqual(a.state, "只读")
        with self.assertRaises(ValueError):
            s.add_library(self.h, a)

    def test_credentials(self):
        (self.src / ".env").write_bytes(b"example")
        with self.assertRaises(ValueError):
            s.add_library(self.h, s.scan(self.h)[0])

    def test_race(self):
        a = self.library()
        (a.path / "tool.py").write_bytes(b"modified")
        with self.assertRaises(ValueError):
            s.change_link(self.h, a, "Claude Code", "建立链接")


if __name__ == "__main__":
    unittest.main()
