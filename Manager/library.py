"""Versioned personal skill storage and reversible, validated link transactions."""

import os, re, shutil, hashlib, time, uuid
from pathlib import Path
from collections import defaultdict
import hub, controls, skill_center as sc


def clients(h):
    return [
        v
        for k, v in h.titles.items()
        if k not in h.hidden
        and v in sc.roots(h)
        and ((k in h.active and k not in h.profiles["custom"]) or sc.roots(h)[v].is_dir())
    ]


def folders(h):
    base = sc.roots(h)[sc.LIB]
    for origin in [sc.LIB, *sc.roots(h).keys() - {sc.LIB, "通用目录"}]:
        root = base if origin == sc.LIB else base / "按来源" / origin
        if not root.is_dir():
            continue
        sc.safe(root)
        for p in sorted(root.iterdir()):
            if p.name.startswith(".") or sc.link(p) or not (p / "SKILL.md").is_file():
                continue
            sc.validate_name(p.name)
            sc.safe(p / "SKILL.md")
            if sc.identity(p) != p.name:
                raise ValueError("库中名称不一致 " + str(p))
            yield origin, p


def hashes(p):
    sc.safe(p)
    out = {}
    for base, dirs, files in os.walk(p, onerror=lambda e: (_ for _ in ()).throw(e)):
        for n in dirs + files:
            if sc.link(Path(base) / n):
                raise ValueError("含嵌套链接 " + str(p))
        for n in files:
            f = Path(base) / n
            with f.open("rb") as src:
                out[f.relative_to(p).as_posix()] = hashlib.file_digest(src, "sha256").hexdigest()
    if "SKILL.md" not in out:
        raise ValueError("缺少 SKILL.md")
    return out


def backup(h):
    path = (
        h.home
        / "AI-Tools"
        / "Backups"
        / ("技能集中管理_" + time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:5])
    )
    sc.safe(path)
    path.mkdir(parents=True)
    return path


def migrate(h, items):
    with hub.lock():
        import endpoints

        endpoints.current(h)
        rs = sc.roots(h)
        path = sc.record_path(h)
        sc.safe(path)
        before = hub.raw(path)
        reg = sc.records(h)
        existing = list(folders(h))
        groups = defaultdict(list)
        for a in items:
            sc.validate_name(a.name)
            off = a.kind == "已停用"
            if (
                a.client not in clients(h)
                or a.kind not in ("个人", "已停用")
                or a.path != (controls.parked(h, a.client) if off else rs[a.client]) / a.name
                or a.name in reg.get(a.client, {})
            ):
                raise ValueError("来源冲突 " + str(a.path))
            sums = hashes(a.path)
            if any(
                re.search(
                    r"(?i)(^|/)(\.env(?!\.example$)(?:\..*)?|id_rsa|credentials\.json|.*\.(pem|key|pfx))$",
                    n,
                )
                for n in sums
            ):
                raise ValueError("含可能的凭据，保留原目录 " + str(a.path))
            if sc.identity(a.path) != a.name:
                raise ValueError("名称变更")
            groups[a.name].append((a, sums, off))
        if not groups:
            return
        b = backup(h)
        jobs = []
        published = []
        for name, group in groups.items():
            candidates = [(p, hashes(p)) for _, p in existing if p.name == name]
            for a, sums, off in group:
                dst = next((p for p, x in candidates if x == sums), None)
                if dst is None:
                    dst = rs[sc.LIB] / "按来源" / a.client / name
                    sc.safe(dst)
                    if sc.nonempty(dst):
                        raise ValueError("同来源版本已存在 " + str(dst))
                    dst.parent.mkdir(exist_ok=True, parents=True)
                    tmp = dst.with_name(".stage-" + uuid.uuid4().hex)
                    shutil.copytree(a.path, tmp, symlinks=True)
                    if hashes(tmp) != sums:
                        raise ValueError("复制校验失败")
                    published.append((tmp, dst))
                    candidates.append((dst, sums))
                jobs.append(
                    dict(
                        src=str(a.path),
                        old=str(b / a.client / name),
                        dst=str(dst),
                        off=off,
                        sha256=sums,
                    )
                )
                if not off:
                    reg.setdefault(a.client, {})[name] = str(dst)
        hub.atomic(
            b / "restore.json", hub.encode(dict(jobs=jobs, links=sc.records(h), after=reg)), None
        )
        moved = []
        ready = []
        try:
            for tmp, dst in published:
                tmp.rename(dst)
                ready.append((tmp, dst))
            for j in jobs:
                p, old, dst = map(Path, (j["src"], j["old"], j["dst"]))
                old.parent.mkdir(exist_ok=True)
                sc.safe(p)
                p.rename(old)
                moved.append((p, old, dst))
                if not j["off"]:
                    controls.publish(dst, p)
                if (
                    hashes(old) != j["sha256"]
                    or hashes(dst) != j["sha256"]
                    or (not j["off"] and not controls.connected(p, dst))
                ):
                    raise ValueError("迁移后校验失败 " + str(p))
            hub.atomic(path, hub.encode(reg), before)
        except BaseException:
            for p, old, dst in reversed(moved):
                if controls.connected(p, dst):
                    controls.detach(p, dst)
                if not sc.nonempty(p):
                    old.rename(p)
            for tmp, dst in reversed(ready):
                if not sc.link(dst):
                    dst.rename(tmp)
            raise
        return b


