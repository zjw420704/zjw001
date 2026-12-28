"""User-scope plugin adapters and content-pinned portable skill bundles."""

import json, re, tempfile, shutil, os
from pathlib import Path
import hub, library, skill_center as sc, conflicts, controls

NATIVE = {"Codex": "codex", "Claude Code": "claude_plugins", "Antigravity": "agy_plugins"}
KIND = "Plugins"
MANIFESTS = [
    ".codex-plugin/plugin.json",
    ".claude-plugin/plugin.json",
    ".antigravity-plugin/plugin.json",
    ".gemini-plugin/plugin.json",
    "plugin.json",
]
RULES = """本机原件保留来源端原生加载，其他端通过适配技能使用。\n原生插件按用户配置显示。内置、远程缓存、项目专用项和缺失项只读。项目策略可能覆盖用户开关。
共享包存放在 Plugins 下。可选择本机插件或导入本地目录，例如 D:\\Plugins\\example，根目录需有 plugin.json 或 .claude-plugin、.codex-plugin、.antigravity-plugin 下的 plugin.json。
清单需有 name。每个 skills/名称/SKILL.md 需声明同名 name 和 description。只接收独立的 Markdown、文本和常用图片资料，保留根目录许可。不得依赖上级路径、专属工具或脚本。
共享只提供技能，不复制认证、钩子、命令或 MCP。MCP 请单独登记。导入前检查来源、许可及指令内容，静态检查无法判定指令安全性。
Antigravity 通过原生白名单、其他客户端通过技能目录联接访问同一份文件。不同内容分版保存。停用只撤销联接。原生插件和共享包分批同步。请在新会话核实可用性。"""


def read(path):
    sc.safe(path)
    return json.loads(hub.raw(path) or b"{}", object_pairs_hook=hub.unique)


def manifest(path):
    for rel in MANIFESTS:
        f = path / rel
        if f.is_file():
            data = read(f)
            sc.validate_name(data["name"])
            return data
    raise ValueError("未找到插件清单 " + str(path))


def files(path):
    sc.safe(path)
    skills = path / "skills"
    sc.safe(skills)
    data = {}
    if not skills.is_dir():
        raise ValueError("插件无可共享的 skills 目录")
    for p in sorted(skills.iterdir()):
        sc.safe(p)
        sc.validate_name(p.name)
        if not p.is_dir() or sc.link(p / "SKILL.md"):
            raise ValueError("技能目录或文件无效 " + p.name)
        hashes = library.hashes(p)
        text = (p / "SKILL.md").read_text("utf-8-sig")
        front = re.match(r"^---[ \t]*\n(.*?)\n---(?:\s|$)", text, re.S)
        if (
            not front
            or not re.search(r"(?m)^description:[ \t]*\S", front[1])
            or not re.search(
                r"""(?m)^name:[ \t]*['"]?""" + re.escape(p.name) + r"""['"]?[ \t]*$""", front[1]
            )
        ):
            raise ValueError("需要同名 name 及 description " + p.name)
        for rel, digest in hashes.items():
            f = p / rel
            if (
                f.suffix.lower() not in {".md", ".txt", ".png", ".jpg", ".jpeg", ".webp"}
                or any(n.startswith(".") for n in Path(rel).parts)
                or (f.name.lower() == "skill.md" and rel != "SKILL.md")
            ):
                raise ValueError("含脚本、隐藏文件或嵌套技能，无法独立共享 " + rel)
            if f.suffix.lower() in {".md", ".txt"} and re.search(
                r"\.\.[/\\]|(?:CLAUDE|CODEX|PLUGIN|ANTIGRAVITY)_PLUGIN_ROOT|PLUGIN_ROOT|mcp__",
                f.read_text("utf-8-sig"),
            ):
                raise ValueError("含外部路径或专属工具引用 " + rel)
            data[f.relative_to(path).as_posix()] = digest
    if not data:
        raise ValueError("技能目录为空")
    for f in path.iterdir():
        if (
            re.fullmatch(r"(?i)(LICENSE|NOTICE|COPYING)([-_a-z0-9]*)(\.(md|txt))?", f.name)
            and f.is_file()
        ):
            sc.safe(f)
            data[f.name] = hub.digest(f.read_bytes())
    return data


