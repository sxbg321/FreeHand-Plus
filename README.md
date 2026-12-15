# FreeHand Plus

**Windows x64 中文桌面版** · [下载便携版](https://github.com/sxbg321/FreeHand-Plus/releases) · [构建与使用](desktop/WINDOWS.md) · [上游说明](README.upstream.md)

基于 [Microsoft Research FreeHand v0.1.5](https://github.com/microsoft/FreeHand/tree/v0.1.5) 的社区分支。
保留原有的智能体循环、工作台和 Bash 工具，增加 Windows 支持、中文配置、模型测试和对话统计。由社区独立维护，未经微软背书。

> **请先在仓库副本或虚拟机里试用。** 此预览包未签名。模型能以当前用户权限执行命令，默认没有沙箱和逐条确认。
> 仅连接可信服务。模型请求可能包含工作目录里的内容，费用由服务商收取。详见[安全说明](docs/security.md)。

## 快速开始

1. 安装 [Git for Windows](https://gitforwindows.org/)，用于执行命令和打开终端。无需 WSL 或单独安装 Python。
2. 从 [Releases](https://github.com/sxbg321/FreeHand-Plus/releases) 下载文件名以 `win-x64.zip` 结尾的包，完整解压，双击 `Freehand Windows.exe`。
3. 打开 **设置 → 模型 → 添加连接**。选择服务或填写自定义 API 地址与密钥，点击 **获取模型**。没有列表时可手填模型或接入点 ID。
4. 选好模型后，可分别点击 **测试连接** 和 **测试识图**，再添加连接。已保存的 API 连接也可以展开重测。

## 模型与识图

- 国内常用服务包括 DeepSeek、通义千问、Kimi、智谱 GLM、MiniMax、硅基流动、火山方舟和腾讯混元。各服务的可用模型、地区和授权范围由账户决定。
- 支持 OpenAI 兼容的 Chat Completions 与 Responses。可填写 API 根地址或完整请求地址。按服务返回内容读取模型名、上下文、最大输出和图片能力。
- 图片输入按模型选择 **自动 / 支持识图 / 仅文本**。仅文本模式会从请求中排除历史图片，本地记录保留。手动打开选项无法赋予模型新的能力。
- 连接测试检查能否收到有效回复，显示完整请求往返时间。识图测试在本机生成随机色块图并核对顺序。每次点击会发出一次可能计费的模型请求，
  不发送会话、项目文件或个人图片，不运行工具，不自动改写模型设置。识图失败也可能是模型没有遵守回答格式。
- 测试适用于直接配置的 API 连接。订阅登录、云端身份签名和多服务路由沿用原有账户检查。测试通过不代表工具调用一定可用。

## 输入框下方的统计

首次模型调用完成后显示，按最近一次普通模型请求更新。一次任务可能包含多次调用。

| 指标 | 口径 |
| --- | --- |
| 上下文 | 本次输入 Token 数 / 配置的上下文窗口，附使用比例。上限未知时只列用量 |
| 缓存命中率 | 本次命中缓存的输入 Token 数 / 全部输入 Token 数。未上报时显示「—」 |
| 生成速度 | 本次输出 Token 数 / 模型请求总秒数，包含首字等待，不含本地命令耗时 |

## 验证范围与许可

Windows 11 x64 已使用本地模拟服务验证，未使用付费账户逐家测试。需要手动替换目录升级。当前 Windows 版本尚未适配 ACP 编辑器集成。

使用 [MIT 许可证](LICENSE)，保留原作者版权及[第三方声明](THIRD_PARTY_NOTICES.md)。产品名与商标归各自所有者。

**English** — Unofficial Windows x64 community fork of Microsoft FreeHand. Includes Chinese/English UI,
custom model discovery, explicit connectivity and randomized vision checks, and last-request usage metrics.
Requires Git for Windows. Unsigned preview. Commands run with your account permissions without a sandbox.
