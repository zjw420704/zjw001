"""Virtualised switch matrix. Keep the label columns fixed while scrolling clients."""

import tkinter as tk
from tkinter import ttk, font


class Board(tk.Canvas):
    def __init__(self, parent, app, kind, clients, titles, rows, stage, display):
        super().__init__(
            parent,
            bg="white",
            highlightthickness=1,
            highlightbackground="#FFFFFF",
            highlightcolor="#0F766E",
            takefocus=True,
            width=20,
            height=80,
        )
        self.app, self.kind, self.clients, self.titles, self.rows = app, kind, clients, titles, rows
        self.stage, self.display = stage, display
        self.font = font.Font(family="Microsoft YaHei UI", size=10)
        self.bold = font.Font(family="Microsoft YaHei UI", size=9, weight="bold")
        self.clipped = {}
        self.rh = max(40, self.font.metrics("linespace") + 16)
        self.ids = []
        self.selected = set()
        self.anchor = 0
        self.x = self.y = 0
        self.warnings = None
        self.drag = None
        self.hover_row = None
        self.vbar = ttk.Scrollbar(parent, command=lambda *a: self.scroll(False, *a))
        self.hbar = ttk.Scrollbar(
            parent, orient="horizontal", command=lambda *a: self.scroll(True, *a)
        )
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        self.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        self.bind("<Configure>", lambda e: self.draw())
        self.bind(
            "<MouseWheel>",
            lambda e: self.scroll(bool(e.state & 1), "scroll", -3 if e.delta > 0 else 3, "units"),
        )
        self.bind("<Button-1>", self.press)
        self.bind("<B1-Motion>", self.move)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Motion>", self.hover)
        self.bind("<Leave>", self.leave)
        self.bind("<Control-a>", lambda e: self.selection_set(self.ids))
        self.bind("<Escape>", lambda e: self.cancel())
        for key, d in [("Up", -1), ("Down", 1)]:
            self.bind("<" + key + ">", lambda e, delta=d: self.step(delta))

    def selection(self):
        return [i for i in self.ids if i in self.selected]

    def selection_set(self, ids):
        self.selected = set(ids)
        self.draw()
        self.display()

    def reset(self, ids):
        self.ids = ids
        self.anchor = self.x = self.y = 0
        self.drag = None
        self.selection_set(ids[:1])

    def step(self, d):
        if not self.ids:
            return
        self.anchor = max(0, min(len(self.ids) - 1, self.anchor + d))
        self.y = max((self.anchor + 1) * self.rh - self.vh, min(self.y, self.anchor * self.rh))
        self.selection_set([self.ids[self.anchor]])

    def scroll(self, horiz, action, n, unit=None):
        if self.drag:
            return
        val, total, view = (self.x, self.tw, self.vw) if horiz else (self.y, self.th, self.vh)
        val = (
            int(float(n) * total)
            if action == "moveto"
            else val + int(n) * (view if unit == "pages" else self.rh)
        )
        if horiz:
            self.x = val
        else:
            self.y = val
        self.draw()

    def text(self, x, y, t, width, bold=False, center=False, color="#203C50"):
        f = self.bold if bold else self.font
        key = t, width, bold
        if key not in self.clipped:
            if f.measure(t) > width:
                lo, hi = 0, len(t)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if f.measure(t[:mid] + "…") <= width:
                        lo = mid
                    else:
                        hi = mid - 1
                t = t[:lo] + "…"
            if len(self.clipped) > 1400:
                self.clipped.clear()
            self.clipped[key] = t
        t = self.clipped[key]
        self.create_text(x, y, text=t, font=f, fill=color, anchor="center" if center else "w")

    def draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        r = self.rh
        self.left = min(387, max(225, int(w * 0.36)))
        self.split = int(self.left * 0.61)
        self.vw = max(1, w - self.left)
        self.vh = max(1, h - r)
        self.th = max(1, len(self.ids) * r)
        self.cw = max(
            [112, self.vw // max(1, len(self.clients))]
            + [min(235, self.bold.measure(t) + 26) for t in self.titles]
        )
        self.tw = max(1, self.cw * len(self.clients))
        self.x = max(0, min(self.x, self.tw - self.vw))
        self.y = max(0, min(self.y, self.th - self.vh))
        for bar, a, total, v in [
            (self.vbar, self.y, self.th, self.vh),
            (self.hbar, self.x, self.tw, self.vw),
        ]:
            bar.set(a / total, min(1, (a + v) / total))
            if total <= v:
                bar.grid_remove()
            else:
                bar.grid()
        self.delete("all")
        columns = [
            (c, self.left + (j + 0.5) * self.cw - self.x, t)
            for j, (c, t) in enumerate(zip(self.clients, self.titles))
            if self.left + (j + 1) * self.cw > self.left + self.x
            and self.left + j * self.cw < w + self.x
        ]
        for j in range(self.y // r, min(len(self.ids), (self.y + h) // r + 1)):
            i = self.ids[j]
            key, name, src, _, states = self.rows[i]
            y = (j + 1.5) * r - self.y
            if i in self.selected:
                bg = "#E6F4F1"
            elif i == self.hover_row:
                bg = "#F3F4F6"
            else:
                bg = "#FAFAFB" if j % 2 else "#FFFFFF"
            self.create_rectangle(0, y - r / 2, w, y + r / 2, fill=bg, outline="")
            self.create_line(0, y + r / 2 - 1, w, y + r / 2 - 1, fill="#F1F3F5")
            for c, x, t in columns:
                st = states[c]
                op = (self.kind, c, key)
                active = self.app.pending.get(op, st.startswith("开") or st == "插件提供")
                if (
                    self.kind == "MCP"
                    and (c, key) in self.app.health
                    and op not in self.app.pending
                ):
                    ok, info = self.app.health[c, key]
                    a = x - 34
                    if ok is True:
                        self.create_line(
                            a - 6, y, a - 2, y + 4, a + 6, y - 5, width=2.5, fill="#0A7E6E"
                        )
                    elif ok is False:
                        for d in (-5, 5):
                            self.create_line(a - 5, y + d, a + 5, y - d, width=2.5, fill="#C53030")
                hits = self.warnings(i, c) if self.warnings else ()
                if hits:
                    a = x - 34
                    color = "#C53030" if any(hit[0] for hit in hits) else "#B7791F"
                    self.create_polygon(a, y - 9, a - 9, y + 8, a + 9, y + 8, fill=color)
                    self.create_text(a, y + 2, text="!", fill="white", font=("Arial", 9, "bold"))
                if st not in ("开", "关", "开·待更新") and not (
                    hits and st in ("其他版本", "冲突")
                ):
                    if st.startswith("开") or st in ("插件提供", "关·配置", "关·未入库"):
                        self.pill(x, y, float(active), True)
                        self.lock(x + 31, y)
                    elif st in ("默认", "仅发现"):
                        self.lock(x, y)
                    else:
                        self.text(
                            x,
                            y,
                            {"其他版本": "◇", "读取失败": "!", "冲突": "!", "同名冲突": "!"}.get(
                                st, "—"
                            ),
                            60,
                            True,
                            True,
                            "#9C6214" if st != "—" else "#9FB0C0",
                        )
                    continue
                pos = float(active)
                if self.drag and self.drag[:2] == [i, c]:
                    pos = self.drag[4]
                self.pill(x, y, pos, False)
                if op in self.app.pending:
                    self.create_oval(
                        x + 25, y - 5, x + 35, y + 5, fill="#C2410C", outline="white", width=1.5
                    )
                elif st == "开·待更新":
                    self.text(x + 32, y, "↻", 20, True, True, "#0F766E")
            self.create_rectangle(0, y - r / 2, self.left, y + r / 2, fill=bg, outline="")
            self.create_line(0, y + r / 2 - 1, self.left, y + r / 2 - 1, fill="#F1F3F5")
            if i in self.selected:
                self.create_rectangle(0, y - r / 2, 3, y + r / 2, fill="#0F766E", outline="")
            self.text(16, y, name, self.split - 24, color="#111827")
            self.text(self.split, y, src, self.left - self.split - 8, color="#6B7280")
        self.create_rectangle(0, 0, w, r, fill="#F9FAFB", outline="")
        for c, x, t in columns:
            self.text(x, r / 2, t, self.cw - 12, True, True, color="#374151")
        self.create_rectangle(0, 0, self.left, r, fill="#F9FAFB", outline="")
        self.text(16, r / 2, "名称", 90, True, color="#374151")
        self.text(self.split, r / 2, "来源", 90, True, color="#374151")
        self.create_line(self.left, 0, self.left, h, fill="#E5E7EB")
        self.create_line(0, r - 1, w, r - 1, fill="#E5E7EB")
        if not self.ids:
            self.text(
                w / 2,
                r + 42,
                "没有匹配的条目，可点击上方「清除」重置筛选",
                w - 32,
                center=True,
                color="#6B7280",
            )

    def lock(self, x, y):
        self.create_arc(
            x - 4, y - 7, x + 4, y + 2, start=0, extent=180, style="arc", outline="#9CA3AF", width=2
        )
        self.create_rectangle(x - 5, y - 3, x + 5, y + 5, fill="#9CA3AF", outline="")

    def pill(self, x, y, pos, locked):
        col = (
            ("#7FB3AA" if pos >= 0.5 else "#D1D5DB")
            if locked
            else ("#0F766E" if pos >= 0.5 else "#9CA3AF")
        )
        self.create_rectangle(x - 11, y - 10, x + 11, y + 10, fill=col, outline="")
        for a in (x - 11, x + 11):
            self.create_oval(a - 10, y - 10, a + 10, y + 10, fill=col, outline="")
        a = x - 11 + 22 * pos
        self.create_oval(a - 7.5, y - 7.5, a + 7.5, y + 7.5, fill="white", outline="")

    def hit(self, e):
        j = (self.y + e.y - self.rh) // self.rh
        if e.y < self.rh or j < 0 or j >= len(self.ids):
            return None
        i = self.ids[j]
        n = (e.x - self.left + self.x) // self.cw
        if e.x < self.left or n >= len(self.clients):
            return i, None, 0, False
        x = self.left + (n + 0.5) * self.cw - self.x
        y = (j + 1.5) * self.rh - self.y
        c = self.clients[n]
        return (
            i,
            c,
            x,
            abs(x - e.x) <= 25
            and abs(y - e.y) <= 15
            and (
                self.rows[i][4][c] in ("开", "关", "开·待更新")
                or bool(
                    self.warnings
                    and self.rows[i][4][c] in ("其他版本", "冲突")
                    and self.warnings(i, c)
                )
            ),
        )

    def leave(self, e):
        if self.hover_row is not None:
            self.hover_row = None
            self.draw()

    def hover(self, e):
        hit = self.hit(e)
        new_hover = hit[0] if hit else None
        if new_hover != self.hover_row:
            self.hover_row = new_hover
            self.draw()
        self.config(cursor="hand2" if hit and hit[3] else "")
        if not hit:
            n = (e.x - self.left + self.x) // self.cw
            if e.y < self.rh and e.x >= self.left and 0 <= n < len(self.titles):
                self.app.status.config(text=self.titles[n])
            return
        i, c, _, _ = hit
        key, name, src, _, states = self.rows[i]
        msg = name + "   ·   " + src
        if c:
            op = self.kind, c, key
            msg += "   /   " + self.titles[self.clients.index(c)] + "   " + states[c]
            if op in self.app.pending:
                msg += "   →   " + ("启用" if self.app.pending[op] else "停用") + "（待同步）"
            if self.kind == "MCP" and (c, key) in self.app.health and op not in self.app.pending:
                msg += "   /   " + self.app.health[c, key][1]
            if self.warnings:
                hits = self.warnings(i, c)
                if hits:
                    msg += (
                        "   /   "
                        + ("互斥" if any(x[0] for x in hits) else "可能同名")
                        + " · "
                        + "、".join(sorted({x[1] for x in hits}))
                    )
                    if abs(e.x - hit[2] + 34) <= 10:
                        self.config(cursor="hand2")
        self.app.status.config(text=msg)

    def press(self, e):
        self.focus_set()
        hit = self.hit(e)
        if not hit or self.app.busy:
            return
        i, c, x, enabled = hit
        if c and self.warnings and abs(e.x - x + 34) <= 10 and self.warnings(i, c):
            self.details(i, c)
            return
        if enabled:
            key, _, _, _, states = self.rows[i]
            active = self.app.pending.get((self.kind, c, key), states[c].startswith("开"))
            self.drag = [i, c, x, e.x, float(active), active]
            return
        j = self.ids.index(i)
        if e.state & 1:
            self.selection_set(self.ids[min(j, self.anchor) : max(j, self.anchor) + 1])
        else:
            self.anchor = j
            self.selection_set(self.selected ^ {i} if e.state & 4 else [i])

    def move(self, e):
        if self.drag:
            self.drag[4] = max(0, min(1, 0.5 + (e.x - self.drag[2]) / 22))
            self.draw()

    def cancel(self):
        self.drag = None
        self.draw()

    def release(self, e):
        if not self.drag:
            return
        i, c, x, start, _, old = self.drag
        self.drag = None
        hit = self.hit(e)
        if hit and hit[0] == i and abs(e.x - x) <= self.cw / 2:
            want = not old if abs(e.x - start) < 4 else e.x > x
            if want != old:
                self.stage(c, want, [i])
        self.draw()