def prepare(path):
    meta = manifest(path)
    body = dict(
        name=meta["name"], version=str(meta.get("version", "local"))[:64], files=files(path)
    )
    return body, body["name"] + "-" + hub.fp(body)[:16]


def ingest(h, path, expected):
    with hub.lock():
        body, key = prepare(path)
        if key != expected:
            raise ValueError("预览后来源已变化")
        base = h.root / "Plugins"
        sc.safe(base)
        base.mkdir(exist_ok=True)
        dest = base / key
        if sc.nonempty(dest):
            raise ValueError("该版本已存在，请查看共享包")
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            stage = Path(tmp) / key
            for rel in body["files"]:
                sc.safe(path / rel)
                (stage / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path / rel, stage / rel)
            if files(stage) != body["files"]:
                raise ValueError("导入校验失败")
            hub.atomic(stage / "bundle.json", hub.encode(dict(body, source=str(path))), None)
            stage.rename(dest)
        return dest


def bundle(path):
    body = read(path / "bundle.json")
    source = body.pop("source")
    sc.validate_name(body["name"])
    if path.name != body["name"] + "-" + hub.fp(body)[:16] or files(path) != body["files"]:
        raise ValueError("共享包内容已变化，禁止启用 " + path.name)
    return body, source, sorted((path / "skills").iterdir())


def original(h, name):
    sc.validate_name(name)
    path = h.root / "Plugins/本机原件" / name
    sc.safe(path)
    return path


def signature(path):
    return hub.fp(sc.inspect_dir(path))


def native_source(h, body, *, verify=True):
    name = body["name"]
    path = original(h, name)
    link = h.home / ".gemini/config/plugins" / name
    sc.safe(link.parent)
    if not link.is_junction() or link.resolve() != path or not path.is_dir():
        raise ValueError("原生插件入口已改变 " + name)
    if (verify and signature(path) != body["native_hash"]) or manifest(path)["name"] != name:
        raise ValueError("插件原件变化，需重新审查 " + name)
    return path


def prefs(h, c):
    path = h.targets[NATIVE[c]]
    sc.safe(path)
    raw = hub.raw(path)
    doc = hub.parse("codex" if c == "Codex" else "agy", raw)
    return raw, doc, doc.get("enabledPlugins" if c == "Claude Code" else "plugins", {})


def installed(h, c):
    raw, _, cfg = prefs(h, c)
    if c == "Antigravity":
        import agy_adapter

        for path, on, lock, data in agy_adapter.inventory(h.home):
            if data is None:
                continue
            name = path.name
            if not lock and path.is_junction() and path.resolve() == original(h, name):
                path = original(h, name)
            yield name, path, on, lock or not raw
    elif c == "Claude Code":
        db = read(h.home / ".claude/plugins/installed_plugins.json").get("plugins", {})
        for name, entries in db.items():
            user = next((x for x in entries if x.get("scope") == "user"), None)
            if entries:
                path = Path((user or entries[0])["installPath"])
                if (
                    path.is_absolute()
                    and path.is_relative_to(h.home / ".claude/plugins/cache")
                    and ".." not in path.parts
                ):
                    if user and path.is_junction():
                        shared = path.resolve()
                        if (
                            shared.parent == h.root / "Plugins"
                            and (shared / "bundle.json").is_file()
                        ):
                            data = read(shared / "bundle.json")
                            if (
                                Path(data["source"]) == path
                                and data["name"] == name.split("@")[0]
                                and data["version"] == user.get("version") == path.name
                                and (shared / ".claude-plugin/plugin.json").is_file()
                            ):
                                path = shared
                    yield name, path, cfg.get(name), not user or not raw
    else:
        for parent in (h.home / ".codex/plugins/cache").glob("*/*"):
            if not parent.is_dir() or sc.link(parent):
                continue
            versions = [p for p in parent.iterdir() if p.is_dir() and not p.name.startswith(".")]
            if not versions:
                continue
            name = parent.name + "@" + parent.parent.name
            yield name, max(versions, key=lambda p: p.stat().st_mtime_ns), cfg.get(name, {}).get(
                "enabled"
            ), parent.parent.name.startswith("openai-") or len(versions) != 1


