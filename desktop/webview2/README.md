# FreeHand Plus · WebView2 轻量版

在 Windows 10/11 x64 上完整解压，双击 `FreeHand Plus.exe`。请保留旁边的 DLL 和 python 文件夹。
需要 .NET Framework 4.8 和
[Microsoft Edge WebView2 Evergreen 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)。
程序内含 Python 3.12。项目自身依赖、Git 和其他开发工具需按项目要求准备。

在「设置 → 模型」添加可信连接。首次试用请使用临时项目。模型能以你的 Windows 权限执行命令，默认没有沙箱，
代码可能发送到你选择的服务。此社区预览包未签名。

关闭窗口默认收进系统托盘，右键托盘图标可退出。可在「设置 → 关于」更改托盘、全局快捷键和新版检查。
更新时请下载并解压到新目录。与 Electron 版共用用户目录下的 .freehand 会话和模型设置。
WebView2 缓存、窗口偏好与草稿备份单独放在 %LOCALAPPDATA%\FreeHand Plus 下。
退出窗口后已有任务继续运行，本地服务空闲后自动退出。

点击发送键左边的麦克风，可按需下载离线语音包（约 260 MB，含 sherpa-onnx、SenseVoice 中英双语模型与 Silero VAD，支持自动标点）。
下载后再次点击麦克风开始录音。点「完成」插入文字，Esc 取消，每次最多 5 分钟。
录音只在本机识别，不保存音频。文字进入普通草稿，确认发送后会交给当前对话模型。
可在「设置 → 关于 → 管理语音包」继续下载或移除。语音包保存在 %LOCALAPPDATA%\FreeHand Plus\voice-zh-en-v2。

[项目主页和使用文档](https://github.com/sxbg321/FreeHand-Plus)
