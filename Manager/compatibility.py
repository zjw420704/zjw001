"""Shared stdio compatibility checks. Never call business tools."""

import asyncio, os, re, shutil, math, tempfile
from pathlib import Path
import hub


class Incompatible(ValueError):
    pass


def launch(spec):
    if not hub.portable(spec):
        raise Incompatible("仅支持无密钥的本地 stdio 配置")
    cmd = spec["command"]
    if not os.path.isabs(cmd) or not Path(cmd).is_file() or Path(cmd).suffix.lower() != ".exe":
        raise Incompatible("请指定本地 .exe 的绝对路径。脚本应通过 Python 或 Node 启动")
    env = spec.get("env", {})
    if len({k.casefold() for k in env}) != len(env) or any(not k or "=" in k for k in env):
        raise Incompatible("环境变量名称为空、重复或含等号")
    for v in [cmd, *spec.get("args", []), *env, *env.values()]:
        if "\0" in v or "$" + "{" in v:
            raise Incompatible("启动参数含空字符或依赖客户端变量展开")
    for k in ("startup_timeout_sec", "tool_timeout_sec"):
        v = spec.get(k, 30)
        if type(v) not in (float, int) or not math.isfinite(v) or v <= 0:
            raise Incompatible("超时时间应为正数")
    for a in spec.get("args", []):
        if a.lower().endswith((".py", ".mjs", ".js", ".cjs")) and not a.startswith("-"):
            if not os.path.isabs(a) or not Path(a).is_file():
                raise Incompatible("脚本不存在或依赖当前目录，请填写绝对路径")
    return spec


def canonical(spec):
    if not hub.portable(spec):
        raise Incompatible("仅可登记无密钥的本地 stdio 配置")
    cmd = shutil.which(spec["command"])
    if not cmd:
        raise Incompatible("找不到启动器")
    return launch({**spec, "command": str(Path(cmd).absolute())})


def schema(name, obj):
    from jsonschema.validators import validator_for
    from jsonschema.exceptions import SchemaError

    if not isinstance(obj, dict) or obj.get("type") != "object":
        raise Incompatible(f"{name} 输入或输出必须是 object")
    cls = validator_for(obj, default=None) if "$schema" in obj else validator_for(obj)
    if cls is None:
        raise Incompatible(f"{name} 使用未知 JSON Schema 版本")
    try:
        cls.check_schema(obj)
    except SchemaError as e:
        raise Incompatible(
            f"{name} 的 JSON Schema 格式错误，字段 " + ".".join(map(str, e.path))
        ) from None

    def visit(node):
        if isinstance(node, list):
            for x in node:
                visit(x)
        elif isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str):
                if ref != "#" and not ref.startswith("#/"):
                    raise Incompatible(f"{name} 含外部或不可移植的 Schema 引用")
                try:
                    v = obj
                    for part in ref.split("/")[1:]:
                        part = part.replace("~1", "/").replace("~0", "~")
                        v = v[int(part)] if isinstance(v, list) else v[part]
                except (KeyError, ValueError, TypeError, IndexError):
                    raise Incompatible(f"{name} 有无效引用") from None
            for key, x in node.items():
                if key not in ("default", "examples", "enum", "const"):
                    visit(x)

    visit(obj)


def validate(tools, version):
    entries = {}
    seen = set()
    if not tools:
        raise Incompatible("服务未返回可用工具")
    for name, inp, out in tools:
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            raise Incompatible("共享工具名限定为 1 至 64 位英文、数字、下划线或短横线")
        if name.casefold() in seen:
            raise Incompatible("重复工具名 " + name)
        seen.add(name.casefold())
        schema(name, inp)
        if out is not None:
            schema(name, out)
        entries[name] = [inp, out]
    return dict(version=version, names=sorted(entries), signature=hub.fp(entries))


async def handshake(spec):
    from mcp import ClientSession, StdioServerParameters, types
    from mcp.client.stdio import stdio_client

    with tempfile.TemporaryDirectory(prefix="MCP-check-") as cwd, open(os.devnull, "w") as err:
        params = StdioServerParameters(
            command=spec["command"], args=spec.get("args", []), env=spec.get("env", {}), cwd=cwd
        )
        async with asyncio.timeout(min(spec.get("startup_timeout_sec", 45), 90)):
            async with stdio_client(params, errlog=err) as (r, w):
                async with ClientSession(r, w) as session:
                    init = await session.initialize()
                    if init.capabilities.tools is None:
                        raise Incompatible("服务未声明 tools 能力")
                    tools = []
                    seen = set()
                    params = None
                    for _ in range(100):
                        result = await session.list_tools(params=params)
                        tools.extend(
                            (t.name, t.input_schema, t.output_schema) for t in result.tools
                        )
                        cursor = result.next_cursor
                        if not cursor:
                            break
                        if cursor in seen:
                            raise Incompatible("工具列表分页游标重复")
                        seen.add(cursor)
                        params = types.PaginatedRequestParams(cursor=cursor)
                    else:
                        raise Incompatible("工具列表超过 100 页")
    return validate(tools, init.protocol_version)


def probe(spec):
    launch(spec)
    try:
        return asyncio.run(handshake(spec))
    except Exception as err:
        while hasattr(err, "exceptions"):
            err = err.exceptions[0]
        if isinstance(err, Incompatible):
            raise err from None
        if isinstance(err, TimeoutError):
            raise Incompatible("启动或读取工具列表超时") from None
        raise Incompatible(
            f"握手或工具解析失败（{type(err).__name__}），请检查依赖、参数和标准输出"
        ) from None