def native_rows(h, clients):
    for c in NATIVE:
        if c not in clients:
            continue
        try:
            for ident, path, on, lock in installed(h, c):
                states = dict.fromkeys(clients, "—")
                name = ident.split("@")[0]
                desc = ident
                try:
                    if c == "Antigravity":
                        import agy_adapter

                        meta = agy_adapter.meta(path)
                    else:
                        meta = manifest(path)
                    if c != "Antigravity" and name != meta["name"]:
                        raise ValueError("目录与声明名称不同")
                    desc += "  " + str(meta.get("version", path.name))
                    extras = [
                        n
                        for n in (
                            "skills",
                            "hooks",
                            "hooks.json",
                            "commands",
                            "agents",
                            "rules",
                            ".mcp.json",
                            "mcp_config.json",
                        )
                        if (path / n).exists()
                    ]
                    desc += "  ·  " + ", ".join(extras)
                    if type(on) is not bool:
                        states[c] = "仅发现"
                    else:
                        states[c] = (
                            ("开·保护" if on else "关·配置") if lock else ("开" if on else "关")
                        )
                except Exception as e:
                    states[c] = "读取失败"
                    desc += "  " + str(e)
                yield (c, ident, path), name, c, desc, states
        except Exception as e:
            yield (c, "", None), "读取失败", c, str(e), dict.fromkeys(clients, "读取失败")


def linked_parts(h, c, path, reg):
    # Only detach an existing, recorded junction. Never traverse its contents.
    result = []
    for name, record in reg.get(c, {}).items():
        p = Path(record)
        if p.parent != path / "skills" or p.name != name:
            continue
        sc.validate_name(name)
        live = sc.roots(h)[c] / name
        if (live.is_junction() and live.resolve() == p) or (
            controls.agy_entry(live) and controls.connected(live, p)
        ):
            result.append(p)
    return sorted(result)


def claude_package(h, path):
    if path.parent != h.root / "Plugins" or not (path / ".claude-plugin/plugin.json").is_file():
        return None
    matches = [
        n
        for n, installed_path, _, locked in installed(h, "Claude Code")
        if installed_path == path and not locked
    ]
    if len(matches) > 1:
        raise ValueError("多个 Claude 插件登记指向同一目录")
    return matches[0] if matches else None


def rows(h, clients):
    reg = sc.records(h)
    native = list(native_rows(h, clients))
    merged = set()
    for path in sorted((h.root / "Plugins").glob("*")):
        if not (path / "bundle.json").is_file():
            continue
        try:
            body, source, parts = bundle(path)
            states = {}
            for c in clients:
                status = {library.status(h, c, p, reg) for p in parts}
                states[c] = (
                    "开"
                    if linked_parts(h, c, path, reg)
                    else (status.pop() if len(status) == 1 else "冲突")
                )
            if "Claude Code" in clients and (ident := claude_package(h, path)):
                match = next(r for r in native if r[0] == ("Claude Code", ident, path))
                merged.add(match[0])
                states["Claude Code"] = match[4]["Claude Code"]
                source = "Claude Code 原生插件 · 其他端引用同一技能 · " + str(path)
            if "native_hash" in body:
                central = native_source(h, body, verify=False)
                if "Antigravity" in clients:
                    match = next(
                        r for r in native if r[0] == ("Antigravity", body["name"], central)
                    )
                    states["Antigravity"] = match[4]["Antigravity"]
                    merged.add(match[0])
                source = "Antigravity 原生 · 其他端引用原件 · " + str(central)
                if signature(central) != body["native_hash"]:
                    source = "原件已更新，新授权需复核 · " + source
            yield ("共享包", path.name, path), body["name"], "共享包", body[
                "version"
            ] + " · " + ", ".join(p.name for p in parts) + "  ·  " + source, states
        except Exception as e:
            states = {c: "开" if linked_parts(h, c, path, reg) else "读取失败" for c in clients}
            yield ("共享包", path.name, path), path.name, "共享包", "校验失败，仅可停用 · " + str(
                e
            ), states
    yield from (row for row in native if row[0] not in merged)


