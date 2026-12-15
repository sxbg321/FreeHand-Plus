# FreeHand Plus · Windows 便携预览

这个移植版基于微软研究院的 Freehand v0.1.5，复用上游的 Electron 工作台和 agent 运行时。构建目标为 Windows x64。

## 开始试用

1. 把 ZIP 完整解压到一个本地文件夹，再双击 `Freehand Windows.exe`。旁边的文件和 `resources` 文件夹需要一起保留。
2. 在左下角点 **设置 → 模型**，添加一个模型连接。可选 ChatGPT 登录、OpenAI 或 Anthropic API Key，也可配置兼容端点。真实模型用量由所选服务计费或计入配额。
3. 保持对话顶部为 **对话**，先试一句「新建 hello.txt，写入 Hello Freehand，再读出文件内容」。这个模式会为每次对话创建独立的工作文件夹。选定项目文件夹后，命令将在该项目中执行。

### 添加自定义 OpenAI 兼容接口

打开 **设置 → 模型 → 添加连接 → 自定义兼容服务**。填写 API 地址（例如 `https://your-gateway.example/v1`）和 API 密钥（无需认证的服务可留空），选择 Chat Completions 或 Responses，然后点 **获取模型**。选择要使用的默认模型并点 **添加连接**。

Freehand 会读取模型列表，并尝试补齐所选模型公布的显示名称、上下文长度和输出上限。没有提供的参数可在连接的 **高级** 设置里填写。服务没有模型列表时，可以手动填写模型 ID。Windows 桌面首次启动默认显示简体中文，可在 **设置 → 外观 → 语言** 切回英文。

导入模型时，或展开已保存的连接后，可以为当前模型设置 **图片输入**。**自动**使用服务公布的能力，也可按模型选 **支持识图**或**仅文本**。切到仅文本时，可以继续在已有对话中发文字，旧图片仍可在对话中查看。切回支持识图的模型后，原有图片仍可参与对话。

### 测试与统计

在添加连接时或展开已有的 API 连接后，点 **测试连接** 可查看一次短回复的往返耗时。点 **测试识图** 将发送本机随机生成的色块图，核验模型读出的顺序。
每个按钮都会产生一次可能计费的调用，无需提供个人图片。测试不会改变已经保存的识图设置。

国内常用服务包括 DeepSeek、通义千问、Kimi、智谱 GLM、MiniMax、硅基流动、火山方舟和腾讯混元。可用模型以服务商账户为准。
首次请求完成后，输入框下会显示最近一次模型请求的输入 Token 数与上下文上限、缓存命中占输入的比例、平均输出速度（含首字等待）。
未上报的指标显示「—」。与之前的 Windows 中文预览版共用数据目录。

便携包内含 Electron 和 Python。执行 Bash 和使用集成终端需要 [Git for Windows](https://gitforwindows.org/)，无需 WSL。常规安装位置会自动识别。自定义安装可把 Git 的 `cmd` 文件夹加入 `PATH`，并用 `FREEHAND_BASH` 指定 Git Bash 的 `bash.exe` 绝对路径。

这是未签名的社区移植预览。Freehand 会以登录账户权限执行模型生成的命令，沿用上游的无沙箱运行方式。首次试用请选择临时工作区或仓库副本。 [上游安全说明](https://github.com/microsoft/FreeHand/blob/v0.1.5/docs/security.md)

后端设置、模型登录和会话数据默认放在 `%LOCALAPPDATA%\Freehand Windows`，桌面偏好放在 `%APPDATA%\Freehand Windows`。替换解压目录可以升级应用，用户数据保存在上述目录。便携版通过替换文件夹手动更新。

当前验证覆盖 Windows 11 x64，ACP 编辑器集成暂未移植。包内 `windows-source.patch` 可用 `git apply` 应用到上游 `v0.1.5`。

## 从源码构建

在 x64 Windows 安装 Git for Windows、uv 和 Node.js 22.12 或以上。在本分支的源码根目录运行以下命令。

```powershell
uv sync --python 3.12 --extra dev --extra windows --locked
Set-Location desktop
npm.cmd ci
npm.cmd run dist:win
```

运行输出目录 `desktop/dist/win-unpacked` 中的 `Freehand Windows.exe`。便携包保留 Freehand 的 MIT 许可证和第三方许可声明。

## 跟进微软上游 Preview

[Upstream Preview · Windows x64][preview-actions] 每天北京时间 10:23 检查微软 FreeHand Releases。
发现新 Preview 时，按标签对应的提交构建，并把上游改动临时合入本次构建。合并冲突会在运行摘要里列出。解决后可以手动重新运行。

通过 Windows 回归测试后，工作流会打包并从解压目录启动应用，检查工作台能否加载。
打开成功记录的 **Artifacts** 或运行摘要里的下载链接，获取便携 ZIP 和 `SHA256SUMS.txt`。
登录 GitHub 后可下载，默认保留 90 天。保留期内定时任务会跳过已经生成过包的上游提交，过期后会补建。
需要立即检查时，在 `freehand-plus` 分支点击 **Run workflow**。手动运行会重新打包。

ZIP 内的 `build-info.json` 记录上游和 Plus 源码版本，`windows-source.patch` 对应本次上游标签。
试用通过后，可在 Releases 手动上传便携 ZIP 和校验文件。

[preview-actions]: https://github.com/sxbg321/FreeHand-Plus/actions/workflows/windows-preview.yml
