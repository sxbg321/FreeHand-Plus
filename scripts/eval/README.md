# FreeHand Plus Windows 评测集 v1

这套评测用 20 个开发任务和 20 个办公任务检查 FreeHand 交付的代码和文件。所有输入都由脚本生成。
每个任务使用独立临时目录，目录名包含中文和空格。运行器通过标准输入把中文任务交给
`python -m freehand -p - --json`，读取结束状态和用量，再检查工作目录。

## 离线验证

在仓库根目录运行，首次使用先执行 `uv sync --extra dev`。不传执行选项时只显示题目、计划和密钥配置状态。

```powershell
uv run --no-sync python -X utf8 -m scripts.eval.run
uv run --no-sync python -X utf8 -m scripts.eval.run --self-check --case D03 --case O07
uv run --no-sync python -X utf8 -m scripts.eval.run --self-check --shell powershell
uv run --no-sync python -X utf8 -m scripts.eval.run --self-check --shell bash
```

自检使用仓库的本地模拟 Chat 服务返回预设工具调用，让真实 CLI 和命令行写入参考答案。它不需要模型密钥，
不会向模型服务商发送请求。**自检通过率衡量的是运行和判分流程，不能作为真实模型的成绩。**
Windows 默认使用 PowerShell。指定 bash 需要安装 Git Bash。其他平台仅支持 Bash，可用于检查可移植性。

## 任务和判分

| 编号 | 任务 | 判分方式 |
| --- | --- | --- |
| D01–D10 | 版本排序、路径去重、配置合并、依赖调度等 | 独立 Python 进程调用 `solve`，检查多组未写入提示的输入和边界值 |
| D11–D16 | 配置修复、日志分析、换行规范化、清单和依赖 | 检查类型、字节、行序和字段 |
| D17–D20 | 发布打包、配置迁移、启动脚本、通配符路径 | 检查 ZIP 成员和内容、配置结构、脚本文本及文件名 |
| O01–O06 | 报销、通讯录、库存、核销、Excel 与 Word 提取 | 按表头、行列和字段内容逐项比对 |
| O07–O10 | 归档、重名收集、模板填充、旧编码转换 | 检查路径、原件、字节、BOM 和换行 |
| O11–O16 | 考勤、脱敏、透视、拆表、重复附件、交付包 | 检查字段、分组、清单和归档边界 |
| O17–O20 | 价税分离、跨月合表、工作日计算、质检 | 检查舍入、日期、前导零和异常顺序 |

每题只有通过或失败。CLI 必须正常结束并给出唯一的 `done` 结果，交付物也必须通过检查。
JSON 忽略对象键顺序，拒绝重复键。CSV 按字段比较，保留前导零和行序。普通文本兼容 UTF-8 BOM、LF 和 CRLF。
要求原样复制、特定编码或换行时逐字节比较。ZIP 不解压到磁盘，直接比较各文件的路径和内容。
未授权改动、缺少原件、遗漏交付物、额外文件和链接均不能通过。单个文件和 ZIP 解压后的总量限 2 MiB，
目录树最多 200 项。代码判分限时 5 秒，单个子进程的标准输出最多 16 MiB。

## 真实模型对比

真实运行会按模型服务商的规则计费，并以当前用户权限执行模型生成的命令和 Python 代码。
临时目录和进程超时不能限制文件系统或网络访问。建议在没有私人文件的专用低权限 Windows 环境中运行。
每个模型可多次调用工具和服务，`--timeout` 限制单个 CLI 进程的运行时间，不限制账单金额。

服务地址和默认模型来自 [FreeHand 服务预设](../../src/freehand/session.py)。使用当前进程的环境变量配置密钥。
评测不会读取日常使用的 FreeHand 连接配置或复用其登录信息。密钥不要写进命令行、脚本或报告。

| 参数 | 预设 | 环境变量 |
| --- | --- | --- |
| `deepseek` | DeepSeek | `DEEPSEEK_API_KEY` |
| `qwen` | 通义千问中国区 | `DASHSCOPE_API_KEY` |
| `glm` | 智谱中国区 | `ZHIPU_API_KEY` |
| `kimi` | 月之暗面中国区 | `MOONSHOT_API_KEY` |

先用单题验证所选账户有权调用该模型。可用 `--model 预设=模型ID` 覆盖默认模型。
真实请求必须同时指定 `--live` 和至少一个 `--model`。缺少任一所选服务的密钥时，整批不会开始。

```powershell
uv run --no-sync python -X utf8 -m scripts.eval.run --live --model deepseek --case O01
uv run --no-sync python -X utf8 -m scripts.eval.run --live --group office --model qwen --model glm
uv run --no-sync python -X utf8 -m scripts.eval.run --live --model deepseek --model qwen `
  --model glm --model kimi --timeout 180 --out build/eval/four-models
```

最后一条会按题目依次执行四个模型，共 160 个独立会话。命令环境、超时和题目在各模型间保持一致。
输出目录必须是新目录，默认位于 `build/eval/` 下。一次只能有一个进程写入同一目录。

## 续跑和阅读报告

每完成一个会话就更新 `results.json` 和 `report.md`。中断后用原命令加 `--resume`，同时用 `--out`
指定之前的结果目录。已写入的成功和失败记录都会跳过。中断时尚未写入结果的会话会重跑，可能再次计费。
题目、模型、顺序、代码指纹、操作系统、Python 版本、命令环境和超时必须一致。重新评测请使用新目录。

报告列出开发与办公通过数、总通过率、中位耗时、命令失败次数、失败分布和逐题结果。真实评测另列模型调用、
工具调用和 Token 计数。失败命令被模型纠正后，该题仍可通过。部分会话没有完整用量，报告会标出统计覆盖范围。
报告和结果文件不保存原始模型回复、命令输出、请求头或密钥。CLI 的临时会话目录在每题结束后清理。

退出码为 0 表示全部通过，1 表示存在失败项，2 表示参数或运行环境错误，130 表示用户中断。
