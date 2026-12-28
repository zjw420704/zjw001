"""User-level adapters. Registration does not edit client files."""

import json, re
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox as box
import hub, skill_center as sc


def read(h):
    h.profile = h.root / "Config/clients.json"
    h.profile_bytes = hub.raw(h.profile)
    h.profiles = json.loads(
        h.profile_bytes or b'{"custom":{},"hidden":[]}', object_pairs_hook=hub.unique
    )
    h.hidden = set(h.profiles["hidden"])
    h.titles = dict(hub.TITLE)
    h.skill_dirs = {}
    for k, s in h.profiles["custom"].items():
        name = s["name"]
        if (
            not re.fullmatch(r"[\w -]{1,40}", name)
            or Path(name).is_reserved()
            or name in h.titles.values()
        ):
            raise ValueError("无效的客户端名称")
        h.titles[k] = name
        if s["mcp"]:
            h.paths[k] = Path(s["mcp"])
        if s["skills"]:
            h.skill_dirs[name] = Path(s["skills"])


def current(h):
    if hub.raw(h.profile) != h.profile_bytes:
        raise ValueError("客户端列表已改变，请重新检测")


def validate(h, name, skills, mcp):
    if (
        not re.fullmatch(r"[\w -]{1,40}", name)
        or Path(name).is_reserved()
        or name.casefold()
        in {
            x.casefold()
            for x in [
                *h.titles.values(),
                "通用目录",
                "共享库",
                "管理库",
                "全部来源",
                "插件",
                "内置",
                "只读",
                "按来源",
            ]
        }
    ):
        raise ValueError("名称重复或无效，请使用中英文、数字、空格、下划线或连字符。")
    if not skills and not mcp:
        raise ValueError("请至少指定一个 Skills 目录或 MCP 配置。")
    key = "ext_"
    roots = list(sc.roots(h).values()) + [h.root] + [p for _, p, _ in sc.readonly_roots(h)]
    if skills:
        p = Path(skills)
        if ".." in p.parts:
            raise ValueError("请使用完整绝对路径")
        sc.safe(p)
        if not p.is_absolute() or not p.is_dir() or (p / "SKILL.md").exists() or not p.name:
            raise ValueError("请选择存放多个技能的目录。")
        if p.name.lower() != "skills" and not any(
            (f / "SKILL.md").is_file() for f in p.iterdir() if not sc.link(f)
        ):
            raise ValueError("未找到技能子目录，空目录需命名为 skills。")
        if any(p == r or p in r.parents or r in p.parents for r in roots):
            raise ValueError("该目录与已登记目录或受保护目录重叠。")
        roots.append(p)
    if mcp:
        p = Path(mcp)
        if ".." in p.parts:
            raise ValueError("请使用完整绝对路径")
        sc.safe(p)
        if (
            not p.is_absolute()
            or not p.is_file()
            or p.suffix.lower() != ".json"
            or p in h.targets.values()
            or any(r in p.parents for r in roots)
        ):
            raise ValueError("请指定独立的客户端 MCP JSON 文件，不能重复登记。")
        obj = json.loads(hub.raw(p), object_pairs_hook=hub.unique)
        fields = [s for s in ("mcpServers", "servers") if isinstance(obj, dict) and s in obj]
        if (
            len(fields) != 1
            or not isinstance(obj[fields[0]], dict)
            or not all(isinstance(v, dict) for v in obj[fields[0]].values())
        ):
            raise ValueError("仅支持顶层含 mcpServers 或 servers 对象的标准 JSON。")
        if fields[0] == "servers":
            key = "extcode_"
    return key + hub.digest(name.encode())[:16], dict(name=name, skills=skills, mcp=mcp)


def save(h, entry=None, toggle=None):
    with hub.lock():
        current(h)
        data = json.loads(hub.encode(h.profiles))
        if entry:
            k, s = validate(h, *entry)
            data["custom"][k] = s
        if toggle:
            data["hidden"] = sorted(h.hidden ^ {toggle})
        sc.safe(h.profile)
        hub.atomic(h.profile, hub.encode(data), h.profile_bytes)


