# 小鹏（voice-buddy）

Windows 11 x64 中文桌面助手。Python 3.14 和 FastAPI 负责离线语音、对话状态、模型调用、系统操作和记忆。Electron 负责桌面窗口、系统托盘和开机自启。

## 使用

启动 XiaoPeng.exe，点击「开启语音唤醒」。可以连着说“小鹏小鹏帮我打开热点”，也可以先叫“小鹏小鹏”，再在 12 秒内说出指令。麦克风监听默认关闭，开启一次后记住设置。部分系统需要在 Windows 隐私设置中允许桌面应用使用麦克风。

- 说“小鹏小鹏，帮我把电脑关了”，或输入“关电脑”“关机”“锁屏”，小鹏会在本机请求 Windows 锁屏。电脑不会关机，打开的应用会继续运行。
- 首次说“打开热点”时，可以在小鹏提问时直接说“打开热点 A”“第一个”或“本机移动热点”。默认留出约 30 秒的免唤醒回答时间，超时后仍能在任务有效期内再次唤醒或打字。需要本机共享时可直接说“小鹏小鹏，开启本机移动热点”。
- 开启监听后，播报结果时可以直接插话，例如“打开网易云音乐”。检测到人声会先停播，等你说完再识别整句并提交任务。说“停一下”仅停止播报，说“取消任务”也会停止后续操作。回答追问时可直接说选项，需要换任务时可说“小鹏小鹏，打开微信”。等待敏感操作确认时只能在窗口核对并点击确认。
- 连接成功后，下次同类请求优先使用可见且有已保存配置的网络。偏好不可用时重新询问。首次需要密码的网络在 Windows 面板验证。若位置权限不足，系统可能只提供已保存的配置，无法验证时不会记为成功。
- 打开应用、播放音乐、发微信等任务需要 DeepSeek 联网。应用须已安装，相关账号须已登录。用户指定的目标不明确时会追问。界面控件不足时可自行开启「截图辅助」。发送消息等敏感动作会请求界面确认，核对当前窗口、对象和正文后再点确认。模型和自动操作都可能犯错。
- 右上角关闭按钮把窗口收进托盘。设置页可开启登录时启动，右键托盘可退出或切换监听。按 Ctrl + Alt + Esc 可停止后续步骤，已经发出的系统调用无法撤回。
- 需要电脑处于唤醒状态。熄屏时能否监听取决于系统电源策略和麦克风。休眠或关机时不能监听，锁屏时无法保证桌面操作。执行桌面操作期间暂停接受语音指令，避免并发操作。
- 语音使用 Silero VAD 分段，Paraformer 在 CPU 上识别完整句子，Kokoro 在本机合成普通话女声，模型不可用时回退到 Windows 系统语音。录音不落盘、不传给云端。播报时先比对声卡输出和麦克风输入的波形与频谱，抑制扬声器回声后再检测插话。周围其他人的语音也可能打断小鹏，外放音量过大或房间混响强时可降低音量或使用耳机。

## 目录

| 路径 | 职责 |
| --- | --- |
| main.py | 启动本机服务，绑定随机回环端口并监视父进程 |
| backend/api.py | FastAPI 路由、请求模型、鉴权和生命周期 |
| backend/assistant.py | 管理唤醒、追问、确认、超时和取消 |
| backend/audio/ | 麦克风、静音分段、语音识别和播报 |
| backend/agent/ | DeepSeek 消息循环、窗口操作及 Cua Driver MCP 通信 |
| backend/integrations/ | Windows WLAN、网络共享、语音合成 |
| backend/config.py、backend/storage.py | 类型化配置、密钥加密、SQLite 偏好 |
| skills/computer-use/ | 通用桌面操作规则 |
| frontend/ | Electron 主进程和预加载脚本、React、CSS、TypeScript、npm、打包配置 |
| scripts/、tests/ | 模型校验、打包、语音验证及自动化测试 |
| assets/、models/ | 共用图标与许可、离线模型文件 |