def render(h, c, updates):
    raw, doc, cfg = prefs(h, c)
    if c == "Codex":
        s = raw.decode("utf-8")
        for name, want in updates.items():
            pat = (
                r"""(?m)(^\[plugins\.["']"""
                + re.escape(name)
                + r"""["']\][ \t]*\r?\n[ \t]*enabled[ \t]*=[ \t]*)(true|false)\b"""
            )
            s, n = re.subn(pat, lambda m: m[1] + str(want).lower(), s)
            if n != 1:
                raise ValueError("非标准 TOML 段，保留原配置")
            cfg[name]["enabled"] = want
        new = s.encode()
        if hub.parse("codex", new) != doc:
            raise ValueError("TOML 回读不一致")
    else:
        for name, want in updates.items():
            if c == "Claude Code":
                cfg[name] = want
            else:
                cfg.setdefault(name, {})["enabled"] = want
        doc["enabledPlugins" if c == "Claude Code" else "plugins"] = cfg
        field = "enabledPlugins" if c == "Claude Code" else "plugins"
        new = hub.render("agy", raw, {name: cfg[name] for name in updates}, json_field=field)
    return raw, new


def plan(h, pending):
    clients = library.clients(h)
    current = {row[0]: row for row in rows(h, clients)}
    lines, updates, skills = [], {}, {}
    reserved = set()
    independent = False
    index = conflicts.catalog(h, {c for (_, c, _), v in pending.items() if v})
    for (kind, c, key), want in pending.items():
        if kind != KIND or key not in current or current[key][4].get(c) != ("关" if want else "开"):
            raise ValueError("状态变化或混合批次，请清空后重新选择")
        origin, ident, path = key
        lines.append(c + "  ·  " + ("启用 " if want else "关闭 ") + ident)
        claude_id = claude_package(h, path) if origin == "共享包" and c == "Claude Code" else None
        if claude_id:
            if want:
                bundle(path)
            origin, ident = c, claude_id
            lines.append("    Claude 原生插件使用独立命名空间，保留个人技能及项目级设置")
        elif (
            origin == "共享包"
            and c == "Antigravity"
            and "native_hash" in read(path / "bundle.json")
        ):
            body = bundle(path)[0]
            path = native_source(h, body, verify=want)
            ident = body["name"]
            origin = c
        elif origin != "共享包":
            independent = True
        if origin == "共享包":
            if want and "native_hash" in read(path / "bundle.json"):
                body = bundle(path)[0]
                native_source(h, body)
            for p in bundle(path)[2] if want else linked_parts(h, c, path, sc.records(h)):
                if (c, p) in skills:
                    raise ValueError("重复选择")
                skills[c, p] = want
                lines.append("    " + p.name)
        else:
            if want:
                if path.parent == h.root / "Plugins/本机原件" and key[0] != "共享包":
                    raise ValueError("共享包完整性异常，请修复后再启用")
                for p in () if claude_id else (path / "skills").glob("*/SKILL.md"):
                    for name in conflicts.names(p.parent):
                        for _, _, other in index[c, name]:
                            if not Path(other).is_relative_to(
                                path.parent if c != "Antigravity" else path
                            ):
                                raise ValueError("已有同名技能 " + other)
                if c == "Antigravity" and (path / "mcp_config.json").exists():
                    services = hub.servers("agy", hub.raw(path / "mcp_config.json"))
                    live = hub.servers("agy", hub.raw(h.paths["agy"]))
                    aliases = {ident, *services} - {"mcp"}
                    if reserved.intersection(n.casefold() for n in aliases):
                        raise ValueError("所选插件声明了同名 MCP")
                    reserved.update(n.casefold() for n in aliases)
                    if {n.casefold() for n in aliases} & {
                        n.casefold() for n in set(live) | hub.plugins(h.home)
                    }:
                        raise ValueError("插件与现有 MCP 同名，请先检查 " + ident)
            updates.setdefault(c, {})[ident] = want
            lines.append("    " + current[key][3])
    if skills and independent:
        raise ValueError("共享包与原生插件需分批同步")
    if skills:
        conflicts.enforce(h, skills, set())
    changes = {NATIVE[c]: render(h, c, u) for c, u in updates.items()}
    return lines, changes, skills


