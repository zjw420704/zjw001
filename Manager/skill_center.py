"""Local Skill inventory. Never execute a skill, update a plugin, or replace a target folder."""

from pathlib import Path
import os, re, hashlib, shutil, uuid, json, _winapi
from collections import Counter
from dataclasses import dataclass
import tkinter as tk
from tkinter import messagebox as box, ttk
import hub, controls

LIB = "共享库"
SKIP = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")


def roots(h):
    custom = getattr(h, "skill_dirs", {})
    dsh_skills = h.home / ".dsh/skills"
    has_dsh_custom = dsh_skills.exists() and any(
        p.exists() and p.resolve() == dsh_skills.resolve() for p in custom.values()
    )
    return {
        **custom,
        LIB: h.root / "Skills",
        "Codex": h.home / ".codex/skills",
        "Claude Code": h.home / ".claude/skills",
        "Antigravity": h.home / ".gemini/config/skills",
        "Gemini CLI": h.home / ".gemini/skills",
        "VS Code": h.home / ".copilot/skills",
        "Cursor": h.home / ".cursor/skills",
        **({} if has_dsh_custom else {"DeepSeek Harness": dsh_skills}),
        "通用目录": h.home / ".agents/skills",
    }


def link(p):
    return p.is_symlink() or p.is_junction()


def safe(p):
    if any(link(a) for a in [p, *p.parents]) or p.resolve() != p.absolute():
        raise ValueError("检测到重定向路径，已停止写入")


def nonempty(p):
    return os.path.lexists(p) or link(p)


def inspect_dir(folder, hashes=True):
    result = {}
    for base, dirs, files in os.walk(folder, onerror=lambda e: (_ for _ in ()).throw(e)):
        for n in dirs + files:
            if link(Path(base) / n):
                raise ValueError("含链接")
        dirs[:] = [n for n in dirs if n not in SKIP]
        for name in files:
            f = Path(base) / name
            if f.suffix.lower() in (".pyc", ".pyo"):
                continue
            if not f.is_file():
                raise ValueError("特殊文件")
            if not hashes:
                result[f.relative_to(folder).as_posix()] = None
                continue
            with f.open("rb") as src:
                result[f.relative_to(folder).as_posix()] = hashlib.file_digest(
                    src, "sha256"
                ).hexdigest()
    return result


def identity(p):
    with (p / "SKILL.md").open("r", encoding="utf-8-sig", errors="replace") as f:
        text = f.read(24000)
    front = re.match(r"^---\s*\n(.*?)\n---(?:\s|$)", text, re.S)
    found = (
        re.search(r"""(?m)^name:\s*['"]?([a-zA-Z0-9_-]+)['"]?\s*$""", front[1]) if front else None
    )
    return found[1] if found else p.name


@dataclass
class Skill:
    client: str
    path: Path
    name: str
    kind: str
    state: str = ""
    sums: dict | None = None


def readonly_roots(h):
    import agy_adapter

    return [
        ("Codex", h.home / ".codex/skills/.system", "内置"),
        ("Antigravity", h.home / ".gemini/antigravity/builtin/skills", "内置"),
        *agy_adapter.active_skills(h),
        ("Codex", h.home / ".codex/plugins/cache", "插件缓存"),
        ("Claude Code", h.home / ".claude/plugins/cache", "插件缓存"),
    ]


def record_path(h):
    return h.root / "Config/skill-links.json"


def records(h):
    return json.loads(hub.raw(record_path(h)) or b"{}")


def owned(h, client, p):
    if (not controls.agy_entry(p) and not p.is_junction()) or p.is_symlink():
        return False
    dest = Path(records(h).get(client, {}).get(p.name, ""))
    if dest != roots(h)[LIB] / p.name and dest not in [
        roots(h)[LIB] / "按来源" / c / p.name for c in roots(h) if c != LIB
    ]:
        return False
    return (
        records(h).get(client, {}).get(p.name) == str(dest)
        and controls.connected(p, dest)
        and dest.is_dir()
        and not link(dest)
    )


def scan(h, extras=False):
    items = []
    for c, d in roots(h).items():
        if not d.is_dir() or link(d):
            continue
        for p in sorted(d.iterdir()):
            if p.name.startswith("."):
                continue
            if link(p):
                state = "已链接" if owned(h, c, p) else "外部链接"
                items.append(Skill(c, p, p.name, "链接", state))
                continue
            if not p.is_dir() or not (p / "SKILL.md").is_file():
                continue
            a = Skill(c, p, p.name, "共享" if c == LIB else "个人")
            try:
                safe(p)
                a.sums = inspect_dir(p, c == LIB)
                a.name = identity(p)
            except (OSError, ValueError) as e:
                a.state = "只读 · " + (str(e) if isinstance(e, ValueError) else "不可读")
            items.append(a)
    for c in roots(h):
        if c in (LIB, "通用目录"):
            continue
        d = controls.parked(h, c)
        if not d.is_dir() or link(d):
            continue
        safe(d)
        for p in sorted(d.iterdir()):
            if link(p) or not (p / "SKILL.md").is_file():
                continue
            t = Skill(c, p, p.name, "已停用", "关")
            try:
                t.sums = inspect_dir(p, False)
                t.name = identity(p)
            except (ValueError, OSError):
                t.sums = None
                t.state = "无法比对"
            items.append(t)
    groups = {}
    for t in items:
        if t.sums:
            groups.setdefault(t.name.casefold(), []).append(t)
    for g in groups.values():
        if len(g) > 1:
            for t in g:
                try:
                    t.sums = inspect_dir(t.path)
                except (OSError, ValueError):
                    t.state = "读取失败"
                    t.sums = None
            if any(not t.sums for t in g):
                for t in g:
                    t.state = "无法比对"
                continue
        identical = all(t.sums == g[0].sums for t in g)
        for t in g:
            t.state = (
                ("同名同内容" if identical else "同名有差异")
                if len(g) > 1
                else ("已入库" if t.client == LIB else "独立")
            )
    for name,source in records(h).get("Antigravity",{}).items():
        live=roots(h)["Antigravity"]/name
        if controls.connected(live,Path(source)):
            items.append(Skill("Antigravity",live,name,"链接","原生引用"))
    if extras:
        for c, base, kind in readonly_roots(h):
            if not base.exists() or link(base):
                continue
            for path, sub, files in os.walk(base):
                sub[:] = [
                    n
                    for n in sub
                    if n not in SKIP | {"node_modules", ".venv"} and not link(Path(path) / n)
                ]
                if "SKILL.md" not in files:
                    continue
                p = Path(path)
                if link(p / "SKILL.md"):
                    continue
                try:
                    name = identity(p)
                except OSError:
                    name = p.name
                items.append(Skill(c, p, name, kind, "只读"))
    return items


