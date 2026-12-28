"""Shared switches and reversible personal-skill operations. No changes to provider-managed skills."""

import os, tkinter as tk, _winapi
from pathlib import Path
from datetime import datetime
import hub


def switch(parent, title, value, action, enabled=True, detail=""):
    bg = parent["bg"]
    widget = tk.Frame(
        parent,
        bg=bg,
        cursor="hand2" if enabled else "arrow",
        takefocus=enabled,
        highlightthickness=1,
        highlightbackground=bg,
        highlightcolor="#287FB7",
    )
    canvas = tk.Canvas(widget, bg=bg, width=54, height=30, highlightthickness=0)
    canvas.pack(side="left", padx=(2, 4), pady=4)
    caption = tk.Label(widget, bg=bg, font=("Microsoft YaHei UI", 10), anchor="w")
    caption.pack(side="left", padx=(0, 5))

    def paint():
        active = value.get()
        color = ("#087968" if active else "#75869A") if enabled else "#C2CBD4"
        canvas.delete("all")
        canvas.create_rectangle(15, 2, 39, 28, fill=color, outline="")
        for x in [15, 39]:
            canvas.create_oval(x - 13, 2, x + 13, 28, fill=color, outline="")
        x = 39 if active else 15
        canvas.create_oval(x - 10, 5, x + 10, 25, fill="white", outline="")
        state = detail if not enabled else ("开" if active else "关")
        caption.config(
            text=title + "  " + state,
            fg=("#07695D" if active else "#435870") if enabled else "#69798D",
        )

    def toggle(event=None):
        if enabled:
            result = action(not value.get())
            if result and widget.winfo_exists():
                value.set(not value.get())
                paint()
        return "break"

    if enabled:
        for w in [widget, canvas, caption]:
            w.bind("<Button-1>", toggle)
        for seq in ["<space>", "<Return>"]:
            widget.bind(seq, toggle)

    def release(event):
        if event.widget is widget:
            widget.invoke = None
            widget.value = None

    widget.bind("<Destroy>", release)
    widget.invoke = toggle
    widget.value = value
    paint()
    return widget


def parked(h, client):
    return h.home / "AI-Tools" / "Disabled" / client


def toggle_personal(h, a):
    import skill_center as sc

    with hub.lock():
        source = a.path
        rs = sc.roots(h)
        if (
            a.client not in rs
            or a.client in (sc.LIB, "通用目录")
            or a.kind not in ("个人", "已停用")
            or not a.sums
        ):
            raise ValueError("仅管理独立个人技能")
        sc.validate_name(a.name)
        live = rs[a.client] / a.name
        off = parked(h, a.client) / a.name
        expected, target = (live, off) if a.kind == "个人" else (off, live)
        if source != expected:
            raise ValueError("技能路径与名称不符")
        sc.safe(source)
        sc.safe(target)
        if sc.nonempty(target) or sc.identity(source) != a.name:
            raise ValueError("路径冲突或技能已变化，请刷新")
        if a.kind == "已停用" and target.parent.exists():
            for p in target.parent.iterdir():
                if (
                    not sc.link(p)
                    and (p / "SKILL.md").is_file()
                    and not sc.link(p / "SKILL.md")
                    and sc.identity(p).casefold() == a.name.casefold()
                ):
                    raise ValueError("客户端已有同名技能")
        before = sc.inspect_dir(source)
        if a.sums != before and (any(a.sums.values()) or set(before) != set(a.sums)):
            raise ValueError("技能已变化，请重新扫描")
        target.parent.mkdir(parents=True, exist_ok=True)
        sc.safe(target.parent)
        source.rename(target)
        try:
            if sc.inspect_dir(target) != before:
                raise ValueError("开关切换后校验不符")
        except BaseException:
            target.rename(source)
            raise


def create_link(source, target):
    # A denied reparse operation can leave an empty directory. Stage it off the final name.
    import uuid

    stage = target.with_name(".link-" + uuid.uuid4().hex)
    try:
        _winapi.CreateJunction(str(source), str(stage))
        if not stage.is_junction() or stage.resolve() != source:
            raise RuntimeError("联接校验失败")
        stage.rename(target)
    finally:
        if stage.is_junction() and stage.resolve() == source:
            os.rmdir(stage)
        elif (
            stage.is_dir()
            and not stage.is_symlink()
            and not stage.is_junction()
            and not any(stage.iterdir())
        ):
            stage.rmdir()


