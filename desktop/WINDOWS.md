# FreeHand Plus · Windows 便携版使用与构建指南

从 v0.1.5-plus.4 起，Windows x64 便携包使用 C#、WinForms 和系统 WebView2，复用现有 Web 工作台和 Agent 后端。
下载约 23 MiB，解压约 74 MiB。旧的 Electron 构建仍可从源码生成。

## 开始试用

1. 在 Windows 10/11 x64 完整解压到新目录，保留 DLL 和 `python` 文件夹，双击 `FreeHand Plus.exe`。
   需要 .NET Framework 4.8 和 [WebView2 Evergreen 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)。
   如果提示缺少运行时，请使用微软官方安装程序。浏览器缓存占用的磁盘空间不计入 ZIP 大小。
2. 在左下角点 **设置 → 模型**，添加一个模型连接（或使用 **导入配置** 加载已有 JSON）。可选 14 家国内服务商预设、ChatGPT 登录、OpenAI / Anthropic API Key、Ollama / LM Studio 或任意兼容端点。
3. 保持对话顶部为 **对话**，先试一句「新建 hello.txt，写入 Hello Freehand，再读出文件内容」。每个独立对话会创建自己的工作文件夹；选定项目文件夹后，命令将在该项目中执行。

### 原生 PowerShell 与命令行环境

便携包内含一套 Python 3.12，供本地服务及命令行使用。无需 WSL，也**不再强依赖 Git Bash**。

- 默认自动模式（`auto`）：已安装 Git Bash 时优先使用 Git Bash，未安装时自动无缝回退到 Windows 原生 PowerShell（优先 `pwsh.exe`，其次系统自带 `powershell.exe`）。
- 可在 **设置 → 通用 → Windows 命令行环境** 或环境变量 `FREEHAND_SHELL`（`auto` / `powershell` / `bash`）中随时切换；如需指定自定义路径，可设置 `FREEHAND_POWERSHELL` 或 `FREEHAND_BASH`。
- 如需使用侧栏的 Git 版本控制面板，建议按需安装 [Git for Windows](https://gitforwindows.org/)。

### 模型导入、测试与配置迁移

- 打开 **设置 → 模型 → 添加连接**，选择 DeepSeek、通义千问、Kimi、智谱 GLM、MiniMax、硅基流动、火山方舟、腾讯混元、百度千帆、阶跃星辰、零一万物、百川智能、讯飞星火、魔搭社区或自定义兼容服务。
- 点击 **获取模型** 自动拉取模型列表与上下文/输出/识图元数据；通过 **导出配置 / 导入配置** 可按 JSON 迁移模型配置（默认不含密钥，备份时可显式勾选包含已保存密钥）。
- 点击 **测试连接**、**测试延迟**（首字 TTFT + 3 次往返延迟）或 **测试识图**（随机色块图验证，可一键应用识图设置）。

### Token 与人民币（¥）统计、托盘自动更新、MCP/Skills 与多智能体

- **设置 → 用量**：支持 `¥ 人民币 / $ 美元 / 双币` 切换、汇率设置、内置常见国产模型人民币单价与自定义单价、缓存命中率统计及账单 CSV 导出。
- **系统托盘与自动更新**：默认支持关闭窗口最小化到托盘、托盘菜单快捷新建会话与检查更新；可在 **设置 → 关于** 开关托盘最小化、自动检查更新并切换预览版/稳定版通道。
- **MCP & Skills 图形化管理**：支持 Stdio/HTTP MCP 表单、预设模板、`mcpServers` JSON 导入导出、在线工具测试；Skills 支持用户/项目筛选、启停开关、模板库与 Markdown 预览。
- **多智能体协作**：在侧边面板切换至 **多智能体**，支持开发+审查、多模型并行对比、架构→开发→测试流水线，以及跨智能体交接与结果汇总。

### 数据目录与安全提示

这是未签名的社区版本。Freehand 会以当前 Windows 账户权限执行命令，沿用上游的无沙箱运行方式。首次试用请选择临时工作区或仓库副本。[上游安全说明](https://github.com/microsoft/FreeHand/blob/v0.1.5/docs/security.md)

后端设置、模型登录和会话数据默认放在 `%LOCALAPPDATA%\Freehand Windows`，桌面偏好放在 `%APPDATA%\Freehand Windows`。替换解压目录即可升级应用，原有用户数据自动保留。

## 从源码构建

### WebView2 轻量版

在 Windows x64 安装 uv 和 .NET Framework 4.8。构建脚本使用系统的 Framework64 C# 编译器、Windows PowerShell
及固定版本、校验 SHA-256 的 WebView2 SDK。运行以下命令会在临时目录解压成品，启动隐藏窗口，检查工作台、
本地服务认证、设置读写和带中文路径的附件。测试不调用模型。构建时需要联网下载未缓存的依赖。

```powershell
Set-Location desktop
.\scripts\build-webview2.cmd --smoke
```

已安装 Node.js 时也可用 `npm.cmd run dist:webview2 -- --smoke`，无需安装 Electron 依赖。
产物为 `desktop/dist/FreeHand-Plus-<版本>-win-x64.zip` 和 `desktop/dist/SHA256SUMS.txt`。
Plus 发行号由 `desktop/package.json` 中的 `freehandPlusVersion` 指定，上游核心版本独立维护。

### Electron 兼容构建

在 x64 Windows 安装 uv 和 Node.js 22.12 或以上。在本分支的源码根目录运行以下命令：

```powershell
uv sync --python 3.12 --extra dev --extra windows --locked
Set-Location desktop
npm.cmd ci
npm.cmd run dist:win
```

运行输出目录 `desktop/dist/win-unpacked` 中的 `Freehand Windows.exe`。便携包保留 Freehand 的 MIT 许可证和第三方许可声明。

## 跟进微软上游 Preview

[Upstream Preview · Windows x64][preview-actions] 每天北京时间 10:23 检查微软 FreeHand Releases。
发现新 Preview 时，按标签对应的提交合入上游改动，运行离线回归测试，构建轻量 **WebView2** 便携包并执行解压冒烟验证。
通过后除上传 Actions **Artifacts** 外，还会自动发布对应的 GitHub Pre-release（`<上游版本>-preview`）及 `SHA256SUMS.txt`。
若与上游存在合并冲突，冲突文件列表会输出在运行摘要中，解决后重新运行即可。

[preview-actions]: https://github.com/sxbg321/FreeHand-Plus/actions/workflows/windows-preview.yml
