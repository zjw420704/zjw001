"""Two source-filtered views with a single pending change set."""

import os, tkinter as tk
from tkinter import ttk, messagebox as box

from switchboard import Board
import conflicts
import hub, library, skill_center as sc


def mcp_rows(h, clients):
    names = set(h.reg) | h.plugins
    for k in clients:
        names.update(h.live[k])
    for n in sorted(names):
        sources = ["管理库"] if n in h.reg else []
        states = {}
        for k in clients:
            v = h.live[k].get(n)
            state = h.state(k, n) if n in h.reg else "专用"
            if k in h.errors:
                value = "读取失败"
            elif v is not None:
                sources.append(h.titles[k])
                value = (
                    "关·配置"
                    if v.get("enabled") is False or v.get("disabled")
                    else {
                        "已接入": "开",
                        "待更新": "开·待更新",
                        "可接管": "开·独立",
                        "专用": "开·专用",
                    }.get(state, "开·差异")
                )
            elif k == "agy" and n in h.plugins:
                sources += ["插件", h.titles[k]]
                value = "插件提供"
            elif state in ("外部移除", "同名冲突"):
                value = state
            else:
                value = "关" if n in h.reg else "—"
            states[k] = value
        yield n, n, (
            "管理库" if n in h.reg else ("插件" if n in h.plugins else "专用")
        ), sources, states


def states_match(a, p, reg):
    import controls

    return reg.get(a.client, {}).get(p.name) == str(p) and controls.connected(a.path, p)


def skill_rows(h, clients, extras):
    reg = sc.records(h)
    lib = list(library.folders(h))
    for origin, p in sorted(lib, key=lambda x: x[1].name):
        states = {c: library.status(h, c, p, reg) for c in clients}
        sources = [origin, "管理库"] + [c for c, v in states.items() if v == "开"]
        yield p, p.name, origin, sources, states
    for a in sc.scan(h, True) if extras else []:
        if a.kind == "共享" or (
            a.kind == "链接"
            and any(a.path.name == p.name and states_match(a, p, reg) for _, p in lib)
        ):
            continue
        states = {
            c: (
                ({"内置": "默认", "个人": "开·未入库", "已停用": "关·未入库"}.get(a.kind, "仅发现"))
                if c == a.client
                else "—"
            )
            for c in clients
        }
        yield a.path, a.name, a.client + " · " + a.kind, [a.client, a.kind, "只读"], states


def count(app):
    n = len(app.pending)
    app.sync.config(text=f"预览并同步  ({n})")
    if hasattr(app.sync, "_base_bg"):
        base = "#C2410C" if n else "#F3F4F6"
        hover = "#9A3412" if n else "#E5E7EB"
        fg = "#FFFFFF" if n else "#6B7280"
        app.sync._base_bg = base
        app.sync._hover_bg = hover
        app.sync.config(bg=base, fg=fg, activebackground=hover, activeforeground=fg)
    if hasattr(app, "update_badges"):
        app.update_badges()


def discard(app):
    if app.busy:
        return
    app.pending.clear()
    app.accepted.clear()
    count(app)
    app.show(app.tab)