def submit(h, pending, preview):
    with hub.lock():
        lines, changes, skills = plan(h, pending)
        if (lines, changes, skills) != preview:
            raise ValueError("预览后配置发生变化")

        def commit_native():
            def verify():
                now = {r[0]: r[4] for r in rows(h, library.clients(h))}
                for (_, c, k), v in pending.items():
                    if now[k][c] != ("开" if v else "关"):
                        raise ValueError("插件配置回读失败")

            h.commit(lines, changes, verify)

        if skills:
            library.submit(
                h,
                skills,
                {},
                plugin_parts={p for c, p in skills},
                plugin_commit=commit_native if changes else None,
            )
        else:
            commit_native()


def sync(app):
    from tkinter import messagebox as box
    import matrix

    pending = dict(app.pending)
    preview = plan(app.h, pending)
    if box.askyesno(
        "插件同步预览",
        "\n".join(preview[0])
        + "\n\n已授权端将读取同一原件。原生插件可能执行脚本、启动 MCP 或访问账户。仅启用可信内容。确认同步？",
        default="no",
    ):

        def finish(_):
            app.health.clear()
            matrix.discard(app)
            app.status.config(text="插件同步及回读完成。请重开对应客户端会话。")

        app.background(lambda: submit(app.h, pending, preview), finish)


