"""Local per-user MCP registry and transactional client adapters (Windows / Python 3.12)."""

from __future__ import annotations
import os, sys, json, re, hashlib, shutil, time, uuid, base64, tomllib
import subprocess, tempfile, importlib.metadata as metadata
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager
import win32crypt, win32event, win32api

ROOT = Path(__file__).resolve().parents[1]
PY = Path(sys.executable).with_name("python.exe")
TITLE = {
    "codex": "Codex",
    "agy": "Antigravity",
    "claude": "Claude Code",
    "code": "VS Code",
    "gemini": "Gemini CLI",
    "cursor": "Cursor",
    "desktop": "Claude Desktop",
    "dsh": "DeepSeek Harness",
}
DEFAULTS = {}
SECRETS = re.compile(
    r"(?i)password|passwd|token|api[_-]?key|authorization|secret|bearer\s|sk-[a-zA-Z0-9]{10,}|://[^/ ]+@"
)
NAME = re.compile("[a-zA-Z0-9_-]{1,60}")
NO_WIN = subprocess.CREATE_NO_WINDOW


def paths(home=None, app=None):
    h = home or Path.home()
    a = app or Path(os.environ["APPDATA"])
    return dict(
        codex=h / ".codex/config.toml",
        agy=h / ".gemini/config/mcp_config.json",
        claude=h / ".claude.json",
        code=a / "Code/User/mcp.json",
        gemini=h / ".gemini/settings.json",
        cursor=h / ".cursor/mcp.json",
        desktop=a / "Claude/claude_desktop_config.json",
    )


def installed(k, p):
    import dsh_adapter

    if dsh_adapter.is_dsh(k):
        return p.is_file() or p.parent.is_dir()
    if k.startswith(("ext_", "extcode_")):
        return p.is_file()
    if k == "gemini":
        return bool(shutil.which("gemini"))
    if p.is_file():
        return True
    return bool(
        shutil.which(
            {
                "code": "code",
                "agy": "agy",
                "claude": "claude",
                "cursor": "cursor",
                "codex": "codex",
            }.get(k, "claude-desktop")
        )
    ) or (k == "desktop" and p.parent.is_dir())


def key(k):
    return (
        "mcp_servers"
        if k == "codex"
        else "servers" if k == "code" or k.startswith("extcode_") else "mcpServers"
    )


def raw(p):
    if p.is_symlink() or p.is_junction():
        raise ValueError(f"拒绝修改链接路径 {p}")
    return p.read_bytes() if p.exists() else None


def digest(b):
    return hashlib.sha256(b).hexdigest() if b is not None else "-"