## 配置与数据

开发时使用项目根目录的 `.env`。安装版使用 `%LOCALAPPDATA%\XiaoPeng\.env`。首次启动会依据 [配置模板](.env.example) 补齐默认值。两个环境各自维护配置。手动修改后重启，客户端开关会直接写回当前环境的文件。登录自启由 Windows 管理。

- 模型相关项包括 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL` 和 `DEEPSEEK_API_KEY`。默认使用 deepseek-flash 和 Anthropic 兼容地址。基础地址不含 /v1/messages。只使用可信的 HTTPS 服务地址。
- 可以直接在本机 .env 中填写密钥，也可在界面中保存。界面保存的密钥以 `dpapi:` 开头，只能由相应 Windows 用户在本机解密。切勿提交或分发实际 .env。另一台机器需要自行配置密钥。
- 语音、超时、工具步数和日志大小均在同一文件中配置，参数范围见 backend/config.py。
- `TTS_SPEAKER` 默认 3（zf_001），可在 3 到 57 之间更换[中文女声](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html)。`TTS_SPEED` 默认 1.0，范围 0.7 到 1.4。`TTS_THREADS` 默认 4。`VOICE_MIN_SPEECH_SECONDS` 默认 0.18 秒，调高会减少短噪声误触，也会延迟打断。
- 本机网络偏好位于 `%LOCALAPPDATA%\XiaoPeng\assistant.sqlite3`，可在设置中清除。对话只保存在进程内。日志位于 `%LOCALAPPDATA%\XiaoPeng\logs\assistant.log`，默认每份 1 MiB，另保留 5 份。日志记录启动、步骤、失败类型等，不记录密钥、原始音频、完整指令或窗口内容。
- 窗口任务会把指令、必要的窗口标题和控件树交给模型。开启截图辅助后还可能发送目标窗口截图。请避免在有敏感内容的窗口中使用。Cua Driver 由本地子进程按任务启动，使用标准输入输出连接，关闭产品遥测。模型只接收选定工具，不开放任意脚本执行。

## 开发与验证

使用 Windows 11 x64、Python 3.14、uv、Node.js 24 和 npm。在仓库根目录运行以下 PowerShell 命令。

```powershell
uv sync --frozen
npm --prefix frontend ci
uv run python scripts/build.py --models
npm --prefix frontend start
```

实际服务由 Electron 启动并生成临时鉴权令牌。单测可直接导入 `backend.api.create_app` 构造独立实例。语音验证需要系统安装中文语音包。

```powershell
uv run pytest -q
uv run ruff check backend scripts tests main.py
uv run ruff format --check backend scripts tests main.py
uv run python scripts/check_voice.py
uv run python scripts/check_dialogue.py
uv run python scripts/check_barge_in.py
npm --prefix frontend run ui
```

check_dialogue.py 用本机合成语音、真实识别引擎和模拟网卡，验证连续唤醒、无需重复唤醒的回答和重启后复用偏好。不会更改真实网络。

check_barge_in.py 使用 Kokoro 女声、Windows 合成指令和真实识别引擎，模拟延迟回声、房间多次反射和设备采样偏差，验证无人插话时能完整播报、有人插话时能听清指令和“停一下”。输出的延迟是人声起点到发出停止信号的音频时长，实际声卡缓冲和房间回声会影响体验。该脚本不打开麦克风或操作应用。

```powershell
npm --prefix frontend run package
```

打包流程会校验模型 SHA-256，用 PyInstaller 构建后端，再用 electron-builder 生成 release 目录下的 NSIS 安装包。首次构建需下载二进制依赖。免安装版须保留 win-unpacked 整个目录。当前构建没有代码签名。

若工作目录被 Windows 标为低完整性，直接运行其中的 Electron、虚拟环境或发布文件可能无法访问本机语音、网络或用户目录。应从普通用户目录中的完整发布版运行，开发可在普通用户目录使用独立 Git 克隆。不要修改系统安全策略。
