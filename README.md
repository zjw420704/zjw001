# AI Tools Manager

面向 Windows 的本地多端 AI Agent 统一管理桌面工具（Python 3.12 + Tkinter），用于在一个界面中集中管理多个 AI 客户端的 **MCP 服务**、**Skills 技能库** 与 **Plugins 插件库**。

## 核心功能

- **MCP 服务统一同步**
  - 在单个矩阵开关台中管理多个客户端的本地 `stdio` MCP 服务，支持按客户端批量启用、更新或移除。
  - 写入前后自动执行 MCP 协议握手与工具 Schema 兼容性检查，异常时自动回滚。
  - 局部更新客户端配置，保留其他非受管字段、注释与私密项；不保存也不迁移任何密钥或凭据。
  - 支持从 `pip` / `npm` 安装到独立版本隔离目录，或登记本机已有可执行程序。

- **Skills 技能库集中管理**
  - 按来源集中保存与复用技能，通过单份原件向各端分发（Antigravity 使用原生 `~/.gemini/config/skills.json` 白名单，其他客户端使用 NTFS 目录联接 Junction）。
  - 启用前自动扫描同名冲突（含内置技能、已启用插件及通用目录），防止静默覆盖。
  - 关闭技能仅撤销目标端引用，不删除原件。

- **Plugins 插件库管理**
  - 识别各端原生插件并统一展示开关状态（遵循 Antigravity `plugin.json` / `.antigravity-plugin` / `.gemini-plugin` 与 `plugins.json` 规则）。
  - 支持将纯独立技能类插件打包为跨端共享包（仅复制静态文档与图片资源，不复制脚本、钩子或凭据）。

- **安全与可回滚**
  - 所有操作均为**离线手动预览确认**，写入前使用 Windows DPAPI（当前用户账户）加密备份原配置文件。
  - 回滚前自动校验目标文件是否发生外部改动，防止覆盖后续手动修改。

## 支持的客户端

自动检测以下常见用户级客户端配置，并支持通过「客户端 -> 导入客户端目录」手动扩展其他兼容客户端：

- **Antigravity**（`~/.gemini/config/mcp_config.json`、`~/.gemini/config/skills.json`、`~/.gemini/config/config.json`）
- **Codex**（`~/.codex/config.toml`、`~/.codex/skills`）
- **Claude Code**（`~/.claude.json`、`~/.claude/skills`、`~/.claude/settings.json`）
- **DeepSeek Harness**（`~/.dsh/profiles/*/cordis.patch.yml` 的 `@deepseek-ai/dsh-mcp-client` 托管块、`~/.dsh/skills`）
- **VS Code**（`%APPDATA%/Code/User/mcp.json`、`~/.copilot/skills`）
- **Cursor**（`~/.cursor/mcp.json`、`~/.cursor/skills`）
- **Gemini CLI**（`~/.gemini/settings.json`、`~/.gemini/skills`）
- **Claude Desktop**（`%APPDATA%/Claude/claude_desktop_config.json`）

## 快速开始

### 环境要求

- Windows 10 / 11
- Python 3.12+（自带 `tkinter`）

### 安装依赖

```powershell
pip install -r requirements.txt
```

### 启动方式

直接双击根目录的 `启动管理器.cmd`，或在终端运行：

```powershell
python Manager/app.pyw
```

> 若系统安装了多个 Python 版本，可通过环境变量 `AI_TOOLS_PYTHON` 指定 `pythonw.exe` 路径。

首次启动时会自动在项目根目录下初始化空的 `Config/servers.json`，不会修改任何本机客户端配置，直到你勾选变更并点击「预览并同步」。

## 目录结构

```text
.
├── 启动管理器.cmd          # Windows 启动脚本（自动探测 Python）
├── requirements.txt        # Python 依赖清单
├── Manager/
│   ├── app.pyw             # 主桌面界面入口
│   ├── switchboard.py      # 虚拟化矩阵开关台组件
│   ├── matrix.py           # MCP / Skills 视图与同步流程
│   ├── plugins.py          # 原生插件与跨端共享包管理
│   ├── hub.py              # MCP 注册表与原子事务写入/回滚
│   ├── skill_center.py     # Skills 扫描与目录管理
│   ├── library.py          # 技能集中入库与多端同步事务
│   ├── agy_adapter.py      # Antigravity 发现规则与白名单适配
│   ├── dsh_adapter.py      # DeepSeek Harness Cordis YAML 托管块适配
│   ├── compatibility.py    # MCP stdio 协议握手与 Schema 预检/复检
│   ├── conflicts.py        # 跨来源同名技能冲突检测
│   ├── controls.py         # 联接发布/撤销与安全切换原语
│   ├── endpoints.py        # 自定义客户端目录导入与隐藏
│   ├── packages.py         # pip / npm 独立隔离环境安装
│   └── check*.py           # 单元测试套件（使用临时目录隔离）
```

> 运行时产生的 `Config/`、`Backups/`、`Skills/`、`Plugins/`、`Environments/` 均已加入 `.gitignore`，不会混入代码仓库。

## 运行测试

所有测试均在临时目录中运行，不会读取或修改本机真实客户端配置：

```powershell
cd Manager
python -m unittest check.py check_controls.py check_skills.py check_matrix.py check_plugins.py check_dsh.py
```

## License

MIT
