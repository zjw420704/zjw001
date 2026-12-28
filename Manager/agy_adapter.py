"""Antigravity global discovery. No plugin code is executed."""

from pathlib import Path
import json
import hub

MARKERS = ("plugin.json", ".antigravity-plugin/plugin.json", ".gemini-plugin/plugin.json")


def read(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=hub.unique)


def meta(folder):
    for name in MARKERS:
        f = folder / name
        if f.is_file():
            return read(f)
    return None


def resolve(home, base, value):
    val = value.replace("\\", "/")
    if val.startswith("//"):
        raise ValueError("仅支持本地自定义目录")
    if val.startswith("~/"):
        return home / val[2:]
    p = Path(value)
    if p.is_absolute():
        return p
    return base / p


def declared(home, config, stack=()):
    config = config.resolve()
    if config in stack or len(stack) > 20:
        raise ValueError("Antigravity 注册清单存在循环或嵌套过深")
    if not config.exists():
        return
    doc = read(config)
    base = config.parent

    def matches(p, pattern):
        pattern = pattern.replace("\\", "/")
        return p.as_posix().endswith(pattern) if "/" in pattern else p.name == pattern

    for group in ("inherits", "entries"):
        for item in doc.get(group, []):
            path = resolve(home, base, item["path"])
            if group == "inherits":
                items = declared(home, path, (*stack, config))
            else:
                items = path.iterdir() if path.is_dir() else ()
            for p in items:
                if not p.is_dir():
                    continue
                include = item.get("include_only", [])
                if include and not any(
                    matches(p, n) if group == "inherits" else p.name == n for n in include
                ):
                    continue
                if any(matches(p, n) for n in [*doc.get("exclude", []), *item.get("exclude", [])]):
                    continue
                yield p


def inventory(home):
    base = home / ".gemini/config"
    settings = base / "config.json"
    cfg = read(settings).get("plugins", {}) if settings.is_file() else {}
    seen = set()
    for folders, protected in [
        ((base / "plugins").glob("*"), False),
        ((home / ".gemini/antigravity/builtin/plugins").glob("*"), True),
        (declared(home, base / "plugins.json"), True),
    ]:
        for p in folders:
            if not p.is_dir() or p.name.startswith(".") or p.name.casefold() in seen:
                continue
            data = meta(p)
            if data is None:
                # Keep old, unmarked local skill/MCP folders visible for conflict checks only.
                if protected or not ((p / "skills").is_dir() or (p / "mcp_config.json").is_file()):
                    continue
            seen.add(p.name.casefold())
            enabled = cfg.get(p.name, {}).get("enabled", not (data or {}).get("disabled", False))
            if type(enabled) is not bool:
                raise ValueError("插件开关应为布尔值 " + p.name)
            yield p, enabled, protected, data


def active_skills(h):
    for path, on, _, _ in inventory(h.home):
        if not on:
            continue
        if path.is_junction() or path.is_symlink():
            expected = h.root / "Plugins/本机原件" / path.name
            if path.resolve() != expected:
                continue
            path = expected
        if (path / "skills").is_dir():
            yield "Antigravity", path / "skills", "插件目录"
    import skill_center as sc

    managed = sc.records(h).get("Antigravity", {})
    for path in declared(h.home, h.home / ".gemini/config/skills.json"):
        if managed.get(path.name) == str(path) and registered(
            sc.roots(h)["Antigravity"] / path.name, path
        ):
            continue
        if (path / "SKILL.md").is_file():
            yield "Antigravity", path, "显式登记"


def unsupported(p):
    f = p / "SKILL.md"
    if f.is_file():
        text = f.read_text("utf-8-sig", errors="replace")
        if (
            'Call the Skill tool with "grilling".' in text
            and "disable-model-invocation: true" in text
        ):
            return "该别名依赖 Skill 工具和 grilling，请使用 Antigravity 的 /grill-me"
    return ""


def entry(source):
    return {"path": source.parent.as_posix(), "include_only": [source.name]}


def registered(target, source):
    import skill_center as sc

    config = target.parent.with_suffix(".json")
    if source.name != target.name or sc.nonempty(target) or not (source / "SKILL.md").is_file():
        return False
    sc.safe(config)
    if not config.is_file():
        return False
    doc = read(config)
    return doc.get("entries", []).count(entry(source)) == 1 and source in declared(
        config.parents[2], config
    )


def registration_plan(tasks):
    """Stage a single allowlist change; never write an empty include_only."""
    import skill_center as sc

    config = tasks[0][0].parent.with_suffix(".json")
    sc.safe(config)
    before = hub.raw(config)
    doc = json.loads(before if before is not None else b"{}", object_pairs_hook=hub.unique)
    entries = doc.setdefault("entries", [])
    if not isinstance(entries, list):
        raise ValueError("skills.json 的 entries 不是列表")
    for target, source, want in tasks:
        if (
            target.parent.with_suffix(".json") != config
            or target.name != source.name
            or sc.nonempty(target)
        ):
            raise ValueError("技能目录已有同名入口，保留原配置")
        sc.validate_name(source.name)
        item = entry(source)
        if want:
            sc.safe(source / "SKILL.md")
            if (
                not source.is_absolute()
                or not (source / "SKILL.md").is_file()
                or sc.identity(source) != source.name
            ):
                raise ValueError("技能原件无效")
            if unsupported(source):
                raise ValueError(unsupported(source))
            if item in entries or any(
                p.name.casefold() == target.name.casefold()
                for p in declared(config.parents[2], config)
            ):
                raise ValueError("已有同名显式注册，拒绝重复接入")
            entries.append(item)
        else:
            if entries.count(item) != 1:
                raise ValueError("原生注册已变化，拒绝覆盖")
            entries.remove(item)
    after = hub.encode(doc)
    if before and before.startswith(b"\xef\xbb\xbf"):
        after = b"\xef\xbb\xbf" + after
    return config, before, after


def apply_entries(tasks):
    config, before, after = registration_plan(tasks)
    hub.atomic(config, after, before)
    try:
        live = set(declared(config.parents[2], config))
        for target, source, want in tasks:
            if (source in live) != want or registered(target, source) != want:
                raise ValueError("原生技能白名单与计划不一致，检查自定义过滤规则")
    except BaseException:
        hub.atomic(config, before, after)
        raise
    return config, before, after