def guess(folder):
    d = Path(folder)
    skill = d / "skills"
    if d.name.lower() == "skills" or any(
        (p / "SKILL.md").is_file() for p in d.iterdir() if not sc.link(p)
    ):
        skill = d
        d = d.parent
    configs = [
        d / n
        for n in (
            "mcp.json",
            "mcp_config.json",
            "settings.json",
            "config.json",
            "claude_desktop_config.json",
        )
    ]
    ok = []
    for p in configs:
        if not p.is_file() or sc.link(p):
            continue
        try:
            obj = json.loads(hub.raw(p))
            if isinstance(obj, dict) and ("servers" in obj or "mcpServers" in obj):
                ok.append(p)
        except (ValueError, OSError):
            pass
    return (
        d.name.lstrip("."),
        str(skill) if skill.is_dir() else "",
        str(ok[0]) if len(ok) == 1 else "",
    )


def register(app):
    if app.pending or app.busy:
        return box.showinfo("导入", "请先完成当前任务并同步或清空选择。")
    win = tk.Toplevel(app.r)
    win.title("导入客户端目录")
    win.configure(bg="white")
    win.transient(app.r)
    win.grab_set()
    hdr = tk.Frame(win, bg="#F9FAFB", padx=20, pady=12)
    hdr.pack(fill="x")
    tk.Label(
        hdr,
        text="导入客户端目录",
        bg="#F9FAFB",
        fg="#111827",
        font=("Microsoft YaHei UI", 12, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        hdr,
        text="登记后不会立即改动客户端文件，需在对应页面另行同步。",
        bg="#F9FAFB",
        fg="#6B7280",
        font=("Microsoft YaHei UI", 9),
        anchor="w",
    ).pack(fill="x", pady=(2, 0))
    tk.Frame(win, bg="#E5E7EB", height=1).pack(fill="x")

    body = tk.Frame(win, bg="white", padx=20, pady=14)
    body.pack(fill="both", expand=True)
    body.columnconfigure(1, weight=1)
    fields = [tk.StringVar() for _ in range(3)]

    def choose():
        folder = filedialog.askdirectory(parent=win, mustexist=True)
        if folder:
            for v, t in zip(fields, guess(folder)):
                v.set(t)

    def browse(j):
        path = (
            filedialog.askdirectory(parent=win, mustexist=True)
            if j == 1
            else filedialog.askopenfilename(parent=win, filetypes=[("JSON", "*.json")])
        )
        if path:
            fields[j].set(str(Path(path)))

    def commit():
        try:
            save(app.h, entry=[x.get().strip() for x in fields])
        except Exception as e:
            return box.showerror("未登记", str(e), parent=win)
        win.destroy()
        app.refresh()

    ttk.Button(body, text="选择客户端目录并自动识别", command=choose).grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
    )
    example = app.h.home / ".example-agent"

    def hint(row, text):
        tk.Label(
            body,
            text=text,
            bg="white",
            fg="#6B7280",
            font=("Microsoft YaHei UI", 8),
            wraplength=540,
            justify="left",
            anchor="w",
        ).grid(row=row, column=1, sticky="w", pady=(2, 10))

    hint(1, f"示例目录：{example}")
    for j, (t, tip) in enumerate(
        [
            ("显示名称", "例如 Example Agent，名称应与已有客户端不同。"),
            (
                "Skills 根目录",
                f"例如 {example/'skills'}，选择存放多个技能子目录的上级目录。",
            ),
            (
                "MCP 配置文件",
                f"例如 {example/'mcp.json'}，顶层应包含 mcpServers 或 servers。",
            ),
        ]
    ):
        row = 2 + j * 2
        tk.Label(
            body,
            text=t,
            bg="white",
            fg="#111827",
            font=("Microsoft YaHei UI", 9, "bold"),
            anchor="w",
        ).grid(row=row, column=0, padx=(0, 12), pady=4, sticky="w")
        ttk.Entry(body, textvariable=fields[j], width=56).grid(row=row, column=1, sticky="ew")
        hint(row + 1, tip)
        if j:
            ttk.Button(body, text="浏览", command=lambda i=j: browse(i)).grid(
                row=row, column=2, padx=(8, 0)
            )
    tk.Frame(win, bg="#E5E7EB", height=1).pack(fill="x")
    foot = tk.Frame(win, bg="#F9FAFB", padx=20, pady=10)
    foot.pack(fill="x")
    tk.Label(
        foot,
        text="后两项至少填写一项。",
        bg="#F9FAFB",
        fg="#6B7280",
        font=("Microsoft YaHei UI", 9),
    ).pack(side="left")
    ttk.Button(foot, text="确认登记", command=commit).pack(side="right")
    ttk.Button(foot, text="取消", command=win.destroy).pack(side="right", padx=(0, 8))
