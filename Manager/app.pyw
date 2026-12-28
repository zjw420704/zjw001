"""Windows desktop client for the shared MCP registry."""

import sys, os, json, threading, ctypes, shutil, queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox as box, filedialog
import compatibility
import hub, packages, matrix, endpoints, skill_center

RAIL = "#F4F5F7"
RAIL_HOVER = "#EAECEF"
RAIL_ACTIVE = "#E6F2F0"
RAIL_MUTED = "#6B7280"
MUTED = "#6B7280"
INK = "#111827"
TEAL = "#0F766E"
TEAL_HOVER = "#0D635C"
TEAL_SOFT = "#E6F4F1"
BG = "#FFFFFF"
SUBTLE_BG = "#F9FAFB"
LINE = "#E5E7EB"
WHITE = "#FFFFFF"
WARN = "#C2410C"
WARN_HOVER = "#9A3412"
BTN_BG = "#F3F4F6"
BTN_HOVER = "#E5E7EB"
FONT = "Microsoft YaHei UI"


def label(p, t, size=10, color=INK, bold=False, **kw):
    return tk.Label(
        p,
        text=t,
        bg=p["bg"],
        fg=color,
        font=(FONT, size, "bold" if bold else "normal"),
        anchor="w",
        **kw,
    )


def button(p, t, fn, primary=False, compact=False):
    normal_bg = TEAL if primary else BTN_BG
    hover_bg = TEAL_HOVER if primary else BTN_HOVER
    normal_fg = WHITE if primary else INK
    b = tk.Button(
        p,
        text=t,
        command=fn,
        font=(FONT, 9 if compact else 10, "bold" if primary else "normal"),
        bg=normal_bg,
        fg=normal_fg,
        bd=0,
        relief="flat",
        cursor="hand2",
        activebackground=hover_bg,
        activeforeground=normal_fg,
        padx=10 if compact else 14,
        pady=4 if compact else 6,
    )
    b._base_bg = normal_bg
    b._hover_bg = hover_bg
    b.bind("<Enter>", lambda e, w=b: w.config(bg=w._hover_bg))
    b.bind("<Leave>", lambda e, w=b: w.config(bg=w._base_bg))
    return b


def frame(p, color=WHITE, **kw):
    return tk.Frame(p, bg=color, **kw)


def card(p, padx=16, pady=12, **kw):
    return tk.Frame(
        p,
        bg=WHITE,
        padx=padx,
        pady=pady,
        highlightthickness=1,
        highlightbackground=LINE,
        highlightcolor=LINE,
        **kw,
    )


def divider(p, pady=0):
    d = tk.Frame(p, bg=LINE, height=1)
    d.pack(fill="x", pady=pady)
    return d


def clear(p):
    for w in p.winfo_children():
        w.destroy()


def tree(p, cols, rows, height=8):
    box_wrap = frame(p, WHITE)
    box_wrap.pack(fill="both", expand=True)
    w = ttk.Treeview(
        box_wrap, columns=[x[0] for x in cols], show="headings", height=height, selectmode="browse"
    )
    for key, width in cols:
        w.heading(key, text=key, anchor="w")
        w.column(key, width=width, minwidth=55, anchor="w")
    bar = ttk.Scrollbar(box_wrap, command=w.yview)
    bar.pack(side="right", fill="y")
    w.configure(yscrollcommand=bar.set)
    w.pack(fill="both", expand=True)
    w.tag_configure("odd", background="#FAFAFB")
    for i, (key, data) in enumerate(rows):
        w.insert("", tk.END, iid=key, values=data, tags=("odd",) if i % 2 else ())
    return w


def choice(t):
    s = t.selection()
    if not s:
        raise ValueError("请先选择列表中的一项")
    return s[0]


