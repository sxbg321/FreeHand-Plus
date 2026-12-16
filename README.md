# FreeHand Plus · Windows 中文 AI 编程助手

用中文描述任务，让 AI 在本机改文件、跑测试，再在同一窗口逐行查看改动。
可以用自己的 DeepSeek、通义千问、Kimi 等 API，也可以接入 Ollama 或 LM Studio 运行的本地模型。

**[下载 Windows x64 便携版][zip]** · [版本说明][release] · [SHA-256 校验][hash] · [快速开始](#快速开始) · [English](#english)

基于 [Microsoft Research FreeHand][upstream] 的社区桌面版，默认简体中文，可切换英文。无需 WSL。

![FreeHand Plus 中文工作台，中间列出 5 个测试结果，右侧逐行展示两个 Python 文件的新增代码](docs/assets/plus/workspace.png)

> 用 Python 把秒数转成 HH:MM:SS，补上跨小时和跨天的测试，运行后告诉我结果。

这次任务生成了 `duration.py` 和 `test_duration.py`。点开右侧的 **改动**，就能核对为什么 90,000 秒显示为
`25:00:00`。截图来自 Windows 便携版，文件写入和 5 个测试都在本机实际执行。模型回复和用量由本地模拟服务提供，仅作界面演示。

## 快速开始

> [!WARNING]
> 当前为未签名预览版。模型能以你的 Windows 账户权限执行命令，默认没有沙箱，也不会逐条请求确认。
> 请先用临时目录或仓库副本试用。项目内容可能发给你选择的模型服务，请只连接可信地址。详见[安全说明](docs/security.md)。

1. **准备环境。** 安装 [Git for Windows][git]，为命令执行和集成终端提供 Git Bash。便携版已包含应用所需的 Python 和 Electron。
2. **打开程序。** 完整解压 [v0.1.5-plus.2 的 ZIP][zip]，双击 `Freehand Windows.exe`。保留同目录下的文件和 `resources`。
3. **接入模型。** 打开 **设置 → 模型 → 添加连接**，选择服务，按需填写密钥。点击 **获取模型**，选好模型后点 **添加连接**。
4. **试跑一次。** 保持顶部为 **对话**，让它「新建 hello.txt，写入你好，再读出文件内容」。点回复下方的文件改动查看结果。

每个独立对话都有自己的工作文件夹。选择项目文件夹后，命令会直接在该项目内执行。项目需要的编译器、运行时和依赖仍需自行准备。

## 选用云端 API 或本地模型

| 你已有的服务 | 在「添加连接」里怎么选 |
| --- | --- |
| 国内模型服务 | 选择 DeepSeek、通义千问（百炼）、Kimi、智谱 GLM、MiniMax、硅基流动、火山方舟（豆包）或腾讯混元 |
| 本地模型 | 先在 Ollama 或 LM Studio 启动模型服务，再选对应入口 |
| 自建网关或第三方 API | 选择 **自定义兼容服务**，填写 OpenAI 兼容地址，按服务要求选择 Chat Completions 或 Responses |

![模型连接页的自定义接口、ChatGPT、Ollama、LM Studio 和八个国内服务入口](docs/assets/plus/providers.png)

### 用自己的 API 地址导入模型

可填 API 根地址（如 `https://your-gateway.example/v1`），也可粘贴完整的 `/chat/completions` 或 `/responses` 请求地址。
密钥只在服务要求认证时填写。

点击 **获取模型** 后，客户端会查询模型列表，按服务返回的信息补全名称、上下文长度、输出上限和图片能力。
没有列表时可手填模型或接入点 ID。缺少的参数可在 **高级** 中补充。

![从兼容接口获取模型后，查看上下文和输出上限、切换图片输入并测试识图](docs/assets/plus/model-import.png)

### 接口能连通，模型能看图吗？

- **测试连接** 请求一次简短回复，显示往返耗时。要让模型修改文件和执行命令，还需要它支持工具调用。
- **测试识图** 在本机生成随机色块图，检查模型能否按顺序读出颜色。模型没按格式回答也可能导致失败。
- **图片输入** 可按模型选择 **自动**、**支持识图** 或 **仅文本**。仅文本会从请求中排除历史图片，本地记录仍保留。
  手动开启识图需要模型和接口本身支持图片。

可在导入时测试，也可展开已保存的 API 连接重测。每次测试会发出一次可能计费的请求，不发送会话、项目文件或个人图片，
不运行工具，也不会自动更改图片设置。订阅登录、云端身份签名和多服务路由沿用各自的账户检查。

## 查看上下文、缓存命中率和生成速度

![输入框下方以圆环和 k 单位显示上下文 12.3k / 32.8k（37.5%）、缓存命中率 75% 和生成速度 87.5 tok/s](docs/assets/plus/usage.png)

一次任务可能请求模型多次。输入框下方显示**最近一次普通模型请求**的数据。下表解释图中的示例数值。

| 指标 | 怎么读 |
| --- | --- |
| 上下文 | 圆环进度显示本次输入 12.3k（12,288）Token，占配置窗口 32.8k（32,768）的 37.5%，悬停可看精确数值。上限未知时只显示用量 |
| 缓存命中率 | 本次输入 Token 中有 75% 命中缓存。服务未返回缓存数据时显示「—」 |
| 生成速度 | 输出 Token 数除以模型请求总秒数。包含等待首字的时间，不含本地命令执行时间 |

## 版本与源码

- 已在 Windows 11 x64 使用本地模拟服务验证。预设入口的可用模型和费用取决于你的账户，未逐家使用付费账户测试。
- 从 [Releases][releases] 下载新版并替换程序目录即可升级。数据目录、Git Bash 路径和源码构建见 [Windows 指南](desktop/WINDOWS.md)。
  当前 Windows 版尚未适配 ACP 编辑器集成。
- FreeHand Plus 基于 [FreeHand v0.1.5][upstream]，沿用上游的智能体循环、工作台和 Bash 工具，由社区独立维护，未经微软背书。
  可查阅[上游原文](README.upstream.md)、[MIT 许可证](LICENSE)和[第三方声明](THIRD_PARTY_NOTICES.md)。

## English

FreeHand Plus is a Windows desktop AI coding agent based on Microsoft FreeHand. Ask it to edit local files
and run tests, then review the diff alongside the conversation. Switch to English in **设置 → 外观 → 语言**.

Use your own OpenAI-compatible API, DeepSeek, Qwen, Kimi, Ollama or LM Studio. Discover models, test image input
and check context usage, prompt cache hits and output speed below the message box.

Install [Git for Windows][git], extract the [Windows x64 ZIP][zip] and run `Freehand Windows.exe`. No WSL required.
This unsigned community preview runs commands with your account permissions, without sandboxing or per-command approval.
Start with a disposable copy of your project and use a trusted model provider.

[zip]: https://github.com/sxbg321/FreeHand-Plus/releases/download/v0.1.5-plus.2/FreeHand-Plus-0.1.5-plus.2-win-x64.zip
[hash]: https://github.com/sxbg321/FreeHand-Plus/releases/download/v0.1.5-plus.2/SHA256SUMS.txt
[release]: https://github.com/sxbg321/FreeHand-Plus/releases/tag/v0.1.5-plus.2
[releases]: https://github.com/sxbg321/FreeHand-Plus/releases
[upstream]: https://github.com/microsoft/FreeHand/tree/v0.1.5
[git]: https://gitforwindows.org/