def page(app, ui):
    import tkinter as tk
    from tkinter import ttk, messagebox as box, filedialog
    import matrix, switchboard

    label, button, frame, divider = (
        ui["label"],
        ui["button"],
        ui["frame"],
        ui["divider"],
    )
    subtle = ui["SUBTLE_BG"]
    h = app.h
    clients = library.clients(h)
    data = list(rows(h, clients))
    top = frame(app.body, subtle, padx=20, pady=9)
    top.pack(fill="x")

    def combo(p, values, width=14):
        widget = ttk.Combobox(p, values=values, state="readonly", width=width)
        widget.pack(side="left")
        if values:
            widget.current(0)
        return widget

    label(top, "来源", 9, ui["MUTED"], True).pack(side="left", padx=(0, 6))
    source = combo(
        top, ["全部来源", "共享包", *sorted({r[2] for r in data if r[2] != "共享包"})], 15
    )
    label(top, "搜索", 9, ui["MUTED"], True).pack(side="left", padx=(14, 6))
    search = ttk.Entry(top, width=22)
    search.pack(side="left")
    button(
        top,
        "清除",
        lambda: (search.delete(0, "end"), refresh()),
        compact=True,
    ).pack(side="left", padx=(6, 0))

    def import_pack(local):
        if app.busy or app.pending:
            return box.showinfo("插件库", "请先完成当前操作或清空待同步项。")
        if local:
            s = filedialog.askdirectory(title="插件根目录，例如 D:\\Plugins\\example")
            if not s:
                return
            path = Path(s)
        else:
            key, _, origin, _, states = selected()
            if origin == "共享包" or not path_allowed(origin, states):
                raise ValueError("请选择有用户开关的原生插件。")
            path = key[2]
        body, key = prepare(path)
        names = sorted({Path(n).parts[1] for n in body["files"] if n.startswith("skills/")})
        if box.askyesno(
            "共享包预览",
            str(path)
            + "\n\n"
            + ", ".join(names)
            + "\n\n仅复制独立技能资料和许可，不启用。请确认来源可信、许可允许且不依赖专属组件。",
            default="no",
        ):
            app.background(lambda: ingest(h, path, key), lambda _: app.show(app.tab))

    def path_allowed(origin, states):
        return states.get(origin) in ("开", "关")

    button(top, "接入规范", lambda: box.showinfo("插件共享规范", RULES)).pack(
        side="right", padx=(6, 0)
    )
    button(top, "提取共享包", lambda: import_pack(False)).pack(side="right", padx=(6, 0))
    button(top, "导入目录", lambda: import_pack(True)).pack(side="right")
    divider(app.body)

    bottom = frame(app.body, subtle, padx=20, pady=10)
    bottom.pack(side="bottom", fill="x")
    tk.Frame(app.body, bg=ui["LINE"], height=1).pack(side="bottom", fill="x")
    actions = frame(bottom, subtle)
    actions.pack(fill="x")
    detail = label(bottom, "", 9, ui["MUTED"], justify="left", wraplength=780)
    detail.pack(fill="x", pady=(8, 0))

    def selected():
        if len(board.selection()) != 1:
            raise ValueError("请选择一项插件")
        return data[board.selection()[0]]

    def display():
        sel = board.selection()
        if len(sel) == 1:
            key, name, src, desc, states = selected()
            detail.config(text=f"{name}  —  {desc}\n{key[2] or ''}")
        else:
            detail.config(text=f"已选 {len(sel)} 项")

    def stage(c, want, ids=None):
        if app.busy or not c:
            return
        candidate = dict(app.pending)
        if any(k != KIND for k, _, _ in candidate):
            return box.showinfo("分批同步", "请先完成 MCP / Skills 同步。")
        skipped = 0
        for i in ids or board.selection():
            key, _, _, _, states = data[i]
            op = KIND, c, key
            if want and (i, c) in warnings:
                board.details(i, c)
                return
            if states[c] not in ("开", "关"):
                skipped += 1
            elif want == (states[c] == "开"):
                candidate.pop(op, None)
            else:
                candidate[op] = want
        if len({key[0] == "共享包" for _, _, key in candidate}) > 1:
            raise ValueError("共享包与原生插件请分批同步")
        if candidate and want and any(op not in app.pending for op in candidate):
            plan(h, candidate)
        app.pending = candidate
        board.draw()
        matrix.count(app)
        app.status.config(text=f"待同步 {len(candidate)} 项，跳过 {skipped} 项。未修改客户端。")

    button(actions, "全选当前", lambda: board.selection_set(board.ids), compact=True).pack(
        side="left"
    )
    label(actions, "目标端", 9, ui["MUTED"], True).pack(side="left", padx=(12, 6))
    target = combo(actions, clients, 14)
    button(actions, "批量启用", lambda: stage(target.get(), True), compact=True).pack(
        side="left", padx=(6, 0)
    )
    button(actions, "批量关闭", lambda: stage(target.get(), False), compact=True).pack(
        side="left", padx=(6, 0)
    )
    button(actions, "清空待同步", lambda: matrix.discard(app), compact=True).pack(side="right")
    button(actions, "打开目录", lambda: os.startfile(str(selected()[0][2])), compact=True).pack(
        side="right", padx=(0, 6)
    )

    pane = frame(app.body, ui["WHITE"])
    pane.pack(fill="both", expand=True)
    board = switchboard.Board(pane, app, KIND, clients, clients, data, stage, display)

    warnings = {}
    shared = [(i, row) for i, row in enumerate(data) if row[2] == "共享包"]
    if shared:
        index = conflicts.catalog(h, clients)
        for i, row in shared:
            for c, state in row[4].items():
                if (
                    state == "关"
                    and c == "Antigravity"
                    and "native_hash" in read(row[0][2] / "bundle.json")
                ):
                    continue
                if c == "Claude Code" and claude_package(h, row[0][2]):
                    continue
                if state not in ("关", "冲突", "其他版本"):
                    continue
                for part in (row[0][2] / "skills").iterdir():
                    hits = conflicts.lookup(h, index, c, part, state)
                    if hits:
                        warnings.setdefault((i, c), set()).update(hits)
    board.warnings = lambda i, c: warnings.get((i, c), ())
    board.details = lambda i, c: matrix.show_risk(
        app, conflicts.describe(c, data[i][0][2], warnings[i, c]), info=True
    )

    def refresh(event=None):
        board.reset(
            [
                i
                for i, r in enumerate(data)
                if (not source.current() or source.get() == r[2])
                and search.get().casefold() in (r[1] + " " + r[3]).casefold()
            ]
        )

    source.bind("<<ComboboxSelected>>", refresh)
    search.bind("<KeyRelease>", refresh)
    refresh()
    app.status.config(
        text=f"共 {len(data)} 条记录，含缓存。搜索名称或来源标识，Ctrl / Shift 多选。"
    )