def encode(o):
    return (json.dumps(o, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def unique(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("配置存在重复键或同名服务，请先处理")
        d[k] = v
    return d


def parse(k, b):
    import dsh_adapter

    if dsh_adapter.is_dsh(k):
        return {key(k): dsh_adapter.parse_servers(b)}
    if b is None:
        return {}
    s = b.decode("utf-8-sig")
    o = tomllib.loads(s) if k == "codex" else json.loads(s, object_pairs_hook=unique)
    if not isinstance(o, dict) or not isinstance(o.get(key(k), {}), dict):
        raise ValueError("无效配置结构")
    return o


def servers(k, b):
    return parse(k, b).get(key(k), {})


def fp(v):
    return digest(json.dumps(v, sort_keys=True, ensure_ascii=False, default=str).encode())


def atomic(p, b, was):
    if raw(p) != was:
        raise ValueError(f"{p.name} 已发生变化，请刷新后重新预览")
    if b is None:
        if was is not None:
            p.unlink()  # only on rollback of an unchanged manager-created file
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent, prefix=".hub-", delete=False) as f:
        t = Path(f.name)
        f.write(b)
        f.flush()
        os.fsync(f.fileno())
    try:
        if raw(p) != was:
            raise ValueError("文件已被外部修改，操作取消")
        if was is None:
            t.rename(p)
        else:
            import ctypes

            api = ctypes.WinDLL("kernel32", use_last_error=True)
            if not api.ReplaceFileW(str(p), str(t), None, 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        t.unlink(missing_ok=True)


def render(k, b, ops, *, json_field=None):
    """Modify only MCP entries, preserving sibling settings and checking decoded equivalence."""
    import dsh_adapter

    if dsh_adapter.is_dsh(k):
        return dsh_adapter.render(b, ops)
    original = parse(k, b)
    new = parse(k, b)
    field = json_field or key(k)
    table = new.setdefault(field, {})
    for n, v in ops.items():
        if v is None:
            table.pop(n, None)
        else:
            table[n] = v
    s = b.decode("utf-8-sig") if b is not None else "{}"
    if k == "codex":
        try:
            import tomlkit
        except ModuleNotFoundError:
            raise ValueError("缺少 tomlkit，请先运行 pip install -r requirements.txt")
        doc = tomlkit.parse(s if b is not None else "")
        if field not in doc:
            doc.add(field, tomlkit.table())
        for n, v in ops.items():
            if v is None:
                del doc[field][n]
            elif n in doc[field]:
                doc[field][n] = v
            else:
                doc[field].add(n, v)
        text = tomlkit.dumps(doc)
    else:
        # Replace the top-level service map only, retaining unrelated client settings verbatim.
        dec = json.JSONDecoder()

        def ws(i):
            while i < len(s) and s[i].isspace():
                i += 1
            return i

        nl = "\r\n" if "\r\n" in s else "\n"
        body = json.dumps(table, ensure_ascii=False, indent=2).replace("\n", nl + "  ")
        i = ws(s.index("{") + 1)
        while s[i] != "}":
            name, i = dec.raw_decode(s, i)
            start = ws(ws(i) + 1)
            _, i = dec.raw_decode(s, start)
            if name == field:
                text = s[:start] + body + s[i:]
                break
            i = ws(i)
            if s[i] == ",":
                i = ws(i + 1)
        else:
            text = (
                s[:i].rstrip()
                + ("," if original else "")
                + nl
                + '  "'
                + field
                + '": '
                + body
                + nl
                + s[i:]
            )
    out = (b"\xef\xbb\xbf" if b and b.startswith(b"\xef\xbb\xbf") else b"") + text.encode()
    decoded = parse(k, out)
    # TOML can omit an implicit empty parent after its last subtable is removed.
    if k == "codex" and not table and field not in decoded:
        new.pop(field, None)
    if decoded != new:
        raise ValueError("回读与计划不一致，未写入")
    return out


def portable(s):
    if not isinstance(s, dict) or not isinstance(s.get("command"), str) or not s["command"].strip():
        return False
    if set(s) - {
        "command",
        "args",
        "env",
        "enabled",
        "startup_timeout_sec",
        "tool_timeout_sec",
        "type",
    }:
        return False
    if s.get("type", "stdio") != "stdio" or s.get("enabled", True) != True:
        return False
    if not isinstance(s.get("args", []), list) or not all(
        isinstance(a, str) for a in s.get("args", [])
    ):
        return False
    if not isinstance(s.get("env", {}), dict) or any(
        not isinstance(v, str) for v in s.get("env", {}).values()
    ):
        return False
    return not SECRETS.search(json.dumps(s, ensure_ascii=False))


def native(k, s):
    if not portable(s):
        raise ValueError("仅支持无密钥的本地 stdio 命令，专用配置留在原客户端")
    if k == "codex":
        return {a: v for a, v in s.items() if a != "type"}
    d = {a: v for a, v in s.items() if a in ("command", "args", "env")}
    if k in ("code", "claude") or k.startswith("extcode_"):
        d["type"] = "stdio"
    return d


def equivalent(a, b):
    if not portable(a) or not portable(b):
        return False

    def norm(x):
        return (os.path.normcase(x["command"]), x.get("args", []), x.get("env", {}))

    return norm(a) == norm(b)


def plugins(home):
    out = set()
    import agy_adapter

    for path, on, _, _ in agy_adapter.inventory(home):
        f = path / "mcp_config.json"
        if not on or not f.is_file():
            continue
        for n, s in servers("agy", raw(f)).items():
            out.add(n if n != "mcp" else f.parent.name)
    return out


def init_config(home, clients):
    regs = servers("codex", raw(clients["codex"]))
    result = {"schema": 1, "servers": {}, "managed": {}}
    candidates = DEFAULTS if DEFAULTS else {n: n for n in regs}
    for n, title in candidates.items():
        if n in regs and portable(regs[n]):
            result["servers"][n] = {"title": title, "launch": regs[n]}
            result["managed"].setdefault("codex", {})[n] = fp(regs[n])
    return result


@contextmanager
def lock():
    m = win32event.CreateMutex(None, False, r"Local\AI_Tools_Hub_Write_v1")
    if win32event.WaitForSingleObject(m, 0) not in (0, 128):
        raise RuntimeError("另一次同步仍在进行")
    try:
        yield
    finally:
        win32event.ReleaseMutex(m)
        m.Close()


class Hub:
    def __init__(self, root=ROOT, home=None, app=None, detect=True):
        self.home = home or Path.home()
        self.root = root
        self.appdata = app
        self.paths = paths(home, app)
        import endpoints, dsh_adapter

        endpoints.read(self)
        for k, title, patch_path in dsh_adapter.profiles(self.home):
            self.paths[k] = patch_path
            self.titles[k] = title
        self.active = {
            k
            for k, p in self.paths.items()
            if k not in self.hidden and (not detect or installed(k, p))
        }
        self.cfg = root / "Config/servers.json"
        self.back = root / "Backups"
        self.targets = {
            **self.paths,
            "claude_plugins": self.home / ".claude/settings.json",
            "agy_plugins": self.home / ".gemini/config/config.json",
            "catalog": self.cfg,
        }
        self.refresh()

    def refresh(self):
        self.base = raw(self.cfg)
        if self.base is None:
            initial = encode({"schema": 1, "servers": {}, "managed": {}})
            atomic(self.cfg, initial, None)
            self.base = initial
        self.data = json.loads(self.base, object_pairs_hook=unique)
        self.reg = self.data["servers"]
        self.owners = self.data["managed"]
        self.live = {}
        self.before = {}
        self.errors = {}
        try:
            self.plugins = plugins(self.home)
        except Exception:
            self.plugins = set()
            self.errors["agy"] = "插件清单解析失败"
        for k in self.paths:
            try:
                if k in self.profiles["custom"]:
                    import skill_center as sc

                    sc.safe(self.paths[k])
                b = raw(self.paths[k])
                if k in self.profiles["custom"] and b is not None and key(k) not in parse(k, b):
                    raise ValueError("客户端配置结构改变")
                self.before[k] = b
                self.live[k] = servers(k, b)
                if not all(isinstance(v, dict) for v in self.live[k].values()):
                    raise ValueError("服务配置格式不支持")
            except Exception as e:
                self.live[k] = {}
                self.errors[k] = str(e)[:90]
        return self

    def state(self, k, n):
        if k in self.errors:
            return "读取失败"
        if k not in self.active:
            return "未检测到"
        if n not in self.live[k]:
            if k == "agy" and n in self.plugins:
                return "插件提供"
            if n in self.owners.get(k, {}):
                return "外部移除"
            if any(x.casefold() == n.casefold() for x in self.live[k]):
                return "同名冲突"
            return "未配置"
        src = self.reg[n]["launch"]
        cur = self.live[k][n]
        owner = self.owners.get(k, {}).get(n)
        if owner and fp(cur) != owner:
            return "外部改动"
        if owner:
            return "已接入" if native(k, src) == cur else "待更新"
        return "可接管" if equivalent(src, cur) else "同名冲突"

    def plan(self, requests):
        import copy

        data = copy.deepcopy(self.data)
        lines = []
        ops = {}
        for (k, n), want in requests.items():
            state = self.state(k, n)
            if state not in ("未配置", "可接管", "已接入", "待更新"):
                raise ValueError(f"{self.titles[k]} · {n} · {state}，已阻止写入")
            table = data["managed"].setdefault(k, {})
            if want:
                if state == "已接入":
                    continue
                val = native(k, self.reg[n]["launch"])
                if state == "可接管":
                    val = self.live[k][n]
                    if val != native(k, self.reg[n]["launch"]):
                        raise ValueError("选项不同，保留客户端原配置")
                    action = "接管（不改原配置）"
                else:
                    ops.setdefault(k, {})[n] = val
                    action = "新增" if state == "未配置" else "更新"
                table[n] = fp(val)
            else:
                if state not in ("已接入", "待更新"):
                    continue
                del table[n]
                ops.setdefault(k, {})[n] = None
                action = "移除配置（保留程序）"
            lines.append(f"{self.titles[k]}   ·   {n}   ·   {action}")
        changes = {k: (self.before[k], render(k, self.before[k], v)) for k, v in ops.items()}
        if data != self.data:
            changes["catalog"] = (self.base, encode(data))
        return lines, changes

    def edit(self, name, title, spec, existing=False):
        if not NAME.fullmatch(name) or not portable(spec):
            raise ValueError("名称须为英文、数字、下划线或短横线。仅接受无密钥的本地 stdio 配置。")
        if not existing and name.casefold() in [n.casefold() for n in self.reg]:
            raise ValueError("已存在同名工具")
        d = json.loads(self.base)
        d["servers"][name] = {"title": title or name, "launch": spec}
        self.commit(["编辑工具目录 · " + name], {"catalog": (self.base, encode(d))})

    def updates(self, name):
        # Only existing, fingerprint-matched grants can enter the update queue.
        return {
            ("MCP", k, name): True
            for k in self.paths
            if k in self.active
            and name in self.owners.get(k, {})
            and self.state(k, name) == "待更新"
        }

    def history(self):
        return sorted(self.back.glob("*.json"), reverse=True)

    def commit(self, lines, changes, verify=None):
        if not changes:
            raise ValueError("没有需要同步的变化")
        with lock():
            import endpoints, skill_center as sc

            endpoints.current(self)
            for k in changes:
                if k in self.profiles["custom"]:
                    sc.safe(self.paths[k])
                    if not self.paths[k].is_file():
                        raise ValueError("导入的配置已移除")
            if raw(self.cfg) != self.base:
                raise ValueError("工具目录已变化，请刷新")
            if "agy" in changes and plugins(self.home) != self.plugins:
                raise ValueError("插件状态已变化，请刷新")
            for k, (a, b) in changes.items():
                if raw(self.targets[k]) != a:
                    raise ValueError(f"{k} 已被其他程序更新，停止写入")
            record = {
                "id": datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6],
                "summary": lines,
                "files": {},
            }
            for k, (a, b) in changes.items():
                payload = (
                    win32crypt.CryptProtectData(a, "MCP backup", None, None, None, 1)
                    if a is not None
                    else None
                )
                record["files"][k] = {
                    "path": str(self.targets[k]),
                    "before": base64.b64encode(payload).decode() if payload else None,
                    "after": digest(b),
                }
            log = self.back / (record["id"] + ".json")
            atomic(log, encode(record), None)
            done = []
            try:
                for k, (a, b) in changes.items():
                    atomic(self.targets[k], b, a)
                    done.append(k)
                    if raw(self.targets[k]) != b:
                        raise IOError("写入验证失败")
                if verify:
                    verify()
            except Exception as exc:
                failed = []
                for k in reversed(done):
                    a, b = changes[k]
                    try:
                        atomic(self.targets[k], a, b)
                    except Exception:
                        failed.append(k)
                if failed:
                    raise RuntimeError(
                        "同步失败，以下配置无法安全回滚，请检查备份 "
                        + log.name
                        + " · "
                        + ", ".join(failed)
                    ) from exc
                if verify and done:
                    raise RuntimeError("已撤销本次 MCP 写入。" + str(exc)) from exc
                raise
        self.refresh()
        return log

    def rollback_plan(self, log):
        if log not in self.history():
            raise ValueError("未找到对应备份")
        r = json.loads(raw(log))
        changes = {}
        for k, info in r["files"].items():
            if k not in self.targets:
                raise ValueError("历史备份含已迁移的旧路径，仅保留存档，禁止覆盖共享原件")
            p = self.targets[k]
            b = raw(p)
            if str(p) != info["path"] or digest(b) != info["after"]:
                raise ValueError("当前文件与备份时的写入结果不同，拒绝覆盖后续改动")
            a = (
                win32crypt.CryptUnprotectData(
                    base64.b64decode(info["before"]), None, None, None, 1
                )[1]
                if info["before"]
                else None
            )
            changes[k] = (b, a)
        return ["还原 " + r["id"]] + r["summary"], changes


def version(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "本地"


def dependency(s):
    cmd = s["command"]
    if not shutil.which(cmd):
        return "缺少启动器"
    for a in s.get("args", []):
        if (
            os.path.isabs(a)
            and a.endswith((".py", ".mjs", ".js", ".cjs"))
            and not Path(a).is_file()
        ):
            return "缺少脚本"
    return "可检测"


async def probe(s):
    import compatibility

    return (await compatibility.handshake(compatibility.launch(s)))["names"]