def status(h, c, p, reg):
    live = sc.roots(h)[c] / p.name
    if c in h.skill_dirs and not live.parent.is_dir():
        return "冲突"
    rec = reg.get(c, {}).get(p.name)
    if rec and controls.connected(live, Path(rec)):
        return "开" if Path(rec) == p else "其他版本"
    if rec or sc.nonempty(live) or sc.nonempty(controls.parked(h, c) / p.name):
        return "冲突"
    return "关"


def submit(h, skills, mcp, accepted=frozenset(), *, plugin_parts=None, plugin_commit=None):
    with hub.lock():
        import endpoints

        endpoints.current(h)
        lines, changes = h.plan(mcp)
        import compatibility

        guard = compatibility.Guard(h, mcp, changes)
        guard.run()

        def commit():
            if plugin_commit is not None:
                if changes or not plugin_parts:
                    raise ValueError("无效插件事务")
                return plugin_commit()
            if changes:
                h.commit(
                    lines, changes, verify=(lambda: guard.run(True)) if guard.expected else None
                )
            return guard.status

        if not skills:
            return commit()
        rs = sc.roots(h)
        import conflicts

        conflicts.enforce(h, skills, accepted)
        lib = {p for _, p in folders(h)}
        if plugin_parts:
            import plugins

            for folder in {p.parent.parent for p in plugin_parts}:
                if folder.parent != h.root / "Plugins":
                    raise ValueError("无效共享包位置")
                if any(want for (c, p), want in skills.items() if p.parent.parent == folder):
                    lib.update(plugins.bundle(folder)[2])
                for (c, p), want in skills.items():
                    if (
                        not want
                        and p.parent.parent == folder
                        and p in plugins.linked_parts(h, c, folder, sc.records(h))
                    ):
                        lib.add(p)
        path = sc.record_path(h)
        sc.safe(path)
        before = hub.raw(path)
        reg = sc.records(h)
        tasks = []
        seen = set()
        for (c, p), want in skills.items():
            if c not in clients(h) or p not in lib or (c, p.name) in seen:
                raise ValueError("来源无效或同一端选择了多个同名版本，请分次同步")
            seen.add((c, p.name))
            sc.safe(rs[c])
            live = rs[c] / p.name
            detaching = (
                plugin_parts and not want and p in plugins.linked_parts(h, c, p.parent.parent, reg)
            )
            if not detaching and status(h, c, p, reg) != ("关" if want else "开"):
                raise ValueError("状态变化，请重新扫描 " + str(live))
            if want:
                hashes(p)
                if rs[c].exists():
                    for f in rs[c].iterdir():
                        if (f / "SKILL.md").is_file() and sc.identity(
                            f
                        ).casefold() == p.name.casefold():
                            raise ValueError("存在同名声明 " + str(f))
                reg.setdefault(c, {})[p.name] = str(p)
            else:
                del reg[c][p.name]
            tasks.append((live, p, want))
        new = hub.encode(reg)
        b = backup(h)
        hub.atomic(
            b / "switches.json",
            hub.encode(dict(before=sc.records(h), after=reg, services=lines)),
            None,
        )
        done = []
        saved = False
        native = None
        registrations = [t for t in tasks if controls.agy_entry(t[0])]
        try:
            if registrations:
                import agy_adapter

                native = agy_adapter.apply_entries(registrations)
            for live, p, want in tasks:
                if controls.agy_entry(live):
                    continue
                if want:
                    live.parent.mkdir(parents=True, exist_ok=True)
                    sc.safe(live.parent)
                    controls.publish(p, live)
                else:
                    controls.detach(live, p)
                done.append((live, p, want))
                if want and not controls.connected(live, p):
                    raise ValueError("链接核验失败")
                if not want and sc.nonempty(live):
                    raise ValueError("停用核验失败")
            hub.atomic(path, new, before)
            saved = True
            commit()
        except BaseException as error:
            failed = []
            for file, original, written in ([(path, before, new)] if saved else []) + (
                [native] if native else []
            ):
                try:
                    hub.atomic(file, original, written)
                except Exception:
                    failed.append(str(file))
            for live, p, want in reversed(done):
                try:
                    if want and controls.connected(live, p):
                        controls.detach(live, p)
                    elif not want and not sc.nonempty(live):
                        controls.publish(p, live)
                except Exception:
                    failed.append(str(live))
            if failed:
                raise RuntimeError("外部变更阻止部分回滚，请核对 " + "、".join(failed)) from error
            raise
        return guard.status
