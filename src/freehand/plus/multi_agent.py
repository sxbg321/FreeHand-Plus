"""Human-driven Multi-Agent Collaboration Workbench built on top of FreeHand sessions.

No changes to prompt.md, tool_specs, or the runtime loop: each collaborating agent is a normal FreeHand session
orchestrated explicitly by the user in parallel broadcast, sequential pipeline, handoff, or synthesis workflows.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from typing import Any
import uuid

from freehand import connections, session
from freehand.plus import pricing
from freehand.control import history
from freehand.runtime import auth, filelock
from freehand.workbench import WorkbenchError, require

TEAM_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "coder-reviewer",
        "name": "Coder + Reviewer",
        "name_zh": "开发 + 审查接力",
        "description": "Implementer writes the solution first; Reviewer audits bugs and edge cases next.",
        "description_zh": "先由开发智能体实现功能，再自动交接给审查智能体排查缺陷与边界问题。",
        "mode": "pipeline",
        "agents": [
            {"id": "dev", "name": "开发工程师",
             "role": "负责理解需求、编写清晰可靠的实现代码并运行相关测试，最后总结改动文件与验证结果。"},
            {"id": "reviewer", "name": "代码审查员",
             "role": "独立审查前序改动与代码逻辑，重点指出潜在 Bug、边界缺陷与回归风险，给出具体修改建议。"},
        ],
    },
    {
        "id": "arena",
        "name": "Multi-Model Parallel Arena",
        "name_zh": "多模型并行对比",
        "description": "Broadcast the same prompt to multiple models in parallel and compare replies & CNY cost.",
        "description_zh": "将同一任务同时广播给多个不同模型并行执行，并排对比回复质量、耗时与人民币费用。",
        "mode": "parallel",
        "agents": [
            {"id": "model-a", "name": "方案 A",
             "role": "独立分析任务并给出清晰、直接、高质量的解答或方案。"},
            {"id": "model-b", "name": "方案 B",
             "role": "从另一视角独立分析同一任务，提出备选思路或更优实现方案。"},
        ],
    },
    {
        "id": "arch-dev-qa",
        "name": "Architect → Dev → QA Pipeline",
        "name_zh": "架构 → 开发 → 测试流水线",
        "description": "Three-stage delivery workflow: design, implement, then verify with tests.",
        "description_zh": "三阶段协同流水线：架构拆解方案 → 开发落地实现 → 测试补充用例并验证。",
        "mode": "pipeline",
        "agents": [
            {"id": "architect", "name": "架构师",
             "role": "分析任务目标与代码结构，输出清晰、可执行的设计与改动清单，不直接大面积改代码。"},
            {"id": "developer", "name": "核心开发",
             "role": "严格按照前序架构方案完成代码实现，保持改动简洁清晰。"},
            {"id": "qa", "name": "测试工程师",
             "role": "针对前序改动编写并运行针对性测试，验证正常路径与异常边界并汇报结果。"},
        ],
    },
]


def _store_path() -> Path:
    return auth.home() / "multi_agent.json"


def _lock_path() -> Path:
    return auth.home() / "multi_agent.lock"


def _read_store() -> dict[str, Any]:
    path = _store_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("teams"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "teams": {}}


def _write_store(data: dict[str, Any]) -> None:
    session._atomic_write_json(_store_path(), data)


def _last_assistant_text(session_dir: Path) -> str:
    turns = history(session_dir)
    for item in reversed(turns):
        if item.get("type") == "assistant" and item.get("text"):
            return str(item["text"]).strip()
    return ""


def _clean_agents(raw: Any) -> list[dict[str, Any]]:
    require(isinstance(raw, list) and 1 <= len(raw) <= 6, "A team must have between 1 and 6 agents.")
    cleaned = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        require(isinstance(item, dict), f"Agent #{idx + 1} must be an object.")
        name = str(item.get("name") or "").strip()
        require(0 < len(name) <= 60, f"Agent #{idx + 1} needs a name (1–60 characters).")
        aid = str(item.get("id") or f"a{idx + 1}").strip()
        if not aid or aid in seen:
            aid = f"a{idx + 1}-{uuid.uuid4().hex[:4]}"
        seen.add(aid)
        role = str(item.get("role") or "").strip()[:4000]
        conn_id = str(item.get("connection_id") or "").strip()[:80]
        model = str(item.get("model") or "").strip()[:200]
        sid = str(item.get("session_id") or "").strip()[:80]
        cleaned.append({
            "id": aid,
            "name": name,
            "role": role,
            "connection_id": conn_id,
            "model": model,
            "session_id": sid,
        })
    return cleaned


class Coordinator:
    """Manages multi-agent teams and runs inside a Hub instance."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub
        self._lock = threading.RLock()
        self._stops: dict[str, threading.Event] = {}

    def overview(self, cwd: Path | None = None) -> dict[str, Any]:
        with filelock.lock(_lock_path()):
            store = _read_store()
        teams = list(store["teams"].values())
        teams.sort(key=lambda t: float(t.get("updated") or 0), reverse=True)
        # Refresh live running step snapshots from active controllers
        billing = pricing.usage_settings()
        for team in teams:
            for run in team.get("runs") or []:
                if run.get("status") != "running":
                    continue
                for step in run.get("steps") or []:
                    sid = step.get("session_id")
                    if not sid:
                        continue
                    c = self.hub.controllers.get(sid)
                    if c:
                        meta = c.agent.meta or {}
                        cfg = c.agent.cfg or {}
                        inp = int(meta.get("input_tokens") or 0)
                        cached = int(meta.get("cached_tokens") or 0)
                        written = int(meta.get("cache_write_tokens") or 0)
                        out = int(meta.get("output_tokens") or 0)
                        usd, cny, _ = pricing.compute_cost(
                            str(cfg.get("model") or ""), inp, cached, written, out,
                            recorded_usd=float(meta.get("cost_usd") or 0),
                            recorded_known=bool(meta.get("cost_known", True)),
                            billing=billing,
                        )
                        step["input_tokens"] = inp
                        step["output_tokens"] = out
                        step["cost_usd"] = round(usd, 6)
                        step["cost_cny"] = round(cny, 4)
                        if c.busy:
                            step["doing"] = c.doing
        return {
            "teams": teams,
            "templates": TEAM_TEMPLATES,
            "cwd": str(cwd) if cwd else str(self.hub.cwd),
        }

    def mutate_team(self, data: dict[str, Any], default_cwd: Path | None = None) -> dict[str, Any]:
        require(isinstance(data, dict), "Invalid team request.")
        op = data.get("operation", "save")
        require(op in ("save", "delete", "from-template"), "Unknown team operation.")
        with filelock.lock(_lock_path()):
            store = _read_store()
            teams = store["teams"]
            if op == "delete":
                tid = str(data.get("id") or "")
                require(tid in teams, "Team not found.", 404)
                require(data.get("confirm") is True, "Confirm deleting this team.")
                self.stop_run(tid)
                del teams[tid]
                _write_store(store)
                return {"ok": True, "id": tid}

            if op == "from-template":
                tpl_id = str(data.get("template") or "")
                tpl = next((t for t in TEAM_TEMPLATES if t["id"] == tpl_id), None)
                require(tpl is not None, "Unknown team template.", 404)
                tid = "team-" + uuid.uuid4().hex[:10]
                now = time.time()
                cwd = str(Path(str(data.get("cwd") or default_cwd or self.hub.cwd)).expanduser().resolve())
                team = {
                    "id": tid,
                    "name": str(data.get("name") or tpl["name_zh"]).strip()[:80],
                    "cwd": cwd,
                    "mode": tpl["mode"],
                    "agents": _clean_agents(tpl["agents"]),
                    "runs": [],
                    "created": now,
                    "updated": now,
                }
                teams[tid] = team
                _write_store(store)
                return {"ok": True, "team": team}

            tid = str(data.get("id") or "").strip() or ("team-" + uuid.uuid4().hex[:10])
            name = str(data.get("name") or "").strip()
            require(0 < len(name) <= 80, "Team name must be 1–80 characters.")
            mode = str(data.get("mode") or "parallel")
            require(mode in ("parallel", "pipeline"), "Mode must be parallel or pipeline.")
            agents = _clean_agents(data.get("agents"))
            raw_cwd = data.get("cwd") or (teams.get(tid) or {}).get("cwd") or default_cwd or self.hub.cwd
            cwd_path = Path(str(raw_cwd)).expanduser().resolve()
            require(cwd_path.is_dir(), "Working folder does not exist.")
            now = time.time()
            existing = teams.get(tid)
            if existing:
                # Preserve existing agent session links when IDs match
                old_by_id = {a["id"]: a for a in existing.get("agents") or []}
                for a in agents:
                    if not a["session_id"] and a["id"] in old_by_id:
                        a["session_id"] = old_by_id[a["id"]].get("session_id", "")
            team = {
                "id": tid,
                "name": name,
                "cwd": str(cwd_path),
                "mode": mode,
                "agents": agents,
                "runs": (existing.get("runs") or [])[-20:] if existing else [],
                "created": existing.get("created", now) if existing else now,
                "updated": now,
            }
            require(len(teams) < 50 or tid in teams, "At most 50 collaboration teams can be saved.")
            teams[tid] = team
            _write_store(store)
            return {"ok": True, "team": team}

    def _ensure_agent_session(self, team_cwd: Path, agent_cfg: dict[str, Any], *, fresh: bool = False) -> str:
        existing_sid = agent_cfg.get("session_id") or ""
        if existing_sid and not fresh:
            sdir = session.sessions_dir() / existing_sid
            if (sdir / "session.json").is_file():
                # Update model override if changed
                if agent_cfg.get("model"):
                    c = self.hub.controller(existing_sid)
                    if c.agent.cfg.get("model") != agent_cfg["model"]:
                        c.set_model(agent_cfg["model"])
                return existing_sid
        overrides: dict[str, Any] | None = None
        conn_id = agent_cfg.get("connection_id") or ""
        if conn_id:
            try:
                picked = connections.picker_config(conn_id, team_cwd)
                overrides = {k: picked[k] for k in session.CONNECTION_SETTINGS if k in picked}
                overrides["connection_id"] = conn_id
            except WorkbenchError:
                overrides = None
        if agent_cfg.get("model"):
            overrides = {**(overrides or {}), "model": agent_cfg["model"]}
        sdir = session.create(team_cwd, interactive=True, overrides=overrides)
        # Set a clear session title so the sidebar identifies this collaborating agent
        spath = sdir / "session.json"
        sdata = json.loads(spath.read_text(encoding="utf-8"))
        sdata["title"] = f"[{agent_cfg['name']}]"
        session._atomic_write_json(spath, sdata)
        return sdir.name

    def _update_run_step(self, tid: str, run_id: str, agent_id: str, patch: dict[str, Any]) -> None:
        with filelock.lock(_lock_path()):
            store = _read_store()
            team = store["teams"].get(tid)
            if not team:
                return
            run = next((r for r in team.get("runs") or [] if r["id"] == run_id), None)
            if not run:
                return
            for step in run.get("steps") or []:
                if step["agent_id"] == agent_id:
                    step.update(patch)
                    break
            if "session_id" in patch and patch["session_id"]:
                for a in team.get("agents") or []:
                    if a["id"] == agent_id:
                        a["session_id"] = patch["session_id"]
                        break
            team["updated"] = time.time()
            _write_store(store)

    def _finish_run(self, tid: str, run_id: str, status: str) -> None:
        with filelock.lock(_lock_path()):
            store = _read_store()
            team = store["teams"].get(tid)
            if not team:
                return
            run = next((r for r in team.get("runs") or [] if r["id"] == run_id), None)
            if run:
                run["status"] = status
                run["finished"] = time.time()
                team["updated"] = run["finished"]
                _write_store(store)

    def _run_one_agent(
        self,
        tid: str,
        run_id: str,
        team_cwd: Path,
        agent_cfg: dict[str, Any],
        prompt: str,
        stop_event: threading.Event,
        *,
        fresh: bool = False,
    ) -> dict[str, Any]:
        if stop_event.is_set():
            self._update_run_step(tid, run_id, agent_cfg["id"], {"status": "stopped"})
            return {"status": "stopped", "reply": ""}
        t0 = time.monotonic()
        try:
            sid = self._ensure_agent_session(team_cwd, agent_cfg, fresh=fresh)
            self._update_run_step(tid, run_id, agent_cfg["id"], {"session_id": sid, "status": "running"})
            ctl = self.hub.controller(sid)
            res = ctl.send(prompt)
            if res != "started":
                raise RuntimeError(f"Agent session did not start ({res}).")
            worker = ctl.worker
            while worker is not None and worker.is_alive():
                if stop_event.is_set():
                    ctl.stop()
                    worker.join(timeout=5)
                    break
                worker.join(timeout=0.1)
            elapsed = round(time.monotonic() - t0, 2)
            reply = _last_assistant_text(ctl.dir)
            meta = ctl.agent.meta or {}
            cfg = ctl.agent.cfg or {}
            billing = pricing.usage_settings()
            inp = int(meta.get("input_tokens") or 0)
            cached = int(meta.get("cached_tokens") or 0)
            written = int(meta.get("cache_write_tokens") or 0)
            out = int(meta.get("output_tokens") or 0)
            usd, cny, _ = pricing.compute_cost(
                str(cfg.get("model") or ""), inp, cached, written, out,
                recorded_usd=float(meta.get("cost_usd") or 0),
                recorded_known=bool(meta.get("cost_known", True)),
                billing=billing,
            )
            err = ""
            if stop_event.is_set():
                status = "stopped"
            elif meta.get("status") == "error":
                status = "error"
                err = str(meta.get("last_error") or "Agent turn ended with an error.")
            else:
                status = "done"
            patch = {
                "session_id": sid,
                "status": status,
                "reply": reply,
                "error": err,
                "model": str(cfg.get("model") or ""),
                "input_tokens": inp,
                "output_tokens": out,
                "cost_usd": round(usd, 6),
                "cost_cny": round(cny, 4),
                "elapsed_s": elapsed,
            }
            self._update_run_step(tid, run_id, agent_cfg["id"], patch)
            return patch
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.monotonic() - t0, 2)
            patch = {"status": "error", "error": str(exc), "elapsed_s": elapsed, "reply": ""}
            self._update_run_step(tid, run_id, agent_cfg["id"], patch)
            return patch

    def start_run(self, data: dict[str, Any]) -> dict[str, Any]:
        require(isinstance(data, dict), "Invalid run request.")
        tid = str(data.get("id") or "")
        task = str(data.get("task") or "").strip()
        require(0 < len(task) <= 50_000, "Enter a task for the team (1–50,000 characters).")
        fresh = bool(data.get("fresh", False))
        with filelock.lock(_lock_path()):
            store = _read_store()
            team = store["teams"].get(tid)
            require(team is not None, "Team not found.", 404)
            mode = str(data.get("mode") or team.get("mode") or "parallel")
            require(mode in ("parallel", "pipeline"), "Mode must be parallel or pipeline.")
            raw_selected = data.get("agent_ids")
            if isinstance(raw_selected, list) and raw_selected:
                chosen_ids = set(str(x) for x in raw_selected)
                agents = [a for a in team["agents"] if a["id"] in chosen_ids]
            else:
                agents = list(team["agents"])
            require(bool(agents), "Select at least one agent.")
            run_id = "run-" + uuid.uuid4().hex[:10]
            run = {
                "id": run_id,
                "mode": mode,
                "task": task,
                "started": time.time(),
                "finished": None,
                "status": "running",
                "steps": [
                    {
                        "agent_id": a["id"],
                        "agent_name": a["name"],
                        "session_id": a.get("session_id", ""),
                        "status": "queued",
                        "reply": "",
                        "error": "",
                        "model": a.get("model", ""),
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cost_usd": 0.0,
                        "cost_cny": 0.0,
                        "elapsed_s": 0.0,
                    }
                    for a in agents
                ],
            }
            team.setdefault("runs", []).append(run)
            team["runs"] = team["runs"][-20:]
            team["updated"] = run["started"]
            team_cwd = Path(team["cwd"])
            _write_store(store)

        stop_event = threading.Event()
        with self._lock:
            self._stops[tid] = stop_event

        def compose_prompt(agent_cfg: dict[str, Any], prev_outputs: list[tuple[str, str]]) -> str:
            parts = []
            if agent_cfg.get("role"):
                parts.append(f"[协作角色：{agent_cfg['name']}]\n{agent_cfg['role']}")
            parts.append(f"[任务]\n{task}")
            if prev_outputs:
                ctx = "\n\n".join(f"--- 来自「{nm}」的产出 ---\n{txt}" for nm, txt in prev_outputs if txt)
                if ctx:
                    parts.append(f"[前序智能体产出]\n{ctx}")
            return "\n\n".join(parts)

        def runner() -> None:
            outcomes: list[str] = []
            try:
                if mode == "parallel":
                    threads: list[threading.Thread] = []
                    results: list[dict[str, Any]] = [{}] * len(agents)

                    def work(idx: int, ag: dict[str, Any]) -> None:
                        results[idx] = self._run_one_agent(
                            tid, run_id, team_cwd, ag, compose_prompt(ag, []), stop_event, fresh=fresh
                        )

                    for i, ag in enumerate(agents):
                        th = threading.Thread(target=work, args=(i, ag), daemon=True, name=f"ma-{run_id}-{i}")
                        threads.append(th)
                        th.start()
                    for th in threads:
                        th.join()
                    outcomes = [r.get("status", "error") for r in results]
                else:
                    prev: list[tuple[str, str]] = []
                    for ag in agents:
                        res = self._run_one_agent(
                            tid, run_id, team_cwd, ag, compose_prompt(ag, prev), stop_event, fresh=fresh
                        )
                        outcomes.append(res.get("status", "error"))
                        if res.get("status") != "done":
                            break
                        prev.append((ag["name"], res.get("reply") or ""))
            finally:
                if stop_event.is_set():
                    final_status = "stopped"
                elif any(s == "error" for s in outcomes):
                    final_status = "error"
                else:
                    final_status = "done"
                self._finish_run(tid, run_id, final_status)
                with self._lock:
                    if self._stops.get(tid) is stop_event:
                        self._stops.pop(tid, None)

        threading.Thread(target=runner, daemon=True, name=f"ma-{run_id}").start()
        return {"ok": True, "run": run}

    def active_count(self) -> int:
        with self._lock:
            return len(self._stops)

    def stop_all(self) -> None:
        with self._lock:
            events = list(self._stops.values())
        for ev in events:
            ev.set()

    def stop_run(self, tid: str) -> dict[str, Any]:
        with self._lock:
            ev = self._stops.get(tid)
            if ev:
                ev.set()
        with filelock.lock(_lock_path()):
            store = _read_store()
            team = store["teams"].get(tid)
            if team:
                for run in team.get("runs") or []:
                    if run.get("status") == "running":
                        for step in run.get("steps") or []:
                            sid = step.get("session_id")
                            if sid and sid in self.hub.controllers:
                                self.hub.controllers[sid].stop()
        return {"ok": True}

    def handoff(self, data: dict[str, Any]) -> dict[str, Any]:
        """Forward one agent's reply directly to another agent, or synthesize all replies from a run."""
        require(isinstance(data, dict), "Invalid handoff request.")
        tid = str(data.get("id") or "")
        run_id = str(data.get("run_id") or "")
        target_agent_id = str(data.get("target_agent_id") or "")
        source_agent_id = str(data.get("source_agent_id") or "")  # empty => synthesize all done steps
        note = str(data.get("note") or "").strip()[:10_000]
        with filelock.lock(_lock_path()):
            store = _read_store()
            team = store["teams"].get(tid)
            require(team is not None, "Team not found.", 404)
            run = next((r for r in team.get("runs") or [] if r["id"] == run_id), None)
            require(run is not None, "Run not found.", 404)
            target = next((a for a in team["agents"] if a["id"] == target_agent_id), None)
            require(target is not None, "Target agent not found.", 404)
            if source_agent_id:
                src = next((s for s in run.get("steps") or [] if s["agent_id"] == source_agent_id), None)
                require(src is not None and src.get("reply"), "Source agent has no reply to hand off.")
                sources = [(src["agent_name"], src["reply"])]
                kind = "handoff"
            else:
                sources = [(s["agent_name"], s["reply"]) for s in run.get("steps") or [] if s.get("reply")]
                require(bool(sources), "No agent replies available to synthesize.")
                kind = "synthesize"
            team_cwd = Path(team["cwd"])
            new_run_id = "run-" + uuid.uuid4().hex[:10]
            prompt_lines = [
                f"[原始任务]\n{run['task']}",
                "\n\n".join(f"--- 来自「{nm}」的回复 ---\n{txt}" for nm, txt in sources),
            ]
            if note:
                prompt_lines.append(f"[补充指令]\n{note}")
            elif kind == "synthesize":
                prompt_lines.append("[汇总要求]\n请对比以上各智能体的方案与结论，提炼优缺点并给出最终综合建议。")
            prompt = "\n\n".join(prompt_lines)
            new_run = {
                "id": new_run_id,
                "mode": kind,
                "task": note or (f"交接给 {target['name']}" if kind == "handoff" else f"由 {target['name']} 汇总对比"),
                "started": time.time(),
                "finished": None,
                "status": "running",
                "steps": [{
                    "agent_id": target["id"],
                    "agent_name": target["name"],
                    "session_id": target.get("session_id", ""),
                    "status": "queued",
                    "reply": "",
                    "error": "",
                    "model": target.get("model", ""),
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_cny": 0.0,
                    "elapsed_s": 0.0,
                }],
            }
            team.setdefault("runs", []).append(new_run)
            team["runs"] = team["runs"][-20:]
            team["updated"] = new_run["started"]
            _write_store(store)

        stop_event = threading.Event()
        with self._lock:
            self._stops[tid] = stop_event

        def runner() -> None:
            res = self._run_one_agent(tid, new_run_id, team_cwd, target, prompt, stop_event, fresh=False)
            self._finish_run(tid, new_run_id, res.get("status", "done"))
            with self._lock:
                if self._stops.get(tid) is stop_event:
                    self._stops.pop(tid, None)

        threading.Thread(target=runner, daemon=True, name=f"ma-{new_run_id}").start()
        return {"ok": True, "run": new_run}