def merge(h, items):
    """Require complete, identical physical folders and an empty library slot."""
    import skill_center as sc

    with hub.lock():
        clients = [a.client for a in items]
        if len(set(clients)) != len(items) or len(items) < 2:
            raise ValueError("至少需要两个不同来源")
        name = items[0].name
        sc.validate_name(name)
        rs = sc.roots(h)
        dst = rs[sc.LIB] / name
        sc.safe(dst)
        if sc.nonempty(dst):
            raise ValueError("共享库已有同名项")
        sums = items[0].sums
        if not sums or not all(sums.values()):
            raise ValueError("请先完成文件比对")
        links = sc.record_path(h)
        sc.safe(links)
        prev = hub.raw(links)
        registry = sc.records(h)
        for a in items:
            if (
                a.kind != "个人"
                or a.client in (sc.LIB, "通用目录")
                or a.name != name
                or a.path != rs[a.client] / name
                or a.sums != sums
                or name in registry.get(a.client, {})
            ):
                raise ValueError("只允许同名同内容的独立个人技能")
            sc.safe(a.path)
            if sc.identity(a.path) != name or sc.inspect_dir(a.path) != sums:
                raise ValueError("两端内容已变化，拒绝统一")
            if any(
                p.is_file() and p.relative_to(a.path).as_posix() not in sums
                for p in a.path.rglob("*")
            ):
                raise ValueError("包含未纳入比对的文件，拒绝自动合并")
            if sc.nonempty(parked(h, a.client) / name):
                raise ValueError("存在停用副本")
        backup = (
            h.home
            / "AI-Tools"
            / "Backups"
            / ("个人技能_" + name + "_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
        )
        sc.safe(backup)
        backup.mkdir(parents=True)
        hub.atomic(
            backup / "restore.json",
            hub.encode(
                {
                    "name": name,
                    "targets": {a.client: str(a.path) for a in items},
                    "shared": str(dst),
                    "sha256": sums,
                }
            ),
            None,
        )
        moved = []
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.parent / (".staging-" + backup.name)
            tmp.mkdir()
            for rel in sums:
                f = items[0].path / rel
                sc.safe(f)
                t = tmp / rel
                t.parent.mkdir(parents=True, exist_ok=True)
                sc.shutil.copy2(f, t)
            if sc.inspect_dir(tmp) != sums:
                raise ValueError("入库校验失败")
            tmp.rename(dst)
            for a in items:
                old = backup / a.client / name
                old.parent.mkdir()
                a.path.rename(old)
                moved.append((a.path, old))
                if sc.inspect_dir(old) != sums:
                    raise ValueError("原件复验失败")
                publish(dst, a.path)
                if not connected(a.path, dst) or sc.inspect_dir(dst) != sums:
                    raise ValueError("共享路径校验失败")
                registry.setdefault(a.client, {})[name] = str(dst)
            hub.atomic(links, hub.encode(registry), prev)
        except BaseException:
            for path, old in reversed(moved):
                if connected(path, dst):
                    detach(path, dst)
                if not sc.nonempty(path):
                    old.rename(path)
            if dst.is_dir() and not sc.link(dst) and sc.inspect_dir(dst) == sums:
                dst.rename(tmp)
            raise
        return backup


def agy_entry(p):
    return tuple(x.casefold() for x in p.parent.parts[-3:]) == (".gemini", "config", "skills")


def connected(target, source):
    if agy_entry(target):
        import agy_adapter

        return agy_adapter.registered(target, source)
    return target.is_junction() and target.resolve() == source and (target / "SKILL.md").is_file()


def publish(source, target):
    if agy_entry(target):
        import agy_adapter

        agy_adapter.apply_entries([(target, source, True)])
    else:
        create_link(source, target)


def detach(target, source):
    import skill_center as sc

    sc.safe(target.parent)
    if not connected(target, source):
        raise ValueError("技能入口已变化，保留原配置")
    if agy_entry(target):
        import agy_adapter

        agy_adapter.apply_entries([(target, source, False)])
    else:
        os.rmdir(target)
