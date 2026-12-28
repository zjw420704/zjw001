"""Compare skill names within one destination. Never execute skill code."""

import os, re
from pathlib import Path
from collections import defaultdict
import skill_center as sc


def names(p):
    result = {p.name.casefold()}
    f = p / "SKILL.md"
    if not f.is_file() or sc.link(f):
        return result
    with f.open("r", encoding="utf-8-sig", errors="replace") as file:
        text = file.read(24000)
    front = re.match(r"^---[ \t]*\n(.*?)\n---(?:\s|$)", text, re.S)
    if front:
        match = re.search(r"""(?m)^name:\s*['"]?([\w.-]+)['"]?[ \t]*(?:#.*)?$""", front[1])
        if match:
            result.add(match[1].casefold())
    return result


def walk(base):
    stack = [base]
    while stack:
        p = stack.pop()
        with os.scandir(p) as ds:
            for ent in ds:
                if ent.is_symlink() or ent.is_junction():
                    continue
                if ent.name.casefold() == "skill.md" and ent.is_file():
                    yield p
                if ent.name not in sc.SKIP | {".venv", "node_modules"} and ent.is_dir():
                    stack.append(Path(ent.path))


def catalog(h, clients):
    index = defaultdict(set)
    roots = sc.roots(h)

    def record(c, p, kind, block):
        for name in names(p):
            index[c, name].add((block, kind, str(p)))

    for c in clients:
        root = roots[c]
        if root.is_dir():
            sc.safe(root)
            for p in root.iterdir():
                if p.name.startswith("."):
                    continue
                if (p / "SKILL.md").is_file():
                    record(c, p, "客户端目录中的技能", True)
                else:
                    index[c, p.name.casefold()].add((True, "目标路径已占用", str(p)))
        extra = [(base, kind) for target, base, kind in sc.readonly_roots(h) if target == c]
        if not any(base == root / ".system" for base, _ in extra):
            extra.append((root / ".system", "内置"))
        if c in ("Codex", "VS Code", "Gemini CLI"):
            extra.append((roots["通用目录"], "通用目录"))
        for base, kind in extra:
            if not base.is_dir() or sc.link(base):
                continue
            for p in walk(base):
                record(c, p, kind, kind == "内置")
    return index


def lookup(h, index, c, p, state, pending=()):
    if c == "Antigravity":
        import agy_adapter

        reason = agy_adapter.unsupported(p)
        if reason:
            return {(True, reason, str(p))}
    existing = sc.roots(h)[c] / p.name
    hits = set(index.get((c, p.name.casefold()), ()))
    if state == "开":
        hits = {x for x in hits if Path(x[2]) != existing}
    if state in ("其他版本", "冲突"):
        hits.add(
            (
                True,
                "已有其他版本" if state == "其他版本" else "目标路径或登记记录冲突",
                str(existing),
            )
        )
        hits.discard((True, "客户端目录中的技能", str(existing)))
    for t, other in pending:
        if c == t and other != p and other.name.casefold() == p.name.casefold():
            hits.add((True, "另一个版本已选，尚未同步", str(other)))
    return hits


def describe(c, p, hits):
    details = [f"{c}  ·  {p.name}  （{p.parent.name}）"]
    for block, kind, path in sorted(hits, reverse=True):
        details.append(("互斥" if block else "可能同名") + "  ·  " + kind + "\n" + path)
    return "\n".join(details)


def enforce(h, skills, accepted):
    enabling = [(c, p) for (c, p), v in skills.items() if v]
    if not enabling:
        return
    idx = catalog(h, {c for c, _ in enabling})
    for c, p in enabling:
        hits = lookup(h, idx, c, p, "关", enabling)
        unresolved = {x for x in hits if x[0] or (c, p, x) not in accepted}
        if unresolved:
            raise ValueError(
                "检测到同名技能，未写入。请重新检测并核对选择。\n" + describe(c, p, unresolved)
            )