def sync(app):
    if app.busy:
        return
    if not app.pending:
        return box.showinfo("同步", "尚未选择变更。")
    if any(k == "Plugins" for k, _, _ in app.pending):
        import plugins

        return plugins.sync(app)
    h = app.h
    skills = {(c, p): v for (kind, c, p), v in app.pending.items() if kind == "Skills"}
    services = {(k, n): v for (kind, k, n), v in app.pending.items() if kind == "MCP"}
    lines, _ = h.plan(services)
    lines = [f"MCP   {s}" for s in lines] + [
        f'Skills   {c}    {"启用" if want else "停用"}    {p.relative_to(h.root/"Skills")}'
        for (c, p), want in skills.items()
    ]
    total = len(lines)
    if any(services.values()):
        lines += [
            "",
            "仅确认可信入口。启用或更新将启动服务两次，写入前后分别检查接口，不调用业务工具。",
        ]
        for (k, n), want in services.items():
            if want:
                spec = h.reg[n]["launch"]
                lines.append(
                    h.titles[k]
                    + " · "
                    + n
                    + "\n"
                    + spec["command"]
                    + " "
                    + repr(spec.get("args", []))
                )
    accepted = frozenset(x for x in app.accepted if skills.get(x[:2]))
    if accepted:
        lines += ["", "已确认的潜在同名项（实际启用状态未核实）"] + [
            f"{c} · {p.name} · {a[1]}   {a[2]}" for c, p, a in sorted(accepted)
        ]
    win = tk.Toplevel(app.r)
    win.title("确认同步  ·  共 %d 项" % total)
    win.geometry("760x500")
    win.configure(bg="#F3F6FA")
    win.transient(app.r)
    win.grab_set()
    hdr = tk.Frame(win, bg="white", padx=18, pady=12)
    hdr.pack(fill="x")
    tk.Label(
        hdr,
        text=f"同步预览  ·  共 {total} 项变更",
        bg="white",
        fg="#142638",
        font=("Microsoft YaHei UI", 12, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        hdr,
        text="新增项将授予目标客户端相应能力。关闭技能仅撤销本端引用，原文件保留。",
        bg="white",
        fg="#5A7085",
        font=("Microsoft YaHei UI", 9),
        anchor="w",
    ).pack(fill="x", pady=(3, 0))
    tk.Frame(win, bg="#DDE5EE", height=1).pack(fill="x")

    def go():
        win.destroy()

        def complete(result):
            for key in services:
                app.health.pop(key, None)
            app.health.update(result)
            discard(app)
            app.status.config(
                text=f"已同步 {total} 项，{len(result)} 项 MCP 通过复检。请重新加载对应客户端。"
            )
            if result:
                app.report(result, "同步后兼容性复检")

        app.background(lambda: library.submit(h, skills, services, accepted), complete)
        if any(services.values()):
            app.status.config(text="正在逐端检查启动配置、握手与工具接口，写入后将重新检测…")

    foot_dlg = tk.Frame(win, bg="white", padx=18, pady=12)
    foot_dlg.pack(side="bottom", fill="x")
    tk.Frame(win, bg="#DDE5EE", height=1).pack(side="bottom", fill="x")
    ttk.Button(foot_dlg, text="确认同步", command=go).pack(side="right", padx=(8, 0))
    ttk.Button(foot_dlg, text="取消并保留选择", command=win.destroy).pack(side="right")
    from tkinter.scrolledtext import ScrolledText

    text = ScrolledText(
        win,
        font=("Microsoft YaHei UI", 10),
        padx=14,
        pady=12,
        bd=0,
        highlightthickness=1,
        highlightbackground="#DDE5EE",
    )
    text.pack(fill="both", expand=True, padx=16, pady=12)
    text.insert("end", "\n".join(lines))
    text.configure(state="disabled")


def intake(app):
    if app.busy or app.pending:
        return box.showinfo("集中入库", "请先完成或清空待同步项。")

    def ready(items):
        if not items:
            return box.showinfo("集中入库", "未发现未入库的独立个人技能。")
        if box.askyesno(
            "集中入库",
            "将备份原件并保留每个客户端的启用状态。\n\n"
            + "\n".join(a.client + "   " + a.name for a in items),
            default="no",
        ):
            app.background(lambda: library.migrate(app.h, items), lambda b: app.show(4))

    app.background(
        lambda: [
            a
            for a in sc.scan(app.h)
            if a.kind in ("个人", "已停用") and a.client in library.clients(app.h)
        ],
        ready,
    )


def show_risk(app, text, can_continue=False, info=False):
    from tkinter.scrolledtext import ScrolledText

    win = tk.Toplevel(app.r)
    win.title("技能同名检查")
    win.transient(app.r)
    win.grab_set()
    win.geometry("740x410")
    tk.Label(
        win,
        text="同名技能检查" if info else "启用前发现同名技能",
        font=("Microsoft YaHei UI", 13, "bold"),
        fg="#894711",
    ).pack(anchor="w", padx=18, pady=(14, 4))
    tk.Label(
        win,
        justify="left",
        text="互斥项无法同时启用，已有版本和内置技能会保留。\n插件缓存或通用目录中的同名项可能使用独立命名空间，是否实际启用需核实。",
    ).pack(anchor="w", padx=18)
    actions = ttk.Frame(win)
    actions.pack(side="bottom", fill="x", pady=12, padx=18)
    result = []

    def agree():
        result.append(True)
        win.destroy()

    if can_continue:
        ttk.Button(
            actions,
            text="跳过互斥项并暂存其余选择" if "互斥  ·" in text else "确认风险并暂存",
            command=agree,
        ).pack(side="right", padx=8)
    cancel = ttk.Button(actions, text="取消" if can_continue else "关闭", command=win.destroy)
    cancel.pack(side="right")
    cancel.focus_set()
    win.bind("<Escape>", lambda e: win.destroy())
    field = ScrolledText(win, wrap="char", font=("Microsoft YaHei UI", 10), padx=10, pady=8)
    field.pack(fill="both", expand=True, padx=18, pady=8)
    field.insert("end", text)
    field.configure(state="disabled")
    app.r.wait_window(win)
    return bool(result)


def page(app, ui, skills):
    h = app.h
    kind = "Skills" if skills else "MCP"
    clients = library.clients(h) if skills else [k for k in h.paths if k in h.active]
    title = lambda c: c if skills else h.titles[c]
    frame, label, button, divider = map(ui.get, ("frame", "label", "button", "divider"))
    subtle = ui["SUBTLE_BG"]
    top = frame(app.body, subtle, padx=20, pady=9)
    top.pack(fill="x")
    source, query, extras = app.filters.get(kind, ("全部来源", "", False))
    label(top, "来源", 9, ui["MUTED"], True).pack(side="left", padx=(0, 6))
    pick = ttk.Combobox(top, width=15, state="readonly")
    pick.set(source)
    pick.pack(side="left")
    label(top, "搜索", 9, ui["MUTED"], True).pack(side="left", padx=(14, 6))
    entry = ttk.Entry(top, width=22)
    entry.insert(0, query)
    entry.pack(side="left")
    button(top, "清除", lambda: (entry.delete(0, "end"), refresh()), compact=True).pack(
        side="left", padx=(6, 0)
    )
    if skills:
        button(top, "收录新技能", lambda: intake(app)).pack(side="right")

        def more():
            app.filters[kind] = ("全部来源", "", not extras)
            app.show(4)

        button(top, "仅管理库" if extras else "含内置及插件", more).pack(side="right", padx=(0, 8))
    else:
        button(top, "检测已启用 MCP", app.audit).pack(side="right")
    divider(app.body)

    foot = frame(app.body, subtle, padx=20, pady=10)
    foot.pack(side="bottom", fill="x")
    tk.Frame(app.body, bg=ui["LINE"], height=1).pack(side="bottom", fill="x")
    batch = frame(foot, subtle)
    batch.pack(fill="x")
    panel = frame(foot, subtle)
    panel.pack(fill="x", pady=(8, 0))

    table = frame(app.body, ui["WHITE"])
    table.pack(fill="both", expand=True)
    rows = {}

    def refresh(e=None):
        src, q = pick.get(), entry.get().casefold()
        app.filters[kind] = (src, entry.get(), extras)
        grid.reset(
            [
                i
                for i, (_, name, origin, sources, _) in rows.items()
                if (src == "全部来源" or src in sources) and q in (name + " " + origin).casefold()
            ]
        )

    index = {}

    def pending_skills():
        return [(t, p) for (k, t, p), v in app.pending.items() if k == "Skills" and v]

    def warnings(i, c):
        p, _, _, sources, states = rows[i]
        if not skills or "管理库" not in sources:
            return set()
        return conflicts.lookup(h, index, c, p, states[c], pending_skills())

    def details(i, c):
        p = rows[i][0]
        hits = warnings(i, c)
        if hits:
            show_risk(app, conflicts.describe(c, p, hits), False, True)

    def stage(c, want, ids=None):
        if app.busy or not clients:
            return False
        if any(k == "Plugins" for k, _, _ in app.pending):
            return box.showinfo("分批同步", "请先同步或清空插件选择。")
        selected = ids or grid.selection()
        blocked = set()
        approved = set()
        if skills and want:
            candidates = [
                (c, rows[i][0])
                for i in selected
                if rows[i][4][c] in ("关", "其他版本", "冲突") and "管理库" in rows[i][3]
            ]
            if candidates:
                for k in [k for k in index if k[0] == c]:
                    del index[k]
                index.update(conflicts.catalog(h, [c]))
                messages = []
                for i in selected:
                    p, _, _, sources, states = rows[i]
                    if (c, p) not in candidates:
                        continue
                    hits = conflicts.lookup(
                        h, index, c, p, states[c], pending_skills() + candidates
                    )
                    if not hits:
                        continue
                    messages.append(conflicts.describe(c, p, hits))
                    if any(hit[0] for hit in hits):
                        blocked.add(i)
                    else:
                        approved.update((c, p, x) for x in hits)
                if messages and not show_risk(
                    app, "\n\n".join(messages), len(candidates) > len(blocked)
                ):
                    grid.draw()
                    return False
        skipped = 0
        for i in selected:
            key, name, src, _, states = rows[i]
            state = states[c]
            op = (kind, c, key)
            if state not in ("开", "关", "开·待更新", "开·独立") or (
                state == "开·独立" and not want
            ):
                skipped += 1
                continue
            if i in blocked:
                skipped += 1
                continue
            if skills:
                app.accepted.difference_update({x for x in app.accepted if x[:2] == (c, key)})
                app.accepted.update(x for x in approved if x[:2] == (c, key))
            if (want and state == "开") or (not want and state == "关"):
                app.pending.pop(op, None)
            else:
                app.pending[op] = want
        grid.draw()
        count(app)
        app.status.config(
            text=f"待同步 {len(app.pending)} 项，本次跳过 {skipped} 项。未修改客户端。"
        )

        return False

    def display(e=None):
        ui["clear"](panel)
        ids = grid.selection()
        if len(ids) != 1:
            label(panel, f"已选 {len(ids)} 项，可使用上方批量按钮统一开关", 9, ui["MUTED"]).pack(
                anchor="w", pady=2
            )
            return
        i = ids[0]
        key, name, src, sources, states = rows[i]
        line = frame(panel, subtle)
        line.pack(fill="x")
        if skills:
            button(line, "打开目录", lambda: os.startfile(str(key)), compact=True).pack(side="right")
            peers = [
                r[0] for r in rows.values() if r[1] == name and r[0] != key and "管理库" in r[3]
            ]
            if peers and "管理库" in sources:

                def compare():
                    a, b = map(library.hashes, [key, peers[0]])
                    delta = sorted(n for n in set(a) | set(b) if a.get(n) != b.get(n))
                    box.showinfo(
                        "差异",
                        f"{key.parent.name} / {peers[0].parent.name}   {len(delta)} 个文件不同\n"
                        + "\n".join(delta[:18]),
                    )

                button(line, "版本差异", compare, compact=True).pack(side="right", padx=(0, 6))
            desc = str(key)
        elif key in h.reg:
            for t, fn in [("兼容性检测", app.check), ("编辑", app.edit), ("差异", app.detail)]:
                button(line, t, lambda f=fn: f(key), compact=True).pack(side="right", padx=(6, 0))
            checked = [x for (c, n), x in app.health.items() if n == key and x[0] is not None]
            detail = (
                f"{sum(x[0] for x in checked)}/{len(checked)} 端通过"
                if checked
                else app.results.get(key, "未检测")
            )
            desc = h.reg[key]["title"] + "  —  " + detail
        else:
            desc = "客户端专用或插件提供，保留原配置"
        label(line, desc, 9, ui["MUTED"]).pack(side="left", fill="x", expand=True)

    grid = Board(table, app, kind, clients, [title(c) for c in clients], rows, stage, display)

    if skills:
        grid.warnings = warnings
        grid.details = details
        index.update(conflicts.catalog(h, clients))
    button(batch, "全选当前", lambda: grid.selection_set(grid.ids), compact=True).pack(side="left")
    label(batch, "目标端", 9, ui["MUTED"], True).pack(side="left", padx=(12, 6))
    dest = ttk.Combobox(batch, values=[title(c) for c in clients], state="readonly", width=14)
    dest.pack(side="left")
    if clients:
        dest.current(0)
    for t, v in [("批量启用" if skills else "启用 / 更新", True), ("批量关闭", False)]:
        button(
            batch,
            t,
            lambda want=v: stage(clients[dest.current()], want) if clients else None,
            compact=True,
        ).pack(side="left", padx=(6, 0))
    button(batch, "清空待同步", lambda: discard(app), compact=True).pack(side="right")

    def finish(data):
        rows.update({str(i): r for i, r in enumerate(data)})
        opts = ["全部来源"] + sorted({x for r in data for x in r[3]})
        pick.config(values=opts)
        if pick.get() not in opts:
            pick.current(0)
        pick.bind("<<ComboboxSelected>>", refresh)
        entry.bind("<KeyRelease>", refresh)

        refresh()
        app.status.config(
            text="悬停可查看配置状态。按住 Shift 滚轮可横向浏览。同步后可能需要重启客户端。"
        )

    if skills and extras:
        app.background(lambda: list(skill_rows(h, clients, True)), finish)
    else:
        finish(list(skill_rows(h, clients, False) if skills else mcp_rows(h, clients)))