def validate_name(name):
    if not NAME.fullmatch(name) or Path(name).is_reserved():
        raise ValueError("技能名称不符合目录规范")


def add_library(h, a):
    with hub.lock():
        rs = roots(h)
        src = a.path
        if a.kind != "个人" or not a.sums or src.parent != rs[a.client] or a.client == LIB:
            raise ValueError("只支持完整、独立的个人技能目录")
        validate_name(a.name)
        if src.name != a.name:
            raise ValueError("目录名与技能名不一致，需先核实依赖")
        safe(src)
        safe(rs[LIB])
        dst = rs[LIB] / a.name
        if nonempty(dst):
            raise FileExistsError("共享库已有同名项，请先查看差异")
        now = inspect_dir(src)
        if a.sums != now and (any(a.sums.values()) or set(a.sums) != set(now)):
            raise ValueError("源目录已改变，请重新扫描")
        a.sums = now
        if any(
            re.search(r"(?i)(^|/)(\.env(?:\..*)?|id_rsa|credentials\.json|.*\.(pem|key|pfx))$", n)
            for n in a.sums
        ):
            raise ValueError("含可能的凭据文件，不自动复制")
        rs[LIB].mkdir(exist_ok=True)
        tmp = rs[LIB] / (".pending-" + uuid.uuid4().hex)
        tmp.mkdir()
        for rel in a.sums:
            f = src / rel
            if link(f):
                raise ValueError("链接路径已改变")
            (tmp / rel).parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(f, tmp / rel)
        if inspect_dir(tmp) != a.sums or inspect_dir(src) != a.sums:
            raise ValueError("复制校验失败，未发布")
        tmp.rename(dst)
        return dst


def attach_plan(h, a, client):
    rs = roots(h)
    if (
        client not in rs
        or client in (LIB, "通用目录")
        or a.kind != "共享"
        or not a.sums
        or a.path != rs[LIB] / a.name
    ):
        raise ValueError("请从共享库选择一个完整技能")
    validate_name(a.name)
    safe(a.path)
    safe(rs[client])
    dst = rs[client] / a.name
    if owned(h, client, dst):
        return "取消链接", dst
    if client == "Antigravity":
        import agy_adapter

        reason = agy_adapter.unsupported(a.path)
        if reason:
            raise ValueError(reason)
    if nonempty(dst) or nonempty(controls.parked(h, client) / a.name):
        raise ValueError("目标已有独立版本，保留原版本")
    if rs[client].exists():
        for child in rs[client].iterdir():
            if (
                not link(child)
                and (child / "SKILL.md").is_file()
                and not link(child / "SKILL.md")
                and identity(child).casefold() == a.name.casefold()
            ):
                raise ValueError("客户端已有不同目录的同名技能")
    if client in ("Codex", "VS Code") and nonempty(rs["通用目录"] / a.name):
        raise ValueError("通用目录已有同名技能")
    if client == "Codex" and nonempty(rs["Codex"] / ".system" / a.name):
        raise ValueError("与 Codex 内置技能同名")
    return "建立链接", dst


def change_link(h, a, client, expected):
    with hub.lock():
        action, dst = attach_plan(h, a, client)
        if expected != action or inspect_dir(a.path) != a.sums:
            raise ValueError("状态已变更，请刷新")
        f = record_path(h)
        safe(f)
        old = hub.raw(f)
        d = json.loads(old or b"{}")
        links = d.setdefault(client, {})
        if action == "建立链接":
            dst.parent.mkdir(parents=True, exist_ok=True)
            safe(dst.parent)
            if nonempty(dst):
                raise FileExistsError(dst)
            controls.publish(a.path, dst)
            if not controls.connected(dst, a.path):
                raise RuntimeError("目录联接校验失败")
            links[a.name] = str(a.path)
        else:
            if not owned(h, client, dst):
                raise ValueError("不改动外部链接")
            controls.detach(dst, a.path)
            del links[a.name]
        try:
            hub.atomic(f, hub.encode(d), old)
        except Exception:
            if action == "建立链接" and controls.connected(dst, a.path):
                controls.detach(dst, a.path)
            elif action == "取消链接" and not nonempty(dst):
                controls.publish(a.path, dst)
            raise


def diff(a, b):
    pairs = sorted(k for k in set(a.sums) | set(b.sums) if a.sums.get(k) != b.sums.get(k))
    return [
        f'{"仅右" if k not in a.sums else "仅左" if k not in b.sums else "不同"}   {k}'
        for k in pairs
    ]
