import { cnyMoney } from "./money.js";

export async function render(body, sid, ui) {
  const { tr, request, post, active, button, textBox, actions, select, heading, danger } = ui;
  const loc = sid ? { session: sid } : view.cwd ? { folder: view.cwd } : {};
  let [data, conns] = await Promise.all([request("teams", loc), request("connections").catch(() => ({ items: [] }))]);
  if (!active(body)) return;
  let selectedId = data.teams[0]?.id || "";
  let modeUI = data.teams.length ? null : "templates"; // "templates" | "editor" | null
  let editDraft = null;
  let taskDraft = "", runMode = null, freshSessions = false;
  let pollTimer = null;

  const stopPoll = () => { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } };
  const schedulePoll = () => {
    stopPoll();
    const team = data.teams.find((t) => t.id === selectedId);
    const running = team?.runs?.some((r) => r.status === "running");
    if (!running || !active(body)) return;
    pollTimer = setTimeout(async () => {
      if (!active(body)) return;
      try {
        data = await request("teams", loc);
        if (active(body)) draw();
      } catch { /* retry on next action */ }
    }, 1400);
  };

  const statusBadge = (st) => {
    const map = {
      queued: [tr("Queued", "排队中"), ""],
      running: [tr("Running…", "运行中…"), "ok"],
      done: [tr("Done", "已完成"), "ok"],
      stopped: [tr("Stopped", "已停止"), "warn"],
      error: [tr("Error", "失败"), "warn"],
    };
    const [txt, tone] = map[st] || [st || "", ""];
    const s = el("span", `ma-status ${tone}`, txt);
    return s;
  };

  const draw = () => {
    stopPoll();
    const team = data.teams.find((t) => t.id === selectedId) || data.teams[0] || null;
    if (team) selectedId = team.id;
    const nodes = [];

    // Top toolbar
    const bar = el("div", "usage-billing-bar");
    if (data.teams.length) {
      const teamSel = select(data.teams.map((t) => [t.id, t.name]), selectedId, (v) => {
        selectedId = v; runMode = null; modeUI = null; draw();
      });
      teamSel.setAttribute("aria-label", tr("Collaboration team", "协作团队"));
      bar.append(teamSel);
    }
    bar.append(
      button(tr("Templates", "预设模板"), () => {
        modeUI = modeUI === "templates" ? null : "templates"; draw();
      }),
      button(tr("New team", "新建团队"), () => {
        editDraft = {
          id: "", name: tr("Custom team", "自定义协作团队"), mode: "parallel", cwd: data.cwd,
          agents: [
            { id: "a1", name: tr("Agent 1", "智能体 1"), role: "", connection_id: "", model: "" },
            { id: "a2", name: tr("Agent 2", "智能体 2"), role: "", connection_id: "", model: "" },
          ],
        };
        modeUI = "editor"; draw();
      }),
    );
    if (team) {
      bar.append(
        button(tr("Edit", "编辑"), () => {
          editDraft = JSON.parse(JSON.stringify(team));
          modeUI = "editor"; draw();
        }),
        button(tr("Delete", "删除"), async () => {
          if (!await danger(tr("Delete team?", "删除协作团队？"), team.name, tr("Delete", "删除"))) return;
          await post("team", { operation: "delete", id: team.id, confirm: true });
          data = await request("teams", loc);
          selectedId = data.teams[0]?.id || "";
          modeUI = data.teams.length ? null : "templates";
          draw();
          toast(tr("Team deleted", "协作团队已删除"));
        }, "danger"),
      );
    }
    nodes.push(heading(tr("Multi-Agent Collaboration", "多智能体协作")), bar);

    // Template picker
    if (modeUI === "templates") {
      const grid = el("div", "preset-grid");
      for (const tpl of data.templates || []) {
        const c = el("div", "card preset-card");
        const w = el("div", "what");
        w.append(el("b", "", tr(tpl.name, tpl.name_zh)),
          el("span", "", tr(tpl.description, tpl.description_zh)));
        c.append(w, button(tr("Create", "立即创建"), async () => {
          const res = await post("team", { operation: "from-template", template: tpl.id, ...loc });
          data = await request("teams", loc);
          selectedId = res.team.id;
          modeUI = null; draw();
          toast(tr("Collaboration team created", "已创建协作团队"));
        }, "ink"));
        grid.append(c);
      }
      const sheet = el("div", "settings-block transfer-sheet");
      sheet.append(heading(tr("Collaboration templates", "协作模板"),
        ...(team ? [button(tr("Close", "关闭"), () => { modeUI = null; draw(); }, "quiet-btn")] : [])), grid);
      nodes.push(sheet);
    }

    // Team editor
    if (modeUI === "editor" && editDraft) {
      const sheet = el("div", "settings-block transfer-sheet");
      const nameBox = textBox(editDraft.name, "text", tr("Team name", "团队名称"));
      const modeSeg = seg([
        ["parallel", tr("Parallel broadcast", "并行广播")],
        ["pipeline", tr("Sequential pipeline", "流水线接力")],
      ], editDraft.mode || "parallel", (v) => { editDraft.mode = v; });
      const agentsBox = el("div", "ma-agent-list");
      const connOptions = [["", tr("Default connection", "默认连接")],
        ...(conns.items || []).map((c) => [c.id, c.name])];
      const renderAgentRows = () => {
        agentsBox.replaceChildren();
        editDraft.agents.forEach((ag, idx) => {
          const row = el("div", "ma-agent-edit");
          const nm = textBox(ag.name, "text", tr("Agent name", "智能体名称"));
          nm.addEventListener("input", () => { ag.name = nm.value; });
          const cSel = select(connOptions, ag.connection_id || "", (v) => { ag.connection_id = v; });
          const mdl = textBox(ag.model || "", "text", tr("Model override (optional)", "指定模型 ID（可选）"));
          mdl.addEventListener("input", () => { ag.model = mdl.value; });
          const role = el("textarea");
          role.rows = 2; role.value = ag.role || "";
          role.placeholder = tr("Role instructions (optional)", "角色职责说明（可选）");
          role.addEventListener("input", () => { ag.role = role.value; });
          const top = el("div", "ma-agent-edit-top");
          top.append(nm, cSel, mdl);
          if (editDraft.agents.length > 1) {
            top.append(button("×", () => { editDraft.agents.splice(idx, 1); renderAgentRows(); }, "quiet-btn"));
          }
          row.append(top, role);
          agentsBox.append(row);
        });
      };
      renderAgentRows();
      const addAgent = button(tr("+ Add agent", "+ 添加智能体"), () => {
        if (editDraft.agents.length >= 6) return;
        editDraft.agents.push({
          id: `a${editDraft.agents.length + 1}`,
          name: tr(`Agent ${editDraft.agents.length + 1}`, `智能体 ${editDraft.agents.length + 1}`),
          role: "", connection_id: "", model: "",
        });
        renderAgentRows();
      });
      const saveTeam = button(tr("Save team", "保存团队"), async () => {
        const res = await post("team", {
          operation: "save", id: editDraft.id || undefined,
          name: nameBox.value.trim(), mode: editDraft.mode,
          agents: editDraft.agents, ...loc,
        });
        data = await request("teams", loc);
        selectedId = res.team.id;
        modeUI = null; editDraft = null; draw();
        toast(tr("Team saved", "协作团队已保存"));
      }, "ink");
      sheet.append(
        el("h3", "", editDraft.id ? tr("Edit team", "编辑协作团队") : tr("New team", "新建协作团队")),
        card(tr("Team name", "团队名称"), "", nameBox),
        card(tr("Default mode", "默认协作模式"), "", modeSeg),
        el("h4", "ma-subhead", tr("Agents (1–6)", "团队成员（1–6 个）")),
        agentsBox,
        actions("", addAgent, button(tr("Cancel", "取消"), () => {
          modeUI = null; editDraft = null; draw();
        }, "quiet-btn"), saveTeam),
      );
      nodes.push(sheet);
    }

    // Active team workspace: agents overview + task dispatcher + live runs
    if (team) {
      const activeMode = runMode || team.mode || "parallel";
      const isRunning = (team.runs || []).some((r) => r.status === "running");

      const roster = el("div", "ma-roster");
      for (const ag of team.agents) {
        const chip = el("div", "ma-chip");
        const connName = (conns.items || []).find((c) => c.id === ag.connection_id)?.name;
        chip.append(el("b", "", ag.name),
          el("span", "", [connName, ag.model].filter(Boolean).join(" · ") || tr("Default model", "默认模型")));
        if (ag.session_id) {
          chip.append(button(tr("Open", "打开"), () => openSession(ag.session_id), "quiet-btn"));
        }
        roster.append(chip);
      }

      const dispatch = el("div", "settings-block ma-dispatch");
      const taskBox = el("textarea", "ma-task-input");
      taskBox.rows = 3;
      taskBox.value = taskDraft;
      taskBox.placeholder = tr("Describe a task to dispatch to this team…", "输入要派发给多智能体团队的任务…");
      taskBox.addEventListener("input", () => { taskDraft = taskBox.value; });
      const modePick = seg([
        ["parallel", tr("Parallel", "并行广播")],
        ["pipeline", tr("Pipeline", "流水线接力")],
      ], activeMode, (v) => { runMode = v; });
      const freshCheck = el("label", "ma-check");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = freshSessions;
      cb.addEventListener("change", () => { freshSessions = cb.checked; });
      freshCheck.append(cb, el("span", "", tr("Fresh sessions", "新开独立会话")));
      const runBtn = isRunning
        ? button(tr("Stop run", "停止协作"), async () => {
          await post("team-stop", { id: team.id });
          data = await request("teams", loc);
          draw();
          toast(tr("Stopping team run…", "正在停止多智能体协作…"));
        }, "danger")
        : button(tr("Run team", "启动协作"), async () => {
          if (!taskDraft.trim()) throw new Error(tr("Enter a task first.", "请先输入任务内容。"));
          await post("team-run", { id: team.id, task: taskDraft.trim(), mode: activeMode, fresh: freshSessions });
          taskDraft = "";
          data = await request("teams", loc);
          draw();
          toast(tr("Team run started", "已启动多智能体协作"));
        }, "ink");
      const ctrlRow = el("div", "usage-billing-bar");
      ctrlRow.append(modePick, freshCheck, runBtn);
      dispatch.append(roster, taskBox, ctrlRow);
      nodes.push(dispatch);

      // Runs list (newest first)
      const runs = [...(team.runs || [])].reverse();
      for (const run of runs.slice(0, 6)) {
        const rBox = el("div", "ma-run");
        const rHead = el("div", "ma-run-head");
        const modeLabel = { parallel: tr("Parallel", "并行"), pipeline: tr("Pipeline", "接力"),
          synthesize: tr("Synthesize", "汇总"), handoff: tr("Handoff", "交接") }[run.mode] || run.mode;
        rHead.append(el("span", "mcp-badge http", modeLabel), el("b", "ma-run-task", run.task),
          statusBadge(run.status));
        const doneSteps = (run.steps || []).filter((s) => s.reply);
        if (run.status !== "running" && doneSteps.length >= 2) {
          const synSel = select(team.agents.map((a) => [a.id, a.name]), team.agents[0].id);
          const synBtn = button(tr("Synthesize", "汇总对比"), async () => {
            await post("team-handoff", { id: team.id, run_id: run.id, target_agent_id: synSel.value });
            data = await request("teams", loc);
            draw();
            toast(tr("Synthesis started", "已发起结果汇总"));
          });
          rHead.append(synSel, synBtn);
        }
        const grid = el("div", "ma-steps");
        for (const step of run.steps || []) {
          const sc = el("div", "ma-step");
          const sh = el("div", "ma-step-head");
          sh.append(el("b", "", step.agent_name), statusBadge(step.status));
          const metaBits = [
            step.model ? modelLabel(step.model) : "",
            step.elapsed_s ? `${step.elapsed_s}s` : "",
            (step.input_tokens || step.output_tokens)
              ? `${step.input_tokens + step.output_tokens} tok` : "",
            step.cost_cny ? cnyMoney(step.cost_cny) : "",
          ].filter(Boolean).join(" · ");
          if (metaBits) sh.append(el("span", "ma-step-meta", metaBits));
          sc.append(sh);
          if (step.doing && step.status === "running") {
            sc.append(el("div", "ma-step-doing", step.doing));
          }
          if (step.error) {
            sc.append(el("div", "mcp-test-err", step.error));
          } else if (step.reply) {
            const bodyNode = el("div", "ma-step-reply md");
            bodyNode.innerHTML = typeof renderMarkdown === "function" ? renderMarkdown(step.reply) : "";
            if (!bodyNode.innerHTML) bodyNode.textContent = step.reply;
            sc.append(bodyNode);
          }
          const sFoot = el("div", "ma-step-foot");
          if (step.session_id) {
            sFoot.append(button(tr("Open session", "打开完整会话"), () => openSession(step.session_id), "quiet-btn"));
          }
          const others = team.agents.filter((a) => a.id !== step.agent_id);
          if (step.reply && others.length && run.status !== "running") {
            const toSel = select(others.map((a) => [a.id, tr(`Handoff → ${a.name}`, `交接给 ${a.name}`)]), others[0].id);
            const go = button(tr("Send", "转发"), async () => {
              await post("team-handoff", {
                id: team.id, run_id: run.id,
                source_agent_id: step.agent_id, target_agent_id: toSel.value,
              });
              data = await request("teams", loc);
              draw();
              toast(tr("Handed off to agent", "已交接给目标智能体"));
            });
            sFoot.append(toSel, go);
          }
          if (sFoot.childNodes.length) sc.append(sFoot);
          grid.append(sc);
        }
        rBox.append(rHead, grid);
        nodes.push(rBox);
      }
      if (!runs.length) {
        nodes.push(el("div", "card empty", tr("Enter a task above to run your agents in parallel or as a pipeline.",
          "在上方输入任务，即可并行广播或按流水线接力运行多智能体协作。")));
      }
    }
    body.replaceChildren(...nodes);
    schedulePoll();
  };
  draw();
}