class App:
    tabs = [
        "MCP 服务",
        "客户端",
        "安装与登记",
        "备份与还原",
        "技能库 Skills",
        "使用说明",
        "插件库 Plugins",
    ]
    nav_groups = [
        ("核心管理", [(0, "MCP 服务", "MCP"), (4, "技能库 Skills", "Skills"), (6, "插件库 Plugins", "Plugins")]),
        ("配置与维护", [(1, "客户端", None), (2, "安装与登记", None), (3, "备份与还原", None), (5, "使用说明", None)]),
    ]

    def __init__(self, root, model):
        self.r = root
        self.h = model
        self.tab = 0
        self.pending = {}
        self.accepted = set()
        self.filters = {}
        self.name = next(iter(model.reg), "")
        self.results = {}
        self.health = {}
        self.jobs = queue.Queue()
        self.busy = False
        root.title("AI 工具管理中心")
        root.configure(bg=WHITE)
        ww, hh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(
            f"{min(1320,ww-42)}x{min(880,hh-85)}+{max(6,(ww-1320)//2)}+{max(4,(hh-920)//2)}"
        )
        root.minsize(880, 600)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = lambda typ, val, tb: box.showerror(
            "操作未完成", str(val)[:450], parent=root
        )
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background=WHITE,
            fieldbackground=WHITE,
            rowheight=38,
            borderwidth=0,
            font=(FONT, 10),
            foreground=INK,
        )
        style.configure(
            "Treeview.Heading",
            font=(FONT, 9, "bold"),
            padding=(12, 9),
            background=SUBTLE_BG,
            foreground="#374151",
            relief="flat",
        )
        style.map(
            "Treeview", background=[("selected", TEAL_SOFT)], foreground=[("selected", TEAL)]
        )
        style.configure("TCombobox", padding=(6, 4), fieldbackground=WHITE, bordercolor=LINE)
        style.configure("TEntry", padding=(6, 4), fieldbackground=WHITE, bordercolor=LINE)
        style.configure(
            "Vertical.TScrollbar", troughcolor=SUBTLE_BG, background="#D1D5DB", borderwidth=0
        )
        style.configure(
            "Horizontal.TScrollbar", troughcolor=SUBTLE_BG, background="#D1D5DB", borderwidth=0
        )

        # Light native left rail
        side = frame(root, RAIL, width=216)
        side.pack(fill="y", side="left")
        side.pack_propagate(False)
        tk.Frame(root, bg=LINE, width=1).pack(fill="y", side="left")

        brand = frame(side, RAIL)
        brand.pack(fill="x", padx=18, pady=(20, 14))
        label(brand, "AI 工具中心", 14, INK, True).pack(fill="x")
        label(brand, "本地多端控制台", 8, RAIL_MUTED).pack(fill="x", pady=(2, 0))
        tk.Frame(side, bg=LINE, height=1).pack(fill="x", padx=14, pady=(0, 10))

        self.nav = {}
        self.nav_badges = {}
        for g_idx, (g_title, items) in enumerate(self.nav_groups):
            label(side, g_title, 8, RAIL_MUTED, True).pack(
                fill="x", padx=18, pady=(12 if g_idx else 2, 4)
            )
            for idx, title, kind in items:
                row = frame(side, RAIL)
                row.pack(fill="x", padx=8, pady=1)
                bar = tk.Frame(row, bg=RAIL, width=3)
                bar.pack(side="left", fill="y", pady=4)
                b = tk.Button(
                    row,
                    text="  " + title,
                    command=lambda j=idx: self.show(j),
                    font=(FONT, 10),
                    bg=RAIL,
                    fg="#374151",
                    bd=0,
                    relief="flat",
                    cursor="hand2",
                    anchor="w",
                    padx=8,
                    pady=8,
                    activebackground=RAIL_ACTIVE,
                    activeforeground=TEAL,
                )
                b.pack(side="left", fill="x", expand=True)
                badge = tk.Label(
                    row,
                    text="",
                    bg=RAIL,
                    fg=WARN,
                    font=(FONT, 8, "bold"),
                    padx=6,
                )
                badge.pack(side="right", padx=(0, 4))
                if kind:
                    self.nav_badges[kind] = badge

                def enter(e, j=idx, w=b, r=row, bg_lbl=badge):
                    if self.tab != j:
                        r.config(bg=RAIL_HOVER)
                        w.config(bg=RAIL_HOVER)
                        bg_lbl.config(bg=RAIL_HOVER)

                def leave(e, j=idx, w=b, r=row, bg_lbl=badge):
                    if self.tab != j:
                        r.config(bg=RAIL)
                        w.config(bg=RAIL)
                        bg_lbl.config(bg=RAIL)

                b.bind("<Enter>", enter)
                b.bind("<Leave>", leave)
                self.nav[idx] = (row, bar, b, badge)

        # Quiet rail footer summary
        tk.Frame(side, bg=LINE, height=1).pack(side="bottom", fill="x", padx=14, pady=(0, 0))
        foot_side = frame(side, RAIL, padx=16, pady=10)
        foot_side.pack(side="bottom", fill="x")
        self.side_summary = label(foot_side, "", 8, RAIL_MUTED)
        self.side_summary.pack(fill="x")

        # Main unified white workbench column
        main = frame(root, WHITE)
        main.pack(fill="both", expand=True)

        # Clean single-line workbench header
        header = tk.Frame(main, bg=WHITE, padx=22, pady=12)
        header.pack(fill="x")
        tk.Frame(main, bg=LINE, height=1).pack(fill="x")
        self.heading = label(header, "", 14, INK, True)
        self.heading.pack(side="left")
        hdr_actions = frame(header, WHITE)
        hdr_actions.pack(side="right")
        self.sync = button(hdr_actions, "预览并同步  (0)", lambda: matrix.sync(self), False)
        self.sync.config(fg=MUTED, font=(FONT, 10, "bold"))
        self.sync.pack(side="right", padx=(8, 0))
        button(hdr_actions, "自动检测", self.refresh).pack(side="right")

        # Quiet bottom status bar
        status_wrap = tk.Frame(main, bg=SUBTLE_BG)
        status_wrap.pack(side="bottom", fill="x")
        tk.Frame(status_wrap, bg=LINE, height=1).pack(fill="x")
        status_inner = frame(status_wrap, SUBTLE_BG, padx=20, pady=6)
        status_inner.pack(fill="x")
        self.status = label(status_inner, "就绪", 9, MUTED)
        self.status.pack(side="left", fill="x", expand=True)

        # Full-bleed workbench body
        self.body = frame(main, WHITE)
        self.body.pack(fill="both", expand=True)
        self._update_side_summary()
        self.show(0)
        self.timer = self.r.after(150, self.poll)
        self.r.bind(
            "<Destroy>",
            lambda e: self.r.after_cancel(self.timer) if e.widget is self.r else None,
            add="+",
        )

    def _update_side_summary(self):
        import library

        self.side_summary.config(
            text=f"已识别 MCP {len(self.h.active)} 端 / Skills {len(library.clients(self.h))} 端"
        )

    def update_badges(self):
        counts = {"MCP": 0, "Skills": 0, "Plugins": 0}
        for k, _, _ in self.pending:
            if k in counts:
                counts[k] += 1
        for kind, lbl in self.nav_badges.items():
            n = counts[kind]
            lbl.config(text=str(n) if n else "")

    def close(self):
        if self.busy:
            return box.showinfo("任务进行中", "请等待检查或安装结束。")
        if self.pending and not box.askyesno(
            "退出", "退出将放弃尚未同步的选择，是否继续？", default="no"
        ):
            return
        self.r.destroy()

    def refresh(self):
        if self.busy:
            return
        if self.pending:
            return box.showinfo("自动检测", "请先同步或清空待同步项。")
        self.h = hub.Hub(self.h.root, self.h.home, self.h.appdata)
        self.results.clear()
        self.health.clear()
        self._update_side_summary()
        self.show(self.tab)
        import library

        self.status.config(
            text=f"已检测到 {len(self.h.active)} 个 MCP 客户端、{len(library.clients(self.h))} 个 Skills 客户端。"
        )

    def show(self, i):
        if self.busy:
            return
        self.tab = i
        for j, (row, bar, b, badge) in self.nav.items():
            active = i == j
            bg = RAIL_ACTIVE if active else RAIL
            row.config(bg=bg)
            bar.config(bg=TEAL if active else RAIL)
            b.config(
                bg=bg,
                fg=TEAL if active else "#374151",
                font=(FONT, 10, "bold" if active else "normal"),
            )
            badge.config(bg=bg)
        self.heading.config(text=self.tabs[i])
        clear(self.body)
        [
            self.overview,
            self.clients,
            self.manage,
            self.history,
            self.skill_page,
            self.guide,
            self.plugin_page,
        ][i]()

    def plugin_page(self):
        import plugins

        plugins.page(self, globals())

    def skill_page(self):
        matrix.page(self, globals(), True)

    def overview(self):
        matrix.page(self, globals(), False)

    def detail(self, n):
        h = self.h
        lines = []
        for k in h.paths:
            if k not in h.active:
                continue
            state = h.state(k, n)
            current = h.live[k].get(n)
            d = hub.native(k, h.reg[n]["launch"])
            detail = ""
            if isinstance(current, dict):
                detail = (
                    "  ·  不同字段 "
                    + ", ".join(
                        sorted(t for t in set(current) | set(d) if current.get(t) != d.get(t))
                    )
                    if current != d
                    else "  ·  一致"
                )
            lines.append(h.titles[k] + "   " + state + detail)
        box.showinfo(
            "服务配置 · " + n,
            "\n".join(lines) + "\n\n同名冲突、插件提供及外部改动会保留原设置，不自动覆盖。",
        )

    def confirm(self, plan):
        if self.busy:
            return
        if self.pending:
            return box.showinfo("待同步", "请先同步或清空已选项。")
        lines, changes = plan
        if not changes:
            return box.showinfo("无需同步", "未发现需要提交的配置变化。")
        body = (
            "\n".join(lines)
            + "\n\n写入以下文件\n"
            + "\n".join(str(self.h.targets[k]) for k in changes)
        )
        if box.askyesno(
            "确认本次变更",
            body + "\n\n将先加密备份。新增服务会授予目标客户端相应的工具调用能力。",
            default="no",
        ):
            self.h.commit(lines, changes)
            self.health.clear()
            self.show(self.tab)
            self.status.config(text="已备份并写入，客户端可能需要重启才能生效。")

    def background(self, fn, finished):
        if self.busy:
            return
        import gc

        gc.collect()  # Release destroyed Tk variable cycles on the UI thread.
        self.busy = True
        self.status.config(text="正在处理，请稍候…")

        def go():
            try:
                self.jobs.put((finished, fn(), None))
            except Exception as e:
                self.jobs.put((finished, None, e))

        threading.Thread(target=go, daemon=True).start()

    def poll(self):
        self.timer = self.r.after(160, self.poll)
        if self.jobs.empty():
            return
        fn, result, error = self.jobs.get()
        self.busy = False
        if error:
            self.status.config(text="操作未完成，请检查环境及服务入口。")
            while hasattr(error, "exceptions"):
                error = error.exceptions[0]
            box.showerror("未完成", str(error)[:300] or type(error).__name__)
        else:
            self.status.config(text="操作完成。")
            fn(result)

    def report(self, results, title):
        from tkinter.scrolledtext import ScrolledText

        win = tk.Toplevel(self.r)
        win.title(title)
        win.geometry("805x450")
        win.transient(self.r)
        win.grab_set()
        good = sum(v[0] is True for v in results.values())
        bad = sum(v[0] is False for v in results.values())
        tk.Label(
            win,
            text=f"通过 {good}    失败 {bad}    跳过 {len(results)-good-bad}",
            font=(FONT, 12, "bold"),
            pady=12,
        ).pack()
        ttk.Button(win, text="关闭", command=win.destroy).pack(side="bottom", pady=10)
        tk.Label(win, text="检测范围为客户端配置及 MCP 工具声明，未执行实际业务调用。").pack(
            side="bottom"
        )
        text = ScrolledText(win, font=(FONT, 10), wrap="word", padx=12, pady=10)
        text.pack(fill="both", expand=True, padx=14, pady=5)
        for (k, n), (ok, info) in results.items():
            state = {True: "通过", False: "失败", None: "跳过"}[ok]
            text.tag_configure(state, foreground={True: TEAL, False: "#BA412E", None: MUTED}[ok])
            text.insert("end", state + "    " + self.h.titles[k] + "    /    " + n + "\n", state)
            text.insert("end", info + "\n\n")
        text.configure(state="disabled")

    def audit(self, only=None):
        if self.busy:
            return
        h = self.h
        targets = [
            (k, n)
            for k in h.paths
            if k in h.active
            for n in h.reg
            if (not only or only == n) and h.state(k, n) in ("已接入", "待更新")
        ]
        if not targets:
            return box.showinfo("检测", "未发现可检测的受管服务。")
        if not box.askyesno(
            "逐端兼容性检测",
            f"将按现有配置启动 {len(targets)} 个受管服务实例，依次读取工具声明。仅检测可信程序，不调用业务工具。\n插件及客户端专用服务不启动。",
            default="no",
        ):
            return

        def finish(result):
            if not only:
                self.health.clear()
            self.health.update(result)
            self.show(0)
            self.report(result, "已启用 MCP 兼容性")

        self.background(lambda: compatibility.inspect_live(h, only), finish)
        self.status.config(text="正在检查各客户端的实际配置与 MCP 工具接口…")

    def check(self, n):
        if any(self.h.state(k, n) in ("已接入", "待更新") for k in self.h.active):
            return self.audit(n)
        spec = self.h.reg[n]["launch"]
        if not box.askyesno(
            "共享库自检",
            f"该服务尚无受管实例。是否启动共享库入口并读取工具声明？\n{spec['command']}\n{spec.get('args',[])}",
            default="no",
        ):
            return

        def done(result):
            self.results[n] = "共享库通过 · " + str(len(result["names"]))
            self.show(0)
            box.showinfo(
                n + " · 仅共享库",
                compatibility.summary(result) + "\n" + "\n".join(result["names"][:25]),
            )

        self.background(lambda: compatibility.probe(spec), done)

    def clients(self):
        h = self.h
        head = frame(self.body, SUBTLE_BG, padx=20, pady=10)
        head.pack(fill="x")
        button(head, "导入客户端目录", lambda: endpoints.register(self)).pack(side="right")
        label(head, "自动识别常见客户端目录；隐藏某端不会改动其配置文件。", 9, MUTED).pack(
            side="left"
        )
        divider(self.body)
        rows = []
        roots = skill_center.roots(h)
        for k, name in h.titles.items():
            p = h.paths.get(k)
            d = roots.get(name)
            state = (
                "已隐藏"
                if k in h.hidden
                else (
                    "解析失败"
                    if k in h.errors
                    else "已识别" if k in h.active or (d and d.is_dir()) else "未检测到"
                )
            )
            rows.append(
                (
                    k,
                    [
                        name,
                        state,
                        "已有配置" if p and p.exists() else "—",
                        "已有目录" if d and d.is_dir() else "—",
                        ", ".join(h.live.get(k, {})) or "—",
                    ],
                )
            )
        t = tree(
            self.body,
            [("客户端", 145), ("状态", 102), ("MCP", 100), ("Skills", 100), ("配置中的服务", 285)],
            rows,
            7,
        )
        divider(self.body)
        detail = frame(self.body, SUBTLE_BG, padx=20, pady=12)
        detail.pack(fill="x")

        def display(e=None):
            if not t.selection():
                return
            k = choice(t)
            clear(detail)
            info = frame(detail, SUBTLE_BG)
            info.pack(fill="x")
            if k in h.paths:
                label(info, "MCP 路径：  " + str(h.paths[k]), 9, INK, True, wraplength=740).pack(
                    fill="x"
                )
            if h.titles[k] in roots:
                label(
                    info,
                    "Skills 路径：  " + str(roots[h.titles[k]]),
                    9,
                    INK,
                    True,
                    wraplength=740,
                ).pack(fill="x", pady=(3, 0))
            desc = h.errors.get(k) or (
                "另有插件声明：" + ", ".join(sorted(h.plugins))
                if k == "agy"
                else "未在共享目录登记的服务不会自动同步。"
            )
            label(info, desc, 9, MUTED, wraplength=740, justify="left").pack(fill="x", pady=(5, 0))
            bar_act = frame(detail, SUBTLE_BG)
            bar_act.pack(fill="x", pady=(10, 0))

            def toggle():
                if self.pending or self.busy:
                    return box.showinfo("客户端", "请先完成同步或清空选择。")
                endpoints.save(h, toggle=k)
                self.refresh()

            button(bar_act, "恢复显示" if k in h.hidden else "隐藏此端", toggle).pack(side="right")
            if k in h.paths:
                button(bar_act, "导入已有服务", lambda: self.import_service(k)).pack(side="left")
            button(bar_act, "查看运行环境", self.environment).pack(side="left", padx=8)

        t.bind("<<TreeviewSelect>>", display)
        t.selection_set("codex")

    def import_service(self, k):
        from tkinter.simpledialog import askstring

        candidates = [
            n for n, v in self.h.live[k].items() if hub.portable(v) and n not in self.h.reg
        ]
        if not candidates:
            return box.showinfo(
                "没有可导入项", "已登记、包含密钥字段、具有工具限制或客户端专用设置的项目已排除。"
            )
        n = askstring("导入到目录", "输入要导入的服务名\n" + ", ".join(candidates))
        if n in candidates:
            self.edit(None, n, self.h.live[k][n])

    def environment(self):
        text = "\n".join(
            n + "   " + str(x or "未找到")
            for n, x in [
                ("Python", hub.PY),
                ("Node.js", shutil.which("node")),
                ("npm", shutil.which("npm")),
                ("MCP SDK", hub.version("mcp")),
            ]
        )
        text += "\n\n" + "\n".join(
            n + "    " + hub.dependency(s["launch"]) + "    " + hub.version(n)
            for n, s in self.h.reg.items()
        )
        box.showinfo(
            "运行环境与启动器",
            text + "\n\n包版本来自管理器的 Python 环境，服务能否启动以连接测试为准。",
        )

    def manage(self):
        wrap = frame(self.body, WHITE, padx=24, pady=20)
        wrap.pack(fill="both", expand=True)
        label(wrap, "登记本地程序", 12, INK, True).pack(fill="x")
        label(
            wrap,
            "使用本地 stdio 与绝对路径启动；服务日志写入 stderr，stdout 仅输出协议消息。",
            9,
            MUTED,
        ).pack(fill="x", pady=(4, 12))
        actions = frame(wrap)
        actions.pack(fill="x")
        button(actions, "登记本地 MCP", lambda: self.edit(None), True).pack(side="left")
        button(
            actions,
            "共享接入规范",
            lambda: box.showinfo("本机 MCP 共享接入规范", compatibility.RULES),
        ).pack(side="left", padx=8)

        divider(wrap, pady=20)
        label(wrap, "安装隔离环境", 12, INK, True).pack(fill="x")
        label(
            wrap, "从 pip 或 npm 注册表安装到独立版本目录，不改动现有环境。", 9, MUTED
        ).pack(fill="x", pady=(4, 12))
        form = frame(wrap)
        form.pack(anchor="w")
        vs = [tk.StringVar(value=x) for x in ["pip", "", "", ""]]
        for i, s in enumerate(["来源", "包名", "命令入口", "版本号（可选）"]):
            label(form, s, 10, INK).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 18))
            e = (
                ttk.Combobox(
                    form, values=["pip", "npm"], textvariable=vs[i], state="readonly", width=36
                )
                if i == 0
                else ttk.Entry(form, textvariable=vs[i], width=39)
            )
            e.grid(row=i, column=1, sticky="w", ipady=2, pady=6)

        def install():
            vals = [v.get().strip() for v in vs]
            packages.validate(*vals)
            kind, name, entry, version = vals
            if not box.askyesno(
                "安装确认",
                f'将从 {kind} 安装 {name} {version or "最新版"} 及其依赖。只安装可信软件包。\n\n不会自动启用到任何客户端。',
                default="no",
            ):
                return
            self.background(
                lambda: packages.install(*vals),
                lambda spec: self.edit(entry if entry in self.h.reg else None, entry, spec),
            )

        act2 = frame(wrap)
        act2.pack(fill="x", pady=(14, 0))
        button(act2, "安装并检查入口", install).pack(side="left")
        label(act2, "安装后核对启动参数并保存到目录，再按需同步。", 9, MUTED).pack(
            side="left", padx=14
        )

    def edit(self, n, suggestion="", spec=None):
        if self.busy:
            return
        obj = self.h.reg.get(n, {})
        spec = spec or obj.get("launch", {"command": "", "args": []})
        win = tk.Toplevel(self.r)
        win.title("登记服务" if not n else "编辑 " + n)
        win.geometry("700x520")
        win.configure(bg=WHITE)
        win.transient(self.r)
        hdr = frame(win, SUBTLE_BG, padx=20, pady=12)
        hdr.pack(fill="x")
        label(hdr, "登记本地 MCP 服务" if not n else "编辑服务 " + n, 12, INK, True).pack(fill="x")
        label(hdr, "仅填写本地 stdio 启动配置，不要包含密钥或口令。", 9, MUTED).pack(
            fill="x", pady=(2, 0)
        )
        divider(win)
        pane = frame(win, WHITE, padx=20, pady=14)
        pane.pack(fill="both", expand=True)
        name = tk.StringVar(value=n or suggestion)
        title = tk.StringVar(value=obj.get("title", ""))
        for i, (k, v) in enumerate([("服务名称", name), ("用途说明", title)]):
            label(pane, k, 9, MUTED, True).pack(fill="x")
            ttk.Entry(pane, textvariable=v, state="readonly" if n and not i else "normal").pack(
                fill="x", ipady=3, pady=(3, 10)
            )
        label(pane, "启动配置（JSON）", 9, MUTED, True).pack(fill="x")
        label(
            pane,
            '示例：{"command":"D:/Python/python.exe","args":["D:/Tools/server.py"]}',
            8,
            MUTED,
        ).pack(fill="x", pady=(2, 4))
        tx = tk.Text(
            pane,
            font=("Consolas", 10),
            wrap="word",
            height=10,
            bd=0,
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=TEAL,
            padx=10,
            pady=8,
        )
        tx.pack(fill="both", expand=True, pady=(2, 4))
        tx.insert("1.0", json.dumps(spec, indent=2, ensure_ascii=False))

        def choose():
            fn = filedialog.askopenfilename(parent=win, title="选择启动程序")
            if fn:
                data = json.loads(tx.get("1.0", "end"))
                data["command"] = str(Path(fn))
                tx.delete("1.0", "end")
                tx.insert("1.0", json.dumps(data, indent=2, ensure_ascii=False))

        def save():
            if self.pending:
                return box.showinfo("待同步", "请先同步或清空已选项。")
            identifier = name.get().strip()
            s = json.loads(tx.get("1.0", "end"), object_pairs_hook=hub.unique)
            s = compatibility.canonical(s)
            self.h.edit(identifier, title.get().strip(), s, bool(n))
            win.destroy()
            self.name = identifier
            self.results.pop(identifier, None)
            self.health = {k: v for k, v in self.health.items() if k[1] != identifier}
            changes = self.h.updates(identifier)
            self.pending.update(changes)
            matrix.count(self)
            self.show(0)
            self.status.config(text="已保存到共享目录，尚未修改客户端。")
            if changes:
                self.status.config(
                    text=f"已选择 {len(changes)} 个已授权客户端，请预览并同步。"
                )
                matrix.sync(self)

        divider(win)
        foot = frame(win, SUBTLE_BG, padx=20, pady=10)
        foot.pack(fill="x")
        button(foot, "选择启动程序", choose).pack(side="left")
        button(foot, "保存到目录", save, True).pack(side="right")
        win.grab_set()

    def history(self):
        h = self.h
        files = {p.stem: p for p in h.history()}
        head = frame(self.body, SUBTLE_BG, padx=20, pady=10)
        head.pack(fill="x")
        label(
            head,
            "每次写入前使用当前 Windows 账户加密备份；检测到后续改动时拒绝还原。",
            9,
            MUTED,
        ).pack(fill="x")
        divider(self.body)
        rows = [
            (k, [k[:15], "  /  ".join(json.loads(p.read_bytes())["summary"])])
            for k, p in files.items()
        ]
        if not rows:
            p = frame(self.body, WHITE, padx=24, pady=36)
            p.pack(fill="both", expand=True)
            label(p, "暂无写入记录", 12, INK, True).pack(anchor="w")
            label(p, "执行任意一次同步后，备份会出现在这里并支持一键预览还原。", 9, MUTED).pack(
                anchor="w", pady=(6, 0)
            )
            return
        t = tree(self.body, [("时间", 190), ("变更内容", 500)], rows)
        divider(self.body)
        foot = frame(self.body, SUBTLE_BG, padx=20, pady=10)
        foot.pack(fill="x")
        button(
            foot, "预览还原", lambda: self.confirm(h.rollback_plan(files[choice(t)])), True
        ).pack(side="right")

    def guide(self):
        wrap = frame(self.body, WHITE)
        wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(wrap, bg=WHITE, highlightthickness=0)
        vbar = ttk.Scrollbar(wrap, command=canvas.yview)
        canvas.configure(yscrollcommand=vbar.set)
        vbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = frame(canvas, WHITE, padx=24, pady=18)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.bind(
            "<Configure>", lambda e: canvas.itemconfigure(win_id, width=max(320, e.width))
        )
        canvas.bind(
            "<MouseWheel>",
            lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"),
        )
        items = [
            (
                "共享安装与配置",
                "在矩阵中点击或拖动滑块，多选后可批量切换。新增客户端可自动检测或在客户端页导入目录。MCP 与 Skills 共用待同步清单，点击右上角预览并同步后生效。",
            ),
            (
                "差异与安全边界",
                "同名不同配置、外部修改以及插件自带的服务会保留原状。仅处理用户级本地 stdio 服务，带注释的 JSON、密钥和专用限制配置不自动迁移。",
            ),
            (
                "连接与协议检测",
                "启用时自动预检，写入后复检，异常时尝试回滚。表格勾号表示协议通过，叉号表示失败，悬停可查看检测范围。仅检测受管入口。",
            ),
            (
                "加密备份与还原",
                "备份使用当前 Windows 账户解密。回滚前会核对客户端文件是否发生后续改动，确认一致后才会还原。同步或还原后请重启对应客户端。",
            ),
            (
                "技能与管理目录",
                str(self.h.root)
                + " 下 Skills 按来源保留不同版本。Antigravity 使用 skills.json 白名单，其他端使用目录联接。关闭仅撤销本端引用，修改原件后请新建会话。同名版本先关闭旧版并同步，再开启新版。个人原件与开关记录保存在用户目录 AI-Tools/Backups。",
            ),
        ]
        for idx, (head, desc) in enumerate(items):
            if idx:
                divider(inner, pady=12)
            label(inner, head, 10, INK, True).pack(fill="x", pady=(0, 4))
            label(inner, desc, 9, MUTED, wraplength=760, justify="left").pack(fill="x")
        divider(inner, pady=14)
        button(inner, "打开管理目录", lambda: os.startfile(str(self.h.root))).pack(anchor="w")


if __name__ == "__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    r = tk.Tk()
    try:
        App(r, hub.Hub())
    except Exception as e:
        r.withdraw()
        box.showerror("启动失败", str(e))
        raise
    r.mainloop()
