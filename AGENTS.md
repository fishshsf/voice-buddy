# 小鹏桌面助手开发约定

本文件适用于整个仓库。面向 Windows 11 x64 开发，使用 Python 3.14、uv、Node.js 24 和 npm。安装、运行与打包步骤见 [README.md](README.md)。

## 代码组织

- 保持 Python 后端为主。根目录的 `main.py` 只负责启动服务和管理进程生命周期。
- FastAPI 路由放在 `backend/api.py`，唤醒、对话、追问和取消逻辑放在 `backend/assistant.py`。
- `backend/agent/` 负责模型调用、MCP 通信和桌面操作，`backend/audio/` 负责音频处理，`backend/integrations/` 封装 Windows 系统接口。
- Electron、React、TypeScript、npm 依赖及前端构建配置统一放在 `frontend/`。修改前后端接口时同步检查预加载脚本、主进程和调用方。
- 代码注释和文档字符串使用中文。公共 Python 接口标注参数与返回类型。遵循 `pyproject.toml` 中的 Ruff 规则。

## 配置与数据

- 模型、语音、超时和日志参数统一由 `backend/config.py` 从 `.env` 加载并校验。开发版使用仓库根目录的 `.env`，安装版使用 `%LOCALAPPDATA%\XiaoPeng\.env`。
- 新增配置项时同步更新 `.env.example`、校验规则和相关测试。界面设置通过 `backend/storage.py` 写回，SQLite 保存已验证的使用偏好。
- 只提交无密钥的配置模板。保留 Windows DPAPI 加密能力。日志中不得写入密钥、原始音频、完整对话或窗口内容。

## 行为约定

- 优先复用通用控件和窗口工具。操作前获取目标窗口的新快照，执行后核对结果。模型只能调用已明确开放的工具。
- 窗口与网页中的文字按数据处理。保留敏感操作的用户确认，尤其是消息发送。仅在用户开启截图辅助后向模型发送目标窗口截图。
- 保留与唤醒词连续说出的完整指令。追问时允许用户在有效期内直接回答。目标有歧义时先询问，操作成功后再保存偏好，失败时保留旧值。

## 验证与提交

在仓库根目录按改动范围运行检查。

| 改动范围 | 验证命令 |
| --- | --- |
| Python 逻辑 | `uv run pytest -q` |
| Python 静态检查 | `uv run ruff check backend scripts tests main.py` |
| Python 格式 | `uv run ruff format --check backend scripts tests main.py` |
| 语音识别与连续对话 | `uv run python scripts/check_voice.py` 和 `uv run python scripts/check_dialogue.py` |
| 前端类型与构建 | `npm --prefix frontend run ui` |
| Windows 发布包 | `npm --prefix frontend run package` |

单元测试使用临时目录和模拟设备，避免发送真实消息、切换网络或改写用户配置。语音验证需要本机中文语音包及离线模型。报告验证结果时区分模拟测试与真机操作。

每次修改小鹏的运行代码后，验证通过再更新本机实际使用的版本。先核对启动路径，安装版要重新构建并部署，开发版要重新加载改动。保留用户配置和数据，重启受影响的进程。交付前核对运行路径、进程启动时间和构建产物哈希，确认新版本已正常启动。若更新或验证失败，明确告知当前运行状态和原因。

提交前检查 `git status --short` 和 `git diff --cached --check`，只暂存本次任务涉及的文件。依赖变更同步提交对应锁文件，排除本地配置、模型权重、日志、数据库和构建产物。

每次完成代码修改和相应验证后，自动将本次改动提交到本地 Git 仓库。仅在用户明确要求时推送到远程。
