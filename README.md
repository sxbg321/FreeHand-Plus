# FreeHand Plus · 轻量 Windows 中文 AI 编程助手

用中文描述任务，让 AI 在本机改文件、跑测试，再在同一窗口逐行查看改动。
支持 **14 家国内常用模型服务商预设**、自建 OpenAI 兼容网关，以及 Ollama / LM Studio 本地模型。

**[下载 Windows x64 · 便携版][zip]** · [v0.2.2-plus.1][release] · [SHA-256][hash] · [快速开始](#快速开始) · [English](#english)

**下载体积缩小约 88%**。上版 ZIP 为 196.3 MiB，新版约 23.1 MiB，解压后约 73.6 MiB。
新版用 C# 原生窗口和 Windows 的 WebView2 显示工作台，包内只带一套 Python 3.12，无需另装 Python 或 Node.js。
数字按两个版本的 x64 ZIP 比较，不含系统运行时、浏览器缓存或项目依赖。

基于 [Microsoft Research FreeHand][upstream] 的社区桌面版，默认简体中文，可切换英文。**原生支持 PowerShell，无需 WSL，也不再强依赖 Git Bash。**

![FreeHand Plus 中文工作台，中间列出 5 个测试结果，右侧逐行展示两个 Python 文件的新增代码](docs/assets/plus/workspace.png)

> 用 Python 把秒数转成 HH:MM:SS，补上跨小时和跨天的测试，运行后告诉我结果。

这次任务生成了 `duration.py` 和 `test_duration.py`。点开右侧的 **改动**，就能核对为什么 90,000 秒显示为
`25:00:00`。截图来自 Windows 便携版，文件写入和 5 个测试都在本机实际执行。模型回复和用量由本地模拟服务提供，仅作界面演示。

## 核心亮点

- **轻量独立窗口**：复用系统 WebView2，保留托盘、全局快捷键、通知、文件夹选择、另存为和本地附件。
  默认按 `Alt+Space` 显示或隐藏窗口，快捷键被占用时可在 **设置 → 关于** 更换。

- **原生 PowerShell 支持，解除 Git Bash 强依赖**：Windows 10/11 开箱即用；未安装 Git Bash 时自动回退到原生 PowerShell（支持 `pwsh.exe` / `powershell.exe`、UTF-8 中文编码与进程树取消），已装 Git Bash 时也可在 **设置 → 通用 → Windows 命令行环境** 中自由切换。
- **14 家国内模型预设 + 模型自动导入 + 识图控制**：内置 DeepSeek、通义千问（百炼）、月之暗面 Kimi、智谱 GLM、MiniMax、硅基流动、火山方舟（豆包）、腾讯混元、百度千帆、阶跃星辰、零一万物、百川智能、讯飞星火与魔搭社区；支持自动拉取模型列表与上下文/识图元数据。
- **连接测试、延迟测试与实际识图能力测试**：支持一键测试连通性、流式首字延迟（TTFT）与 3 轮往返平均/最小/最大延迟，以及本机随机色块图实测识图能力（测试通过后可一键写入识图配置）。
- **模型配置导入 / 导出**：在 **设置 → 模型** 中一键导出/导入 JSON 配置（支持重命名、覆盖、跳过三种冲突策略），默认不包含密钥便于安全分享，个人备份时可按需勾选包含已保存密钥。
- **Token 消耗与人民币（¥）费用统计**：在 **设置 → 用量** 支持 `¥ 人民币 / $ 美元 / 双币` 切换、自定义美元兑人民币汇率、内置国产模型人民币单价表与自定义模型单价、缓存命中率与按模型明细表，以及账单 CSV 导出。
- **系统托盘与自动更新**：支持关闭窗口最小化到托盘后台驻留、未读回复托盘提示与快捷菜单，以及 Windows 安装版自动更新 / 便携版新版本检测与通道切换（预览版 / 稳定版）。
- **MCP 与 Skills 图形化管理 + 4 套 Windows 零依赖内置插件（50 个工具）**：可视化管理 Stdio / HTTP MCP 服务，内置一键启用的 **电脑操控增强版**（25 个工具：UI Automation 控件树直点、系统内置中英离线 OCR 识字点击、Set-of-Mark 控件编号截图、键鼠/应用启动/窗口与进程管理）、**Edge/Chrome CDP 浏览器自动化**（10 个工具）、**Office 文档套件**（8 个工具：免装 Office 读写 Word/Excel、读 PPT/GBK CSV 与转 PDF）及 **Windows 效率与网页抓取**（7 个工具）；同时支持会话中途自由切换模型来源与模型数 > 5 时的按来源分类弹窗。
- **离线语音输入 & 原生区域截屏标注**：按需下载约 260 MB 本地 `sherpa-onnx`（SenseVoice + Silero VAD）中英双语听写包（断网可用、自动标点、音频不落盘）；内置 Windows 原生多屏区域截屏与悬浮标注栏（红框/箭头/画笔/马赛克打码，默认 `Alt+Shift+S`），确认后直接附入草稿。
- **本地安全护栏、Hooks 与快捷指令**：设置内可一键启用高危命令拦截护栏、命令试测、飞书/企业微信/钉钉任务完成 Webhook 通知与生命周期脚本 Hooks；新增斜杠指令（Slash Commands）图形化管理与 7 套中文开发模板。
- **连接容灾、场景配置档、预览拾取与脱敏复盘**：支持连接级备用容灾（`429`/`5xx`/超时自动切换并按实际模型记账）与 1 键场景配置档；Web Preview 支持隔离代理下拾取页面元素与捕获控制台/网络报错入稿；会话菜单支持一键脱敏 Markdown 复盘、PR 摘要及沉淀至 `AGENTS.md`/Skill。
- **多智能体协作工作台**：在右侧面板打开 **多智能体**，内置「开发 + 审查接力」「多模型并行对比」「架构 → 开发 → 测试流水线」预设与自定义团队，支持并行广播、流水线接力、跨智能体交接（Handoff）与结果汇总对比（Synthesize）。

## 快速开始

> [!WARNING]
> 当前为未签名社区预览版。模型能以你的 Windows 账户权限执行命令，默认没有沙箱，也不会逐条请求确认。
> 请先用临时目录或仓库副本试用。项目内容可能发给你选择的模型服务，请只连接可信地址。详见[安全说明](docs/security.md)。

1. **打开程序。** 将 [v0.2.2-plus.1 的 ZIP][zip] 完整解压到新文件夹，双击 `FreeHand Plus.exe`。
   需要 Windows 10/11 x64、.NET Framework 4.8 和 [WebView2 运行时][wv2]。如需 Git 面板请安装 [Git for Windows][git]。
   从 Electron 版升级时，先退出旧版托盘程序。会话和连接共用原来的数据目录，托盘和快捷键偏好需单独设置。
2. **接入模型。** 打开 **设置 → 模型 → 添加连接**，选择服务商预设或自定义接口，填写密钥后点 **获取模型**，选好模型点击 **添加连接**。也可直接点击 **导入配置** 批量导入 JSON。
3. **测试能力。** 点击 **测试连接**、**测试延迟** 或 **测试识图** 验证接口连通性、首字延迟与真实识图能力。
4. **试跑一次。** 保持顶部为 **对话**，让它「新建 hello.txt，写入你好，再读出文件内容」。点回复下方的文件改动查看结果，或打开右侧 **多智能体** 面板体验多模型并行协作。

每个独立对话都有自己的工作文件夹。选择项目文件夹后，命令会直接在该项目内执行。项目需要的编译器、运行时和依赖仍需自行准备。

### 在 Windows 上启用文件撤销（开发版）

已安装 Git 的电脑会优先使用本机版本。没有 Git 时，在首次发送消息前点「启用文件撤销」，
或进入 **设置 → 关于 → 管理 Git**，确认后下载约 53 MB 的 MinGit。可暂停并继续下载。
安装只影响 FreeHand 及其子进程，不修改系统 PATH。撤销从安装后的下一轮开始生效，不能补录之前的改动。
在同一设置页可移除 MinGit。

离线安装可将 [MinGit-2.56.1.2-64-bit.zip][mingit] 原样放到
`%LOCALAPPDATA%\Freehand Windows\tools\`（自定义数据目录时为 `%FREEHAND_HOME%\tools\`），
也可在启动前将 `FREEHAND_MINGIT_ZIP` 设为压缩包的完整路径。选择「从离线包安装」后，
程序会校验大小和 SHA-256，校验失败会停止，不会改用网络下载。

[mingit]: https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip

### 离线语音输入（WebView2 开发版）

点击发送按钮左边的麦克风，首次确认后下载约 260 MB 的 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
引擎、[SenseVoice 中英双语模型](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17)与 Silero VAD（支持自动标点与静音过滤）。
主程序压缩包不含引擎和模型。下载完成后再次点击麦克风开始听写，支持离线使用，无需语音 API 密钥。
点「完成」把文字插入草稿，按 Esc 取消。单次最多 5 分钟，隐藏窗口或切换会话会取消录音。
音频只在本机处理，不写入文件。发送前请检查转写结果，特别是命令、文件名和英文缩写。
在 **设置 → 关于 → 管理语音包** 中可继续下载或移除本地文件。

## 选用云端 API 或本地模型

| 你已有的服务 | 在「添加连接」里怎么选 |
| --- | --- |
| 国内主流模型服务（14 家） | 选择 DeepSeek、通义千问（百炼）、月之暗面 Kimi、智谱 GLM、MiniMax、硅基流动、火山方舟（豆包）、腾讯混元、百度千帆、阶跃星辰、零一万物、百川智能、讯飞星火或魔搭社区（ModelScope） |
| 本地模型 | 先在 Ollama 或 LM Studio 启动模型服务，再选对应入口 |
| 自建网关或第三方 API | 选择 **自定义兼容服务**，填写 OpenAI 兼容地址，按服务要求选择 Chat Completions、Responses 或 Anthropic |

![模型连接页的自定义接口、ChatGPT、Ollama、LM Studio 和国内服务入口](docs/assets/plus/providers.png)

### 用自己的 API 地址导入模型与配置迁移

可填 API 根地址（如 `https://your-gateway.example/v1`），也可粘贴完整的 `/chat/completions` 或 `/responses` 请求地址。密钥只在服务要求认证时填写。

点击 **获取模型** 后，客户端会查询模型列表，按服务返回的信息补全名称、上下文长度、输出上限和图片能力。没有列表时可手填模型或接入点 ID。通过 **导出配置 / 导入配置** 可在多台设备间快速迁移全部模型连接。

![从兼容接口获取模型后，查看上下文和输出上限、切换图片输入并测试识图](docs/assets/plus/model-import.png)

### 接口能连通、延迟多高、模型能看图吗？

- **测试连接**：请求一次简短回复，校验密钥、协议与往返耗时。
- **测试延迟**：采样 3 次轻量请求，报告流式首字延迟（TTFT）与平均 / 最小 / 最大往返耗时。
- **测试识图**：在本机生成随机 4 色块图，核验模型能否按顺序读出颜色，完成后可一键设为 **支持识图** 或 **仅文本**。
- **图片输入**：可按模型选择 **自动**、**支持识图** 或 **仅文本**。仅文本会从请求中排除历史图片，本地记录仍保留。

可在导入时测试，也可展开已保存的 API 连接重测。测试请求不发送会话、项目文件或个人图片，不运行工具。

## 实时用量与人民币（¥）费用统计

![输入框下方以圆环和 k 单位显示上下文 12.3k / 32.8k（37.5%）、缓存命中率 75% 和生成速度 87.5 tok/s](docs/assets/plus/usage.png)

输入框下方显示**最近一次普通模型请求**的实时指标；完整历史账单与 Token 统计请打开 **设置 → 用量**（支持 `¥ 人民币 / $ 美元 / 双币` 切换、汇率设置、自定义模型单价与 CSV 账单导出）：

| 指标 | 怎么读 |
| --- | --- |
| 上下文 | 圆环进度显示本次输入 12.3k（12,288）Token，占配置窗口 32.8k（32,768）的 37.5%，悬停可看精确数值 |
| 缓存命中率 | 本次输入 Token 中有 75% 命中缓存。服务未返回缓存数据时显示「—」 |
| 生成速度 | 输出 Token 数除以模型请求总秒数。包含等待首字的时间，不含本地命令执行时间 |
| 用量与人民币统计 | **设置 → 用量** 汇总会话数、请求次数、输入/输出/缓存/总 Token、按模型占比环与人民币估算表 |

## MCP、Skills 图形化管理与多智能体协作

- **MCP 服务管理（设置 → MCP 服务）**：可视化配置 Stdio / HTTP 服务、开关启停、预设模板一键填入、导入导出 Claude / Cursor `mcpServers` JSON，并支持在线检测连通性、浏览工具 Schema 与输入 JSON 参数试运行。
- **Skills 管理（设置 → 技能管理）**：统一查看用户技能与项目技能，支持关键词搜索、启停开关、内置起始模板、YAML Frontmatter 自动同步与 Markdown 实时预览。
- **多智能体协作（右侧面板 → 多智能体）**：基于原生 FreeHand 会话运行多个独立智能体（不改动底层 `prompt.md` 或工具集），支持并行广播对比多模型、流水线接力（开发 → 审查 / 架构 → 开发 → 测试）、跨智能体交接与结果汇总。

## 版本与源码

- [Windows 评测集 v1](scripts/eval/README.md) 包含 20 个开发任务和 20 个办公任务，支持离线自检、
  多模型对比和中断续跑。运行 `uv run --no-sync python -X utf8 -m scripts.eval.run` 可查看题目，不会请求模型。
- 轻量版经过 Windows x64 解压启动和工作台冒烟验证。预设入口的可用模型和费用取决于你的账户。
- 在 **设置 → 关于** 或系统托盘菜单可检查更新、切换更新通道（预览版 / 稳定版）与配置关闭最小化到托盘；便携版替换解压目录即可升级，原有设置和会话保留。详见 [Windows 指南](desktop/WINDOWS.md)。
- FreeHand Plus 基于 [FreeHand v0.2.2][upstream]，沿用上游的智能体循环与核心设计，由社区独立维护，未经微软背书。可查阅[上游原文](README.upstream.md)、[MIT 许可证](LICENSE)和[第三方声明](THIRD_PARTY_NOTICES.md)。

## English

FreeHand Plus is a Windows desktop AI coding agent based on Microsoft FreeHand. Ask it to edit local files and run tests, then review the diff alongside the conversation. Switch to English in **设置 → 外观 → 语言**.

- **Native PowerShell on Windows**: Works out of the box without WSL or a hard Git Bash dependency (auto-falls back to PowerShell, or switch between PowerShell and Git Bash in Settings).
- **14 Chinese & OpenAI-compatible presets**: Auto-discover models, run connection / TTFT latency / real color-chart vision probes, and import/export connection bundles as JSON.
- **Token & RMB (CNY) billing analytics**: View context usage, cache hit rate, generation speed, per-model token tables, customizable USD→CNY exchange rates, custom model pricing, and CSV export.
- **Desktop System Tray & Auto-Update**: Minimize to tray on close, unseen reply indicator, tray quick actions, and Windows update checking.
- **Visual MCP, Skills & Multi-Agent Workbench**: Manage Stdio/HTTP MCP servers (with presets, `mcpServers` JSON import/export, and live tool testing), edit/preview Skills, and orchestrate multi-agent parallel broadcast, sequential pipelines, handoffs, and synthesis.

The [Windows x64 ZIP][zip] is about 23 MiB, down from 196 MiB. The native C# window uses the system
[Edge WebView2 runtime][wv2] and .NET Framework 4.8. Python 3.12 is included. Extract the whole archive into
a new folder and open `FreeHand Plus.exe`. This unsigned community build runs commands with your account
permissions, without sandboxing or per-command approval. Start with a disposable project and a trusted provider.

[zip]: https://github.com/sxbg321/FreeHand-Plus/releases/download/v0.2.2-plus.1/FreeHand-Plus-0.2.2-plus.1-win-x64.zip
[hash]: https://github.com/sxbg321/FreeHand-Plus/releases/download/v0.2.2-plus.1/SHA256SUMS.txt
[release]: https://github.com/sxbg321/FreeHand-Plus/releases/tag/v0.2.2-plus.1
[wv2]: https://developer.microsoft.com/microsoft-edge/webview2/
[releases]: https://github.com/sxbg321/FreeHand-Plus/releases
[upstream]: https://github.com/microsoft/FreeHand/tree/v0.2.2
[git]: https://gitforwindows.org/