def check_one(h, k, n, config, expected):
    if not hub.NAME.fullmatch(n):
        raise Incompatible("服务标识不符合共享命名规则")
    actual = hub.servers(k, config)
    if sum(a.casefold() == n.casefold() for a in actual) != 1 or actual.get(n) != expected:
        raise Incompatible("客户端配置与预期不符，请重新检测")
    if k == "agy" and n in hub.plugins(h.home):
        raise Incompatible("已有同名插件，禁止重复接入")
    return probe(actual[n])


def summary(res):
    return f"协议 {res['version']} · {len(res['names'])} 个工具"


def inspect_live(h, only=None):
    results = {}
    for k in h.paths:
        if k not in h.active:
            continue
        for n in h.reg:
            if only and only != n:
                continue
            state = h.state(k, n)
            if state not in ("已接入", "待更新"):
                if state not in ("未配置", "未检测到"):
                    results[k, n] = (None, state + "，未启动")
                continue
            try:
                expected = h.live[k][n]
                res = check_one(h, k, n, hub.raw(h.paths[k]), expected)
                results[k, n] = (
                    True,
                    native_status(h, k, n, expected)
                    + " · "
                    + summary(res)
                    + (" · 当前旧版" if state == "待更新" else ""),
                )
            except Exception as e:
                results[k, n] = (
                    False,
                    str(e) if isinstance(e, Incompatible) else "无法读取配置，请重新检测",
                )
    return results


class Guard:
    def __init__(self, h, requests, changes):
        self.h = h
        self.changes = changes
        self.reports = {}
        self.status = {}
        self.expected = {
            (k, n): hub.native(k, h.reg[n]["launch"])
            for (k, n), want in requests.items()
            if want and h.state(k, n) != "已接入"
        }

    def run(self, after=False):
        h = self.h
        phase = "写入后复检" if after else "同步前预检"
        for (k, n), spec in self.expected.items():
            try:
                b = (
                    hub.raw(h.paths[k])
                    if after
                    else self.changes[k][1] if k in self.changes else h.before[k]
                )
                result = check_one(h, k, n, b, spec)
                if after and result != self.reports[k, n]:
                    raise Incompatible("两次启动的协议版本或工具接口不一致")
                self.reports[k, n] = result
                if after:
                    self.status[k, n] = (
                        True,
                        native_status(h, k, n, spec) + " · " + summary(result),
                    )
            except Exception as e:
                reason = str(e) if isinstance(e, Incompatible) else type(e).__name__
                raise Incompatible(f"{phase}失败 · {h.titles[k]} · {n}\n{reason}") from None
        if after:
            for k, n in self.expected:
                if hub.servers(k, hub.raw(h.paths[k])).get(n) != self.expected[k, n]:
                    raise Incompatible("复检期间配置被外部修改")
        return self.reports


def native_status(h, k, n, spec):
    """Query known local clients only. Do not run client binaries for imported profiles."""
    import subprocess, json

    if h.home != Path.home() or k not in ("codex", "agy"):
        return "仅配置与协议检查"
    exe = h.home / (
        "AppData/Roaming/npm/codex.cmd" if k == "codex" else "AppData/Local/agy/bin/agy.exe"
    )
    if not exe.is_file():
        # Avoid looking up an executable in the current working directory.
        name = "agy.exe" if k == "agy" else "codex.cmd"
        exe = next(
            (
                Path(d) / name
                for d in os.get_exec_path()
                if Path(d).is_absolute() and Path(d) != Path.cwd() and (Path(d) / name).is_file()
            ),
            None,
        )
        if not exe:
            return "未找到原生 CLI，仅协议检查"
    cmd = [str(exe), "mcp", "list"] + (["--json"] if k == "codex" else [])
    try:
        p = subprocess.run(
            cmd,
            cwd=h.home,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=18,
            creationflags=hub.NO_WIN,
            check=True,
        )
        if k == "codex":
            record = next((d for d in json.loads(p.stdout) if d["name"] == n), None)
            if not record or not record.get("enabled"):
                raise Incompatible("Codex 未识别或未启用该服务")
            trans = record["transport"]
            if (
                trans["type"] != "stdio"
                or Path(trans["command"]) != Path(spec["command"])
                or (trans.get("args") or []) != spec.get("args", [])
            ):
                raise Incompatible("Codex 实际启动命令与共享配置不同")
        else:
            lines = [s.split() for s in p.stdout.decode("utf8", "replace").splitlines()]
            if not any(line[:3] == [n, "stdio", "enabled"] for line in lines):
                raise Incompatible("Antigravity 未列出已启用的 stdio 服务")
    except Incompatible:
        raise
    except Exception:
        raise Incompatible("客户端原生 MCP 清单读取失败，请检查 CLI 版本和配置") from None
    return "客户端已识别"


RULES = """1. 同一服务只安装一次。优先固定依赖版本，使用独立环境，注册本地 stdio 启动入口。
2. command 使用可执行文件绝对路径。脚本路径和各参数分开写入 args。程序应能从任意工作目录启动，标准输出仅写 MCP 消息，日志写入标准错误。
3. 不在共享配置中保存凭据。由管理器生成各客户端需要的配置格式，专用插件、权限和额外限制保留在原客户端。
4. 服务应能完成初始化及工具列表查询。为便于跨端复用，工具名限 1 至 64 个英文字母、数字、下划线或短横线，忽略大小写后须唯一。输入及可选输出使用对象型 JSON Schema，引用限本地 JSON 指针。
5. 启用或更新时，管理器在写入前后分别启动一次服务，核对工具清单和接口。失败时停止写入或尝试回滚。关闭服务不启动进程。
6. 通过检查仅表示已验证配置和协议。目标客户端仍可能受权限、工具数量、登录和软件许可限制。"""
