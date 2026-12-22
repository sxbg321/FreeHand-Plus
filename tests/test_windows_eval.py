"""Cross-platform offline checks for the Windows evaluation harness. No external model requests."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from scripts.eval import grading, run, runner
    from scripts.eval.cases import archive, prepare
finally:
    sys.path.pop(0)


def deliver(root, case):
    for name in case.removed:
        (root / name).unlink()
    for name, data in case.outputs.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def test_eval_catalog_covers_both_groups():
    assert [c.id for c in run.CASES] == [f"{g}{i:02}" for g in "DO" for i in range(1, 21)]
    assert len({c.prompt for c in run.CASES}) == 40
    for case in run.CASES:
        assert case.outputs
        for name in [*case.inputs, *case.outputs]:
            assert ".." not in Path(name).parts and not Path(name).is_absolute()
        assert set(case.removed) <= case.inputs.keys()
        for name, data in case.inputs.items():
            if name.endswith((".xlsx", ".docx")):
                parts = grading.unpack(data)
                assert {"[Content_Types].xml", "_rels/.rels"} <= parts.keys()
                for part in parts.values():
                    ET.fromstring(part)


@pytest.mark.parametrize("case", run.CASES, ids=lambda case: case.id)
def test_reference_passes_but_noop_missing_and_bad_outputs_fail(tmp_path, case):
    env = runner.environment(tmp_path)
    root = tmp_path / "中文 目录"
    root.mkdir()
    prepare(case, root)
    assert grading.grade(case, root, env)
    deliver(root, case)
    assert grading.grade(case, root, env) == ""
    path = root / next(iter(case.outputs))
    expected = path.read_bytes()
    path.unlink()
    assert grading.grade(case, root, env) == "missing"
    path.write_bytes(b"def solve(value): return 0\n" if case.probes else b"wrong")
    assert grading.grade(case, root, env)
    path.write_bytes(expected)
    (root / "unwanted.tmp").write_bytes(b"")
    assert grading.grade(case, root, env) == "extra_file"


def test_preservation_and_semantic_grading(tmp_path):
    case = next(c for c in run.CASES if c.id == "O01")
    prepare(case, tmp_path)
    deliver(tmp_path, case)
    (tmp_path / "报销.csv").write_bytes(b"changed")
    assert grading.grade(case, tmp_path, {}) == "source_changed"
    assert grading.matches("out.csv", b'\xef\xbb\xbf"a","b"\r\n', b"a,b\n", False)
    assert grading.matches("out.json", b'{"a":1, "b":2}', b'{"b":2,"a":1}', False)
    assert not grading.matches("out.json", b'{"a":true}', b'{"a":1}', False)
    assert not grading.matches("out.csv", b"1,2\n", b"01,2\n", False)
    assert not grading.matches("out.zip", archive({"../x": b"abc"}), archive({"x": b"abc"}), False)
    with pytest.raises(ValueError):
        grading.matches("out.json", b'{"x":0,"x":1}', b'{"x":1}', False)


def test_events_discard_free_text_and_require_normal_completion():
    def stream(*events):
        return b"\n".join(json.dumps(e).encode() for e in events)

    result = {"type": "result", "status": "done", "summary": "omit this",
              "usage": {"input_tokens": 2, "extra": "omit this"}}
    issue, values = runner.events(stream({"type": "tool_end", "name": "bash", "result": "[exit 1, 0.1s]"}, result), 0)
    assert not issue and values == {"input_tokens": 2, "shell_errors": 1}
    assert runner.events(stream(result), 1)[0] == "cli"
    assert runner.events(stream(dict(result, status="context_full")), 0)[0] == "cli"
    assert runner.events(stream(result, result), 0)[0] == "protocol"
    assert runner.events(b"bad", 0)[0] == "protocol"
    assert runner.events(b"", 0)[0] == "protocol"


def test_plan_and_missing_credentials_never_launch_a_process(monkeypatch, capsys):
    monkeypatch.setattr(run, "evaluate", lambda *a: pytest.fail("unexpected request"))
    for name in runner.PRESETS:
        monkeypatch.delenv(runner.preset(name).key_env, raising=False)
    assert run.main(["--group", "office"]) == 0
    assert "20 题 × 4" in capsys.readouterr().out
    for args in (["--live"], ["--live", "--model", "glm"], ["--self-check", "--model", "qwen"],
                 ["--model", "unknown"], ["--group", "office", "--case", "D01"]):
        with pytest.raises(SystemExit) as error:
            run.main(args)
        assert error.value.code == 2
    assert runner.preset("kimi=example-v2").model == "example-v2"


def test_isolated_environment_and_command_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("UNRELATED_CONFIG", "unused")
    env = runner.environment(tmp_path)
    assert "UNRELATED_CONFIG" not in env
    assert env["FREEHAND_HOME"] == str(tmp_path / "freehand")
    with pytest.raises(subprocess.TimeoutExpired):
        grading.child([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, env, b"", 0.3)
    monkeypatch.setattr(grading, "OUTPUT_LIMIT", 1024)
    with pytest.raises(grading.OutputLimit):
        grading.child([sys.executable, "-c", "print('x'*100000)"], tmp_path, env, b"", 5)


def test_wrong_encoding_and_literal_names_do_not_pass(tmp_path):
    case = next(c for c in run.CASES if c.id == "O10")
    prepare(case, tmp_path)
    (tmp_path / "导入.csv").write_bytes(case.outputs["导入.csv"][3:])
    assert grading.grade(case, tmp_path, {}) == "wrong_answer"


def test_live_path_with_a_local_stand_in_cannot_pass_by_claiming_completion(tmp_path):
    from fake_providers import FakeChat

    fake = FakeChat([{"content": "任务已完成。"}])
    try:
        target = runner.Target("local", "sample", fake.url)
        mode = "powershell" if os.name == "nt" else "bash"
        row = runner.evaluate(run.CASES[-1], target, 30, mode)
        assert row["issue"] == "missing" and row["model_calls"] == 1
        assert "任务已完成" not in str(row)
        assert len(fake.requests) == 1 and fake.requests[0]["model"] == "sample"
        assert "authorization" not in fake.headers[0]
    finally:
        fake.close()


def test_matrix_saves_each_result_and_resume_skips_completed_pairs(tmp_path, monkeypatch):
    folder = tmp_path / "run"
    cases = [run.CASES[0], run.CASES[-1]]
    targets = [runner.preset(name) for name in runner.PRESETS]
    plan = run.plan(cases, targets, 10, "powershell")
    calls = []

    def complete(case, target, timeout, mode):
        if len(calls) == 3 and not resumed:
            raise KeyboardInterrupt
        calls.append((case.id, target.label))
        return {"case": case.id, "target": target.label, "seconds": 0.25,
                "issue": "timeout" if len(calls) == 2 else "", "shell_errors": 0}

    resumed = False
    monkeypatch.setattr(run, "evaluate", complete)
    with pytest.raises(KeyboardInterrupt):
        run.batch(folder, plan, cases, targets, False)
    assert len(run.load_results(folder / "results.json", plan)) == 3
    resumed = True
    assert run.batch(folder, plan, cases, targets, True) == 1
    assert len(calls) == len(set(calls)) == 8
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "8 / 8" in report and "会话超时" in report and "50.0%" in report
    with pytest.raises(ValueError):
        run.batch(folder, dict(plan, timeout=11), cases, targets, True)
    with pytest.raises(FileExistsError):
        run.batch(folder, plan, cases, targets, False)
    with run.filelock.lock(folder / ".run.lock"):
        with pytest.raises(BlockingIOError):
            run.batch(folder, plan, cases, targets, True)
    broken = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    broken["results"].append(broken["results"][0])
    (folder / "results.json").write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError):
        run.batch(folder, plan, cases, targets, True)


def test_self_check_uses_real_cli_and_scripted_chat_without_credentials(tmp_path, monkeypatch):
    folder = tmp_path / "results"
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "unchanged"))
    args = ["--self-check", "--case", "D03", "--case", "O07", "--out", str(folder)]
    assert run.main(args) == 0
    data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    assert data["plan"]["offline"] and data["plan"]["shell"] == ("powershell" if os.name == "nt" else "bash")
    assert [r["case"] for r in data["results"]] == ["D03", "O07"]
    assert all(r["tool_calls"] == 1 and r["model_calls"] == 2 and r["shell_errors"] == 0 for r in data["results"])
    assert not (tmp_path / "unchanged").exists()
    assert "本地模拟" in (folder / "report.md").read_text(encoding="utf-8")
    assert run.main([*args, "--resume"]) == 0
