import unittest, tempfile, runpy, tkinter as tk
from tkinter import ttk
from pathlib import Path
from unittest.mock import patch
import hub, library as lib, skill_center as sc, matrix


class Batch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        r = Path(d.name)
        server = r / "sample.py"
        server.write_text(
            """import sys,json
for line in sys.stdin:
    m=json.loads(line)
    if "id" not in m:continue
    if m["method"]=="initialize":
        data=dict(protocolVersion="2025-11-25",serverInfo=dict(name="test",version="1"),capabilities={"tools":{}})
    elif m["method"]=="tools/list":
        last=m.get("params",{}).get("cursor")=="page2"
        data={"tools":[dict(name="last" if last else "first",inputSchema={"type":"object","properties":{}})]}
        if not last:data["nextCursor"]="page2"
    else:raise RuntimeError("unexpected request")
    print(json.dumps(dict(jsonrpc="2.0",id=m["id"],result=data)),flush=True)
""",
            encoding="utf8",
        )
        hub.atomic(
            r / "Config/servers.json",
            hub.encode(
                dict(
                    servers={
                        "sample": dict(
                            title="示例",
                            launch={"command": str(hub.PY), "args": ["-B", str(server)]},
                        )
                    },
                    managed={},
                )
            ),
            None,
        )
        self.h = h = hub.Hub(r, r / "user", r / "app", False)
        h.active = {"codex", "claude", "agy", "code"}
        self.rs = sc.roots(h)
        for c in ("Codex", "Claude Code"):
            for n in ("foo", "bar"):
                p = self.rs[c] / n
                p.mkdir(parents=True)
                (p / "SKILL.md").write_text(f"---\nname: {n}\n---\n" + (c if n == "bar" else n))
        self.items = sc.scan(h)

    def start(self):
        self.b = lib.migrate(self.h, self.items)
        self.foo = self.rs[sc.LIB] / "按来源/Codex/foo"
        self.bar = self.foo.parent / "bar"

    def test_hash(self):
        self.start()
        self.assertEqual(len(list(lib.folders(self.h))), 3)
        for a in self.items:
            self.assertTrue(sc.owned(self.h, a.client, a.path))
            self.assertEqual(lib.hashes(self.b / a.client / a.name), lib.hashes(a.path.resolve()))

    def test_rollback(self):
        self.start()
        before = sc.records(self.h)
        with patch.object(self.h, "commit", side_effect=OSError), self.assertRaises(OSError):
            lib.submit(
                self.h,
                {("Codex", self.bar): False, ("VS Code", self.foo): True},
                {("agy", "sample"): True},
            )
        self.assertEqual(before, sc.records(self.h))
        self.assertTrue((self.rs["Codex"] / "bar").is_junction())
        self.assertFalse((self.rs["VS Code"] / "foo").exists())

    def test_restore_source(self):
        with patch("controls.create_link", side_effect=OSError), self.assertRaises(OSError):
            self.start()
        for a in self.items:
            self.assertFalse(sc.link(a.path))
            self.assertTrue(a.path.is_dir())

    def test_conflict(self):
        self.start()
        with self.assertRaises(ValueError):
            lib.submit(self.h, {("Claude Code", self.bar): True}, {})
        with self.assertRaises(ValueError):
            lib.submit(
                self.h,
                {
                    ("VS Code", self.bar): True,
                    ("VS Code", self.rs[sc.LIB] / "按来源/Claude Code/bar"): True,
                },
                {},
            )

    def test_external(self):
        self.start()
        a = self.rs["Codex"] / "foo"
        a.rename(a.with_name("foo2"))
        a.mkdir()
        with self.assertRaises(ValueError):
            lib.submit(self.h, {("Codex", self.foo): False}, {})
        self.assertTrue(a.is_dir())

    def test_gui(self):
        self.start()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = runpy.run_path(str(Path(__file__).with_name("app.pyw")))["App"](root, self.h)
        errors = []
        root.report_callback_exception = lambda *e: errors.append(e)

        def allw(w):
            for x in w.winfo_children():
                yield x
                yield from allw(x)

        def click(t):
            next(
                x for x in allw(root) if isinstance(x, (tk.Button, ttk.Button)) and x["text"] == t
            ).invoke()
            root.update()

        root.update()
        from switchboard import Board
        from types import SimpleNamespace

        board = next(x for x in allw(root) if isinstance(x, Board))
        center = int(board.left + board.cw / 2)

        def event(x):
            return SimpleNamespace(x=x, y=int(board.rh * 1.5), state=0)

        board.press(event(center - 10))
        board.move(event(center + 11))
        board.release(event(center + 11))
        self.assertEqual(len(app.pending), 1)
        board.press(event(center))
        board.release(event(center))
        self.assertFalse(app.pending)
        board.press(event(center))
        board.release(event(center))
        root.update()
        self.assertEqual(len(app.pending), 1)
        app.show(4)
        root.update()
        select = next(
            x for x in allw(app.body) if isinstance(x, ttk.Combobox) and "全部来源" in x["values"]
        )
        select.set("Codex")
        select.event_generate("<<ComboboxSelected>>")
        root.update()
        click("全选当前")
        click("批量关闭")
        self.assertEqual(len(app.pending), 3)
        self.assertTrue((self.rs["Codex"] / "bar").is_junction())
        self.assertFalse(self.h.paths["codex"].exists())
        app.sync.invoke()
        root.update()
        click("取消并保留选择")
        app.sync.invoke()
        root.update()
        click("确认同步")
        import time

        until = time.monotonic() + 25
        while app.busy and time.monotonic() < until:
            root.update()
            time.sleep(0.02)
        self.assertFalse(app.pending)
        self.assertTrue(self.h.paths["codex"].exists())
        self.assertFalse((self.rs["Codex"] / "bar").exists())
        self.assertTrue((self.rs["Claude Code"] / "bar").exists())
        for i in range(6):
            app.show(i)
            root.update()
        self.assertFalse(errors, errors)

    def test_imported_clients(self):
        import endpoints

        h = self.h
        self.start()
        r = h.root
        for name, field in [("Test agent", "servers"), ("测试工具", "mcpServers")]:
            d = Path(self.enterContext(tempfile.TemporaryDirectory())) / name
            p = d / "skills"
            p.mkdir(parents=True)
            config = d / "mcp.json"
            config.write_bytes(hub.encode({field: {}, "other": 123}))
            before = config.read_bytes()
            endpoints.save(h, entry=endpoints.guess(d))
            h = hub.Hub(r, h.home, r / "app")
            k = next(k for k, v in h.titles.items() if v == name)
            self.assertIn(k, h.active)
            self.assertIn(name, lib.clients(h))
            self.assertEqual(before, config.read_bytes())
            lib.submit(h, {(name, self.foo): True}, {(k, "sample"): True})
            self.assertTrue((p / "foo").is_junction())
            self.assertEqual(h.state(k, "sample"), "已接入")
            self.assertEqual(hub.parse(k, config.read_bytes())["other"], 123)
            endpoints.save(h, toggle=k)
            h = hub.Hub(r, h.home, r / "app")
            self.assertNotIn(k, h.active)
            self.assertNotIn(name, lib.clients(h))
            self.assertTrue((p / "foo").is_junction())
            endpoints.save(h, toggle=k)
            h = hub.Hub(r, h.home, r / "app")
            lib.submit(h, {(name, self.foo): False}, {(k, "sample"): False})
            self.assertFalse((p / "foo").exists())
            self.assertEqual(h.live[k], {})
            config.rename(d / "old.json")
            p.rename(d / "old")
            h = hub.Hub(r, h.home, r / "app")
            self.assertNotIn(k, h.active)
            self.assertNotIn(name, lib.clients(h))

    def test_invalid_client(self):
        import endpoints

        h = self.h
        with self.assertRaises(ValueError):
            endpoints.save(h, entry=["Other", str(self.rs["Codex"]), ""])
        bad = h.root / "bad.json"
        bad.write_text('{"misc":{}}')
        with self.assertRaises(ValueError):
            endpoints.save(h, entry=["Other", "", str(bad)])
        self.assertFalse(h.profile.exists())

    def test_resize(self):
        import endpoints
        from switchboard import Board

        h = self.h
        self.start()
        r = h.root
        for j in range(11):
            p = (
                Path(self.enterContext(tempfile.TemporaryDirectory()))
                / ("Agent " + str(j))
                / "skills"
            )
            p.mkdir(parents=True)
            endpoints.save(h, entry=endpoints.guess(p))
            h = hub.Hub(r, h.home, r / "app")
        root = tk.Tk()
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        app = runpy.run_path(str(Path(__file__).with_name("app.pyw")))["App"](root, h)
        errors = []
        root.report_callback_exception = lambda *e: errors.append(e)
        app.show(4)

        def find(w):
            if isinstance(w, Board):
                return w
            for child in w.winfo_children():
                result = find(child)
                if result:
                    return result

        board = find(app.body)
        for size in ["890x610", "1350x890", "1000x750"]:
            root.geometry(size)
            root.update()
            self.assertGreater(board.winfo_height(), 70)
            self.assertTrue(board.hbar.winfo_ismapped())
            board.scroll(True, "moveto", 1)
            root.update()
            x = int(board.winfo_width() - board.cw / 2)
            y = int(board.rh * 1.5)
            board.event_generate("<ButtonPress-1>", x=x - 10, y=y)
            board.event_generate("<B1-Motion>", x=x + 10, y=y)
            board.event_generate("<ButtonRelease-1>", x=x + 10, y=y)
            root.update()
            self.assertEqual([key[1] for key in app.pending], ["Agent 10"])
            app.pending.clear()
        self.assertFalse(errors, errors)

    def test_builtin_alias_and_race(self):
        self.start()
        root = self.rs["VS Code"] / ".system/alias"
        root.mkdir(parents=True)
        (root / "SKILL.md").write_text("---\nname: 'FOO' # display\n---\n")
        with self.assertRaisesRegex(ValueError, "内置"):
            lib.submit(self.h, {("VS Code", self.foo): True}, {})
        self.assertFalse((self.rs["VS Code"] / "foo").exists())
        lib.submit(self.h, {("Antigravity", self.foo): True}, {})
        self.assertTrue(sc.owned(self.h, "Antigravity", self.rs["Antigravity"] / "foo"))
        self.assertFalse((self.rs["Antigravity"] / "foo").is_junction())

    def test_plugin_approval(self):
        import conflicts

        self.start()
        key = ("Codex", self.foo)
        lib.submit(self.h, {key: False}, {})
        p = self.h.home / ".codex/plugins/cache/sample/skills/foo"
        p.mkdir(parents=True)
        (p / "SKILL.md").write_text("foo")
        hits = conflicts.lookup(self.h, conflicts.catalog(self.h, ["Codex"]), *key, "关")
        self.assertTrue(hits)
        self.assertFalse(any(x[0] for x in hits))
        with self.assertRaisesRegex(ValueError, "插件缓存"):
            lib.submit(self.h, {key: True}, {})
        lib.submit(self.h, {key: True}, {}, {(*key, x) for x in hits})
        self.assertTrue((self.rs["Codex"] / "foo").is_junction())

    def test_board_conflicts(self):
        from switchboard import Board

        self.start()
        r = tk.Tk()
        r.withdraw()
        self.addCleanup(r.destroy)
        app = runpy.run_path(str(Path(__file__).with_name("app.pyw")))["App"](r, self.h)
        app.show(4)

        def find(w):
            if isinstance(w, Board):
                return w
            for child in w.winfo_children():
                found = find(child)
                if found:
                    return found

        g = find(app.body)
        i = next(i for i in g.ids if g.rows[i][0] == self.foo)
        j = next(i for i in g.ids if g.rows[i][0] == self.bar)
        k = next(i for i in g.ids if g.rows[i][1] == "bar" and i != j)
        alias = self.rs["VS Code"] / "alias"
        alias.mkdir(parents=True)
        (alias / "SKILL.md").write_text("---\nname: FoO\n---")
        with patch("matrix.show_risk", return_value=True) as alert:
            g.stage("VS Code", True, [i, j])
            self.assertIn("alias", alert.call_args.args[1])
            self.assertEqual(list(app.pending), [("Skills", "VS Code", self.bar)])
            g.stage("VS Code", True, [k])
            self.assertIn("尚未同步", alert.call_args.args[1])
            self.assertEqual(len(app.pending), 1)
            g.stage("VS Code", False, [j])
            g.stage("VS Code", True, [j, k])
            self.assertFalse(app.pending)
            g.stage("Claude Code", True, [j])
            self.assertIn("其他版本", alert.call_args.args[1])
            self.assertFalse(app.pending)

    def test_contract(self):
        import compatibility as compat

        result = compat.probe(self.h.reg["sample"]["launch"])
        self.assertEqual(result["names"], ["first", "last"])
        good = {"type": "object"}
        for bad in [
            [],
            [("dup", good, None), ("DUP", good, None)],
            [("bad tool", good, None)],
            [("bad", good, {"type": "string"})],
            [("bad", {"type": "object", "properties": {"x": {"type": "invalid"}}}, None)],
            [("bad", {"type": "object", "$ref": "#/missing"}, None)],
        ]:
            with self.assertRaises(compat.Incompatible):
                compat.validate(bad, "test")
        for cfg in [
            dict(command="python"),
            dict(command=str(hub.PY), args=["relative.py"]),
            dict(command=str(hub.PY), env={"TOKEN": "x"}),
        ]:
            with self.assertRaises(compat.Incompatible):
                compat.launch(cfg)

    def test_preflight_failure(self):
        import compatibility

        self.start()
        before = self.h.base
        with patch(
            "compatibility.probe", side_effect=compatibility.Incompatible("test")
        ), self.assertRaisesRegex(ValueError, "同步前预检"):
            lib.submit(self.h, {("VS Code", self.foo): True}, {("codex", "sample"): True})
        self.assertEqual(hub.raw(self.h.cfg), before)
        self.assertFalse(self.h.paths["codex"].exists())
        self.assertFalse((self.rs["VS Code"] / "foo").exists())

    def test_postflight_rollback(self):
        import compatibility

        self.start()
        h = self.h
        old = h.base
        reg = sc.records(h)
        for fail in [compatibility.Incompatible("after"), dict(signature="changed")]:
            with patch(
                "compatibility.probe", side_effect=[dict(signature="good"), fail]
            ), self.assertRaisesRegex(RuntimeError, "写入后复检"):
                lib.submit(h, {("VS Code", self.foo): True}, {("codex", "sample"): True})
            self.assertEqual(hub.raw(h.cfg), old)
            self.assertFalse(h.paths["codex"].exists())
            self.assertFalse((self.rs["VS Code"] / "foo").exists())
            self.assertEqual(reg, sc.records(h))

    def test_multi_clients(self):
        import compatibility

        h = self.h
        h.active = set(h.paths)
        req = {(k, "sample"): True for k in h.paths}
        stats = lib.submit(h, {}, req)
        self.assertEqual(set(stats), set(req))
        for k, n in req:
            self.assertEqual(h.state(k, n), "已接入")
            self.assertIn("2 个工具", stats[k, n][1])
        with patch("compatibility.probe", side_effect=AssertionError):
            lib.submit(h, {}, {pair: False for pair in req})
        self.assertTrue(all(not h.live[k] for k in h.paths))

    def test_last_codex_service(self):
        source = b'# keep me\nmodel="local"\n[mcp_servers.sample]\ncommand="local"\n'
        result = hub.render("codex", source, {"sample": None})
        self.assertEqual(hub.servers("codex", result), {})
        self.assertEqual(hub.parse("codex", result)["model"], "local")
        self.assertIn(b"# keep me", result)

    def test_update_only_granted(self):
        h = self.h
        req = {(k, "sample"): True for k in ("codex", "agy", "code")}
        lib.submit(h, {}, req)
        lib.submit(h, {}, {("code", "sample"): False})
        spec = h.reg["sample"]["launch"].copy()
        spec["args"] = [*spec["args"], "version-two"]
        h.edit("sample", "changed", spec, True)
        queued = h.updates("sample")
        self.assertEqual(set(queued), {("MCP", "codex", "sample"), ("MCP", "agy", "sample")})
        lib.submit(h, {}, {(k, n): v for (_, k, n), v in queued.items()})
        for k in ("codex", "agy"):
            self.assertEqual(h.state(k, "sample"), "已接入")
            self.assertEqual(h.live[k]["sample"]["args"][-1], "version-two")
        for k in ("code", "claude"):
            self.assertNotIn("sample", h.live[k])
        self.assertFalse(h.updates("sample"))
