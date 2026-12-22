"""Run with uv run --no-sync python -m scripts.eval.run from the repository root."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import tempfile

from freehand import __version__
from freehand.runtime import filelock, shell

from .cases import development
from .office import office
from .runner import METRICS, PRESETS, ROOT, Target, evaluate, preset

CASES = [*development(), *office()]
ISSUES = {
    "": "通过", "source_changed": "误改原件", "extra_file": "多余文件", "missing": "缺少交付物",
    "wrong_answer": "内容错误", "invalid_output": "格式错误", "unsafe_tree": "文件类型或大小超限",
    "code_error": "代码执行失败", "code_timeout": "代码判分超时", "timeout": "会话超时", "environment": "运行环境异常",
    "output_limit": "输出过大",
    "cli": "会话未正常结束", "protocol": "事件流异常",
}
COUNTERS = {*METRICS, "shell_errors"}


def write(path: Path, content: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(content)
    Path(f.name).replace(path)


def plan(cases, targets, timeout, mode):
    fingerprint = hashlib.sha256()
    package = ROOT / "src" / "freehand"
    for source in [*sorted(Path(__file__).parent.glob("*.py")), *sorted(package.rglob("*.py")), package / "prompt.md"]:
        fingerprint.update(source.read_bytes().replace(b"\r\n", b"\n"))
    return {"schema": 1, "benchmark": fingerprint.hexdigest(), "freehand": __version__,
            "os": platform.platform(), "python": platform.python_version(), "shell": mode,
            "timeout": timeout, "cases": [c.id for c in cases], "targets": [t.label for t in targets],
            "offline": targets[0].name == "offline"}


def load_results(path, manifest):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("plan") != manifest or not isinstance(data.get("results"), list):
        raise ValueError("续跑参数、环境或评测版本不同，请重新指定输出目录。")
    keys = set()
    for row in data["results"]:
        if not isinstance(row, dict) or row.keys() - COUNTERS - {"case", "target", "issue", "seconds"}:
            raise ValueError("无法读取评测记录。")
        key = (row.get("case"), row.get("target"))
        if (key[0] not in manifest["cases"] or key[1] not in manifest["targets"] or key in keys
                or not isinstance(row.get("issue"), str) or row["issue"] not in ISSUES
                or type(row.get("seconds")) not in (float, int)
                or not 0 <= row["seconds"] < 1e8
                or any(type(row[k]) is not int or row[k] < 0 for k in COUNTERS & row.keys())):
            raise ValueError("评测记录无效或重复。")
        keys.add(key)
    return data["results"]


def report(manifest, cases, results):
    offline = manifest["offline"]
    targets = manifest["targets"]
    total = len(cases) * len(targets)
    title = "离线链路自检" if offline else "模型实测"
    lines = [f"# FreeHand Plus · Windows 评测 v1 · {title}", ""]
    if offline:
        lines += ["> 本地模拟服务使用预设答案。通过率只反映运行和判分链路，不能用于判断任何模型的能力。", ""]
    lines += [f"已完成 **{len(results)} / {total}** 项。每项限时 {manifest['timeout']} 秒，"
              f"命令环境为 {manifest['shell']}。", "",
              f"{manifest['os']} · Python {manifest['python']} · FreeHand {manifest['freehand']} · "
              f"代码与题集指纹 {manifest['benchmark'][:12]}", "", "## 汇总", "",
              "| 对象 | 开发 | 办公 | 总通过率 | 中位耗时 | 命令失败次数 |",
              "|---|---:|---:|---:|---:|---:|"]
    for label in targets:
        rows = [r for r in results if r["target"] == label]
        if not rows:
            continue
        def score(prefix):
            part = [r for r in rows if r["case"].startswith(prefix)]
            return f"{sum(not r['issue'] for r in part)}/{len(part)}" if part else "—"

        rate = sum(not r["issue"] for r in rows) / len(rows)
        median = statistics.median(r["seconds"] for r in rows)
        errors = sum(r.get("shell_errors", 0) for r in rows)
        lines.append(f"| {label} | {score('D')} | {score('O')} | {rate:.1%} | {median:.2f} s | {errors} |")
    lines += ["", "通过率按已运行任务计算，包含超时和异常。命令失败次数来自工具事件，已修复的失败也计入。"]
    if not offline:
        lines += ["", "## 调用统计", "", "| 模型 | 已返回用量的任务 | 模型调用 | 工具调用 | 输入 | 缓存命中 | 输出 |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label in targets:
            rows = [r for r in results if r["target"] == label]
            complete = [r for r in rows if all(k in r for k in METRICS)]
            sums = " | ".join(str(sum(r[k] for r in complete)) if complete else "—" for k in METRICS)
            lines.append(f"| {label} | {len(complete)}/{len(rows)} | {sums} |")
        lines += ["", "仅汇总 CLI 返回完整计数的任务。缓存命中属于输入的一部分，实际计费以服务商账单为准。"]
    counts = Counter(r["issue"] for r in results if r["issue"])
    if counts:
        lines += ["", "## 失败分布", ""] + [f"- {ISSUES[k]} {v} 项" for k, v in counts.most_common()]
    lookup = {(r["case"], r["target"]): r for r in results}
    for prefix, group in (("D", "开发"), ("O", "办公")):
        subset = [c for c in cases if c.id.startswith(prefix)]
        if not subset:
            continue
        lines += ["", f"## {group}任务", "", "| 任务 | " + " | ".join(targets) + " |",
                  "|---|" + "---|" * len(targets)]
        for case in subset:
            cells = []
            for label in targets:
                row = lookup.get((case.id, label))
                cells.append(f"{ISSUES[row['issue']]} · {row['seconds']:.2f} s" if row else "待运行")
            lines.append(f"| {case.id} {case.title} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def batch(folder, manifest, cases, targets, resume):
    if not resume:
        folder.mkdir(parents=True, exist_ok=False)
    # Two concurrent resumes would double-charge for the same pending tasks.
    with filelock.lock(folder / ".run.lock", blocking=False):
        return run_pending(folder, manifest, cases, targets, resume)


def run_pending(folder, manifest, cases, targets, resume):
    path = folder / "results.json"
    results = load_results(path, manifest) if resume else []

    def save():
        write(path, json.dumps({"plan": manifest, "results": results}, indent=2, ensure_ascii=False) + "\n")
        write(folder / "report.md", report(manifest, cases, results))

    save()
    done = {(row["case"], row["target"]) for row in results}
    for case in cases:
        for target in targets:
            if (case.id, target.label) in done:
                continue
            row = evaluate(case, target, manifest["timeout"], manifest["shell"])
            results.append(row)
            save()
            print(f"{case.id} {case.title} · {target.label} · {ISSUES[row['issue']]} · {row['seconds']:.2f}s",
                  flush=True)
    return int(any(r["issue"] for r in results))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Windows 开发与办公评测。默认只列任务，不调用模型。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--self-check", action="store_true", help="在本机模拟模型服务，走完整命令行和判分流程")
    mode.add_argument("--live", action="store_true", help="使用真实服务，产生费用，并执行模型生成的命令和代码")
    parser.add_argument("--model", action="append", default=[], help="deepseek、qwen、glm、kimi 或 预设=模型ID，可重复")
    parser.add_argument("--group", choices=["dev", "office"])
    parser.add_argument("--case", action="append", choices=[c.id for c in CASES], default=[])
    parser.add_argument("--shell", choices=["powershell", "bash"], default="powershell" if os.name == "nt" else "bash")
    parser.add_argument("--timeout", type=int, default=180, help="单次 CLI 的墙钟时间上限（秒）")
    parser.add_argument("--out", type=Path, help="新建的结果目录，默认 build/eval/时间戳")
    parser.add_argument("--resume", action="store_true", help="在同一配置下跳过已记录任务，须指定 --out")
    args = parser.parse_args(argv)
    cases = [c for c in CASES if (not args.group or c.group == args.group) and (not args.case or c.id in args.case)]
    if not cases or not 1 <= args.timeout <= 3600:
        parser.error("任务集不能为空，超时须在 1 到 3600 秒之间。")
    if args.resume and args.out is None:
        parser.error("续跑须指定 --out。")
    if args.self_check and args.model:
        parser.error("离线自检不能指定真实模型。")
    try:
        targets = [preset(spec) for spec in (args.model or PRESETS)]
    except ValueError as exc:
        parser.error(str(exc))
    if len({t.label for t in targets}) != len(targets):
        parser.error("模型不能重复。")
    if not args.live and not args.self_check:
        for case in cases:
            print(f"{case.id}  {case.title}  {case.request}")
        print(f"\n计划 {len(cases)} 题 × {len(targets)} 个模型，尚未执行。")
        for t in targets:
            print(t.label, t.key_env, "已配置" if os.environ.get(t.key_env) else "未配置")
        return 0
    if args.self_check:
        targets = [Target("offline", "reference", "")]
    elif not args.model:
        parser.error("真实评测须明确指定至少一个 --model。")
    missing = [t.key_env for t in targets if t.key_env and not os.environ.get(t.key_env, "").strip()]
    if missing:
        parser.error("未发起请求。缺少环境变量 " + ", ".join(sorted(set(missing))))
    if os.name == "nt" and shell.windows_shells(args.shell)["active"] != args.shell:
        parser.error("所选命令环境不可用。")
    if os.name != "nt" and args.shell != "bash":
        parser.error("只有 Windows 支持本套件中的 PowerShell 模式。")
    now = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%fZ")
    folder = (args.out or ROOT / "build" / "eval" / now).resolve()
    manifest = plan(cases, targets, args.timeout, args.shell)
    print(f"{len(cases)} × {len(targets)} 项，报告写入 {folder / 'report.md'}", flush=True)
    try:
        return batch(folder, manifest, cases, targets, args.resume)
    except FileExistsError:
        parser.error("输出目录已存在。请使用新目录或 --resume。")
    except BlockingIOError:
        parser.error("其他评测进程正在使用这个结果目录。")
    except (ValueError, OSError) as exc:
        parser.error(f"无法执行评测或写入报告。{exc}")
    except KeyboardInterrupt:
        print("已停止，已完成的结果可续跑。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
