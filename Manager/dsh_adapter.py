"""DeepSeek Harness (DSH) Cordis YAML patch adapter for @deepseek-ai/dsh-mcp-client."""

from __future__ import annotations
import re
from pathlib import Path
import yaml

PLUGIN_NAME = "@deepseek-ai/dsh-mcp-client"
BEGIN_MARKER = "# BEGIN ai-tools-manager mcp"
END_MARKER = "# END ai-tools-manager mcp"
SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MANAGED_ID_PREFIX = "ai-tools-mcp-"


class _DshLoader(yaml.SafeLoader):
    """Safe YAML loader that tolerates Cordis !!js tags without executing them."""


def _js_tag(loader, node):
    if isinstance(node, yaml.ScalarNode):
        return f"!!js {loader.construct_scalar(node)}"
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return None


_DshLoader.add_constructor("tag:yaml.org,2002:js", _js_tag)
_DshLoader.add_constructor("!js", _js_tag)


def is_dsh(k: str) -> bool:
    return k == "dsh" or k.startswith("dsh_")


def dsh_home(home: Path) -> Path:
    return home / ".dsh"


def profiles(home: Path) -> list[tuple[str, str, Path]]:
    """Discover local DSH profiles under ~/.dsh/profiles/*/cordis.patch.yml."""
    root = dsh_home(home) / "profiles"
    if not root.is_dir():
        return []
    found = []
    for p in sorted(root.iterdir()):
        if not p.is_dir() or p.name.startswith(".") or p.name == "node_modules":
            continue
        patch = p / "cordis.patch.yml"
        if patch.is_file() or (p / "cordis.yml").is_file():
            found.append((f"dsh_{p.name}", f"DSH ({p.name})", patch))
    return found


def _iter_entries(doc):
    """Yield plugin entry dicts from top-level items and nested insert lists."""
    if not isinstance(doc, list):
        return
    for item in doc:
        if not isinstance(item, dict):
            continue
        ins = item.get("insert")
        if isinstance(ins, list):
            for sub in ins:
                if isinstance(sub, dict):
                    yield sub
        else:
            yield item


def _to_portable_spec(cfg: dict) -> dict:
    if not isinstance(cfg, dict):
        return {"type": "invalid"}
    transport = cfg.get("transport", "stdio")
    if transport != "stdio":
        return {"type": str(transport), **{k: v for k, v in cfg.items() if k != "serverName"}}
    out = {}
    if "command" in cfg:
        out["command"] = cfg["command"]
    if "args" in cfg and cfg["args"] is not None:
        out["args"] = cfg["args"]
    if "env" in cfg and cfg["env"] is not None:
        out["env"] = cfg["env"]
    extras = {
        k: v
        for k, v in cfg.items()
        if k not in {"serverName", "transport", "command", "args", "env"}
    }
    out.update(extras)
    return out


def parse_servers(raw_bytes: bytes | None) -> dict[str, dict]:
    """Parse all @deepseek-ai/dsh-mcp-client entries from cordis.patch.yml."""
    if not raw_bytes:
        return {}
    text = raw_bytes.decode("utf-8-sig")
    if not text.strip():
        return {}
    doc = yaml.load(text, Loader=_DshLoader)
    if doc is None:
        return {}
    if not isinstance(doc, list):
        raise ValueError("DSH cordis.patch.yml 顶层必须是 YAML 列表")
    result = {}
    for entry in _iter_entries(doc):
        if entry.get("name") != PLUGIN_NAME:
            continue
        if entry.get("disabled") is True:
            continue
        cfg = entry.get("config")
        if not isinstance(cfg, dict) or not isinstance(cfg.get("serverName"), str):
            continue
        name = cfg["serverName"]
        if name in result:
            raise ValueError(f"DSH 配置存在重复的 MCP serverName: {name}")
        result[name] = _to_portable_spec(cfg)
    return result


def _split_managed(text: str) -> tuple[str, dict[str, dict], str]:
    """Split cordis.patch.yml into (before, managed_servers, after)."""
    pat = re.compile(
        r"(?m)^[ \t]*"
        + re.escape(BEGIN_MARKER)
        + r"[ \t]*\r?\n(.*?)^[ \t]*"
        + re.escape(END_MARKER)
        + r"[ \t]*(?:\r?\n)?",
        re.S,
    )
    matches = list(pat.finditer(text))
    if len(matches) > 1:
        raise ValueError("DSH cordis.patch.yml 存在多个托管块标记，请先手动检查")
    if not matches:
        return text, {}, ""
    m = matches[0]
    managed = parse_servers(m.group(1).encode("utf-8"))
    return text[: m.start()], managed, text[m.end() :]


def _format_block(managed: dict[str, dict], nl: str) -> str:
    if not managed:
        return ""
    items = []
    for name in sorted(managed):
        if not SERVER_NAME_RE.fullmatch(name):
            raise ValueError(f"DSH MCP serverName 仅支持 1-32 位英文/数字/下划线/短横线: {name}")
        spec = managed[name]
        cfg = {
            "serverName": name,
            "transport": "stdio",
            "command": spec["command"],
        }
        if spec.get("args"):
            cfg["args"] = list(spec["args"])
        if spec.get("env"):
            cfg["env"] = dict(spec["env"])
        items.append(
            {
                "id": MANAGED_ID_PREFIX + name,
                "name": PLUGIN_NAME,
                "config": cfg,
            }
        )
    dumped = yaml.safe_dump(
        [{"insert": items}],
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=1000,
    )
    dumped = dumped.replace("\r\n", "\n").replace("\n", nl)
    return f"{BEGIN_MARKER}{nl}{dumped}{END_MARKER}{nl}"


def render(raw_bytes: bytes | None, ops: dict[str, dict | None]) -> bytes:
    """Update only the fenced managed MCP block in cordis.patch.yml."""
    bom = b"\xef\xbb\xbf" if raw_bytes and raw_bytes.startswith(b"\xef\xbb\xbf") else b""
    text = raw_bytes.decode("utf-8-sig") if raw_bytes is not None else ""
    nl = "\r\n" if "\r\n" in text else "\n"

    before, managed, after = _split_managed(text)
    external = parse_servers((before + after).encode("utf-8"))

    updated = dict(managed)
    for name, val in ops.items():
        if name in external:
            raise ValueError(f"DSH 已有手动配置的同名 MCP ({name})，拒绝覆盖")
        if val is None:
            updated.pop(name, None)
        else:
            updated[name] = {k: v for k, v in val.items() if k in ("command", "args", "env")}

    block = _format_block(updated, nl)
    if block:
        prefix = before.rstrip("\r\n")
        suffix = after.lstrip("\r\n")
        parts = [p for p in (prefix, block.rstrip("\r\n"), suffix) if p]
        out_text = (nl + nl).join(parts) + nl
    else:
        prefix = before.rstrip("\r\n")
        suffix = after.lstrip("\r\n")
        if prefix and suffix:
            out_text = prefix + nl + nl + suffix + nl
        elif prefix:
            out_text = prefix + nl
        elif suffix:
            out_text = suffix + nl
        else:
            out_text = ""

    out_bytes = bom + out_text.encode("utf-8")
    expected = {**external, **updated}
    actual = parse_servers(out_bytes)
    if actual != expected:
        raise ValueError("DSH YAML 回读与计划不一致，未写入")
    return out_bytes
