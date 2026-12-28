"""Optional package installation into an isolated, versioned directory on explicit request."""

import shutil, json, re, subprocess, sys, uuid, os
from pathlib import Path
from hub import ROOT, PY, NO_WIN, NAME


def validate(kind, package, entry, version):
    pat = r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}"
    if kind == "npm":
        pat = r"(?:@[a-zA-Z0-9._-]+/)?" + pat
    if kind not in ("npm", "pip") or not re.fullmatch(pat, package) or ".." in package:
        raise ValueError("请填写注册表中的包名，不支持 URL 和安装选项")
    if not NAME.fullmatch(entry):
        raise ValueError("请填写该包提供的可执行命令名")
    if version and not re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,55}", version):
        raise ValueError("请使用准确版本号，或留空使用最新版")


def run(args):
    p = subprocess.run(
        [str(a) for a in args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=NO_WIN,
        timeout=240,
    )
    if p.returncode:
        raise RuntimeError(
            "安装未成功，原服务保持不变。请核对包名、版本和网络连接。退出码 " + str(p.returncode)
        )


def install(kind, package, entry, version):
    validate(kind, package, entry, version)
    base = (
        ROOT
        / "Environments"
        / kind
        / package.replace("/", "_")
        / ((version or "latest") + "-" + uuid.uuid4().hex[:8])
    )
    base.mkdir(parents=True)
    if kind == "pip":
        run([PY, "-B", "-m", "venv", base])
        exe = base / "Scripts/python.exe"
        run(
            [
                exe,
                "-m",
                "pip",
                "--disable-pip-version-check",
                "install",
                "--no-input",
                "--only-binary=:all:",
                package + ("==" + version if version else ""),
            ]
        )
        command = exe.parent / (entry + ".exe")
        if not command.is_file():
            raise ValueError("包已下载，未找到该入口。请核对命令名。")
        return {"command": str(command), "args": []}
    node = shutil.which("node")
    if not node:
        raise ValueError("没有找到 Node.js")
    cli = Path(node).parent / "node_modules/npm/bin/npm-cli.js"
    if not cli.is_file():
        raise ValueError("找不到 npm 命令行模块")
    run(
        [
            node,
            cli,
            "install",
            "--prefix",
            base,
            "--no-audit",
            "--no-fund",
            "--ignore-scripts",
            package + "@" + (version or "latest"),
        ]
    )
    folder = base / "node_modules" / package
    info = json.loads((folder / "package.json").read_text(encoding="utf8"))
    b = info.get("bin", {})
    name = package.split("/")[-1]
    rel = b if isinstance(b, str) and name == entry else b.get(entry) if isinstance(b, dict) else None
    if not rel:
        raise ValueError("未找到此 npm 可执行入口，请检查命令名称。")
    script = (folder / rel).resolve()
    if not script.is_relative_to(folder.resolve()) or not script.is_file():
        raise ValueError("入口路径异常")
    return {"command": node, "args": [str(script)]}
