export async function render(body, sid, ui) {
  const { tr, request, post, active, button, textBox, actions, select, heading, danger, field } = ui;
  let data = await request("mcp");
  if (!active(body)) return;
  let editing = null, mode = null; // mode: "editor" | "presets" | "import" | null
  const testCache = new Map();

  const kvEditor = (initial = {}, keyPlaceholder = "KEY", valPlaceholder = "VALUE") => {
    const wrap = el("div", "kv-editor");
    const rowsBox = el("div", "kv-rows");
    const addRow = (k = "", v = "") => {
      const r = el("div", "kv-row");
      const ki = textBox(k, "text", keyPlaceholder), vi = textBox(v, "text", valPlaceholder);
      const del = button("×", () => r.remove(), "quiet-btn");
      del.title = tr("Remove", "移除");
      r.append(ki, vi, del);
      rowsBox.append(r);
    };
    const entries = Object.entries(initial || {});
    if (entries.length) entries.forEach(([k, v]) => addRow(k, v));
    const addBtn = button(tr("+ Add entry", "+ 添加项"), () => addRow(), "quiet-btn");
    wrap.append(rowsBox, addBtn);
    return {
      wrap,
      read: () => {
        const out = {};
        for (const r of rowsBox.querySelectorAll(".kv-row")) {
          const [ki, vi] = r.querySelectorAll("input");
          if (ki.value.trim()) out[ki.value.trim()] = vi.value;
        }
        return out;
      },
    };
  };

  const renderToolInspector = (server, host) => {
    const cached = testCache.get(server.name);
    host.replaceChildren();
    if (!cached) return;
    const box = el("div", "mcp-tools-box");
    if (cached.error) {
      box.append(el("div", "mcp-test-err", cached.error));
      host.append(box);
      return;
    }
    box.append(el("div", "mcp-test-ok",
      tr(`Connected · ${cached.tools.length} tool(s) · ${cached.latency_ms} ms`,
        `连接正常 · ${cached.tools.length} 个工具 · 耗时 ${cached.latency_ms} ms`)));
    if (!cached.tools.length) {
      box.append(el("div", "lede", tr("This server offers no tools.", "该服务未暴露任何工具。")));
      host.append(box);
      return;
    }
    for (const tool of cached.tools) {
      const item = el("details", "mcp-tool-item");
      const sum = el("summary", "mcp-tool-head");
      sum.append(el("b", "raw", tool.name), el("span", "", tool.description || ""));
      const inner = el("div", "mcp-tool-body");
      const schema = tool.inputSchema && Object.keys(tool.inputSchema).length
        ? JSON.stringify(tool.inputSchema, null, 2) : "{}";
      const pre = el("pre", "mcp-schema", schema);
      const argsBox = field(tr("Test arguments (JSON)", "试运行参数（JSON）"), "{}", "textarea");
      argsBox.input.rows = 3;
      const outPre = el("pre", "mcp-call-out");
      outPre.hidden = true;
      const runBtn = button(tr("Run tool", "试运行工具"), async () => {
        let parsedArgs = {};
        if (argsBox.input.value.trim()) parsedArgs = JSON.parse(argsBox.input.value);
        outPre.hidden = false;
        outPre.textContent = tr("Running…", "正在调用…");
        try {
          const res = await post("mcp-test", { name: server.name, tool: tool.name, arguments: parsedArgs });
          outPre.textContent = `[${res.latency_ms} ms${res.is_error ? " · error" : ""}]\n${res.output || "(empty)"}`;
        } catch (err) {
          outPre.textContent = err.message;
        }
      });
      inner.append(el("div", "usage-bar-label", tr("Input schema", "参数 Schema")), pre, argsBox.wrap,
        actions("", runBtn), outPre);
      item.append(sum, inner);
      box.append(item);
    }
    host.append(box);
  };

  const enablePresetNow = async (preset, { refresh = true } = {}) => {
    await post("mcp", {
      operation: "save",
      name: preset.name,
      kind: preset.kind || "stdio",
      enabled: true,
      command: preset.command || "",
      args: [...(preset.args || [])],
      env: { ...(preset.env || {}) },
      ...(preset.persistent ? { persistent: true } : {}),
    });
    let skillAdded = false;
    if (preset.companion_skill) {
      try {
        const skillsData = await request("skills");
        const exists = (skillsData.items || []).some((s) => s.name === preset.companion_skill);
        const tpl = (skillsData.templates || []).find((t) => t.name === preset.companion_skill);
        if (!exists && tpl) {
          await post("skill", { name: tpl.name, text: tpl.text, replace: false });
          skillAdded = true;
        }
      } catch {
        // Companion skill is optional; the MCP server is already enabled.
      }
    }
    if (refresh) {
      data = await request("mcp");
      mode = null;
      draw();
      toast(skillAdded
        ? tr(`${preset.name} enabled (+ ${preset.companion_skill} skill)`,
          `已启用 ${preset.name} 插件（并同步安装 ${preset.companion_skill} 技能）`)
        : tr(`${preset.name} enabled`, `已启用 ${preset.name} 插件`));
    }
    return skillAdded;
  };

  const enableAllBuiltins = async (presets) => {
    for (const preset of presets) {
      await enablePresetNow(preset, { refresh: false });
    }
    data = await request("mcp");
    mode = null;
    draw();
    toast(tr(`Enabled ${presets.length} built-in Windows plugins`,
      `已一键启用全部 ${presets.length} 个 Windows 内置插件与配套技能`));
  };

  const draw = () => {
    const nodes = [];
    const addBtn = button(tr("Add server", "添加服务"), () => {
      editing = { name: "", kind: "stdio", enabled: true, command: "", args: [], env: {},
        cwd: "", url: "", headers: {} };
      mode = "editor"; draw();
    }, "ink");
    const presetsBtn = button(tr("Presets", "预设模板"), () => {
      mode = mode === "presets" ? null : "presets"; draw();
    });
    const importBtn = button(tr("Import JSON", "导入 JSON"), () => {
      mode = mode === "import" ? null : "import"; draw();
    });
    const exportBtn = button(tr("Export JSON", "导出 JSON"), async () => {
      const bundle = await post("mcp", { operation: "export" });
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = "freehand-mcp-servers.json"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast(tr("MCP configuration exported", "MCP 配置已导出"));
    });
    nodes.push(heading(tr("MCP servers", "MCP 服务"), exportBtn, importBtn, presetsBtn, addBtn));

    // Runtime dependency bar (npx, uvx, python, docker) with one-click copyable install hints.
    if (Array.isArray(data.runtimes) && data.runtimes.length) {
      const rtBar = el("div", "mcp-runtimes");
      rtBar.append(el("span", "usage-bar-label", tr("Runtimes:", "运行依赖：")));
      for (const rt of data.runtimes) {
        const pill = el("button", `mcp-rt-pill ${rt.available ? "ok" : "miss"}`,
          `${rt.name} ${rt.available ? "✓" : "✗"}`);
        pill.type = "button";
        pill.title = rt.available
          ? `${rt.label}: ${rt.path}`
          : `${tr(rt.hint, rt.hint_zh)}\n${tr("Click to copy install command:", "点击复制安装命令：")} ${rt.install_command}`;
        pill.addEventListener("click", async () => {
          if (rt.available) {
            toast(`${rt.label}: ${rt.path}`);
          } else if (rt.install_command) {
            await navigator.clipboard.writeText(rt.install_command).catch(() => {});
            toast(tr(`Missing ${rt.name}. Install command copied: ${rt.install_command}`,
              `未检测到 ${rt.name}，已复制安装命令：${rt.install_command}`));
          }
        });
        rtBar.append(pill);
      }
      nodes.push(rtBar);
    }

    // Highlight built-in plugins that have not been enabled yet so users can activate them in one click.
    const installedNames = new Set((data.items || []).map((s) => s.name));
    const missingBuiltins = (data.presets || []).filter((p) => p.builtin && !installedNames.has(p.name));
    if (missingBuiltins.length) {
      const box = el("div", "settings-block");
      const allBtn = missingBuiltins.length > 1
        ? [button(tr("Enable all built-in", "一键全部启用"), () => enableAllBuiltins(missingBuiltins))]
        : [];
      box.append(heading(
        tr("Built-in Windows plugins (zero external dependencies)", "Windows 内置必备插件（零外部依赖）"),
        ...allBtn,
      ));
      for (const preset of missingBuiltins) {
        const badge = el("span", "mcp-badge stdio", tr("Built-in", "内置插件"));
        const enableBtn = button(tr("Enable plugin", "一键启用"), () => enablePresetNow(preset));
        const row = card(tr(preset.label, preset.label_zh), tr(preset.description, preset.description_zh),
          badge, enableBtn);
        row.dataset.builtinPreset = preset.name;
        box.append(row);
      }
      nodes.push(box);
    }

    if (mode === "presets") {
      const grid = el("div", "preset-grid");
      for (const preset of data.presets || []) {
        const c = el("div", "card preset-card");
        const w = el("div", "what");
        w.append(el("b", "", tr(preset.label, preset.label_zh)),
          el("span", "", tr(preset.description, preset.description_zh)));
        if (preset.command_available === false) {
          const warn = el("span", "mcp-missing-note",
            tr(`Missing ${preset.command}`, `缺少 ${preset.command} 运行时`));
          w.append(warn);
        }
        const use = button(tr(preset.builtin ? "Customize" : "Use preset", preset.builtin ? "自定义配置" : "使用模板"),
          () => {
            editing = {
              name: preset.name, kind: preset.kind, enabled: true,
              command: preset.command || "", args: [...(preset.args || [])],
              env: { ...(preset.env || {}) }, cwd: "", url: preset.url || "", headers: {},
            };
            mode = "editor"; draw();
          });
        if (preset.builtin && !installedNames.has(preset.name)) {
          c.append(w, button(tr("Enable now", "一键启用"), () => enablePresetNow(preset), "ink"), use);
        } else {
          c.append(w, use);
        }
        grid.append(c);
      }
      const sheet = el("div", "settings-block transfer-sheet");
      sheet.append(heading(tr("MCP server templates", "常用 MCP 服务预设"),
        button(tr("Close", "关闭"), () => { mode = null; draw(); }, "quiet-btn")), grid);
      nodes.push(sheet);
    } else if (mode === "import") {
      let conflict = "overwrite";
      const sheet = el("div", "settings-block transfer-sheet");
      const area = field(tr("mcpServers JSON", "mcpServers JSON 配置"), "", "textarea");
      area.input.rows = 8;
      area.input.placeholder = '{\n  "mcpServers": {\n'
        + '    "fetch": { "command": "uvx", "args": ["mcp-server-fetch"] }\n  }\n}';
      const conflictSel = select([
        ["overwrite", tr("Overwrite existing", "覆盖同名服务")],
        ["skip", tr("Skip existing", "跳过同名服务")],
      ], conflict, (v) => { conflict = v; });
      const doImport = button(tr("Import", "开始导入"), async () => {
        const parsed = JSON.parse(area.input.value);
        const r = await post("mcp", { operation: "import", bundle: parsed, conflict });
        data = await request("mcp");
        mode = null; draw();
        toast(tr(`Imported ${r.imported}, updated ${r.updated}, skipped ${r.skipped}`,
          `导入完成：新增 ${r.imported} 个，更新 ${r.updated} 个，跳过 ${r.skipped} 个`));
      }, "ink");
      sheet.append(el("h3", "", tr("Import MCP JSON (Claude / Cursor compatible)",
        "导入 MCP JSON（兼容 Claude / Cursor 格式）")),
        area.wrap, card(tr("Conflict handling", "同名服务处理"), "", conflictSel),
        actions("", button(tr("Cancel", "取消"), () => { mode = null; draw(); }, "quiet-btn"), doImport));
      nodes.push(sheet);
    } else if (mode === "editor" && editing) {
      const isNew = !editing._existing;
      let kind = editing.kind || "stdio", enabled = editing.enabled !== false;
      const sheet = el("div", "settings-block transfer-sheet");
      const nameBox = textBox(editing.name || "", "text", "filesystem");
      const kindSeg = seg([["stdio", tr("Local command (Stdio)", "本地命令 (Stdio)")],
        ["http", tr("Remote HTTP/SSE", "远程服务 (HTTP/SSE)")]], kind, (v) => {
        kind = v;
        editing = { ...editing, kind: v, name: nameBox.value };
        draw();
      });
      const cmdBox = textBox(editing.command || "", "text", "npx / uvx / python");
      const argsBox = textBox((editing.args || []).join(" "), "text", "-y @modelcontextprotocol/server-filesystem .");
      const cwdBox = textBox(editing.cwd || "", "text", tr("Optional working directory", "可选工作目录"));
      const urlBox = textBox(editing.url || "", "url", "https://example.com/mcp");
      const envEd = kvEditor(editing.env || {}, "ENV_NAME", "${TOKEN}");
      const hdrEd = kvEditor(editing.headers || {}, "Authorization", "Bearer ${TOKEN}");
      const saveBtn = button(tr("Save server", "保存服务"), async () => {
        const rawArgs = argsBox.value.trim();
        const parsedArgs = rawArgs ? (rawArgs.match(/"[^"]*"|'[^']*'|\S+/g) || [])
          .map((s) => s.replace(/^(['"])(.*)\1$/, "$2")) : [];
        const payload = {
          operation: "save",
          name: nameBox.value.trim(),
          previous_name: editing._existing || null,
          kind, enabled,
          ...(kind === "http"
            ? { url: urlBox.value.trim(), headers: hdrEd.read() }
            : { command: cmdBox.value.trim(), args: parsedArgs, env: envEd.read(), cwd: cwdBox.value.trim() || null,
              ...(editing.persistent ? { persistent: true } : {}) }),
        };
        await post("mcp", payload);
        data = await request("mcp");
        mode = null; editing = null; draw();
        toast(tr("MCP server saved", "MCP 服务已保存"));
      }, "ink");
      sheet.append(
        el("h3", "", isNew ? tr("Add MCP server", "添加 MCP 服务") : tr(`Edit ${editing.name}`, `编辑 ${editing.name}`)),
        card(tr("Name", "名称"), tr("How the model refers to it.", "模型调用该服务时使用的名称。"), nameBox),
        card(tr("Transport", "传输类型"), "", kindSeg),
        ...(kind === "http"
          ? [card(tr("Server URL", "服务地址"), "HTTP / Streamable HTTP", urlBox),
            card(tr("HTTP Headers", "HTTP 请求头"),
              tr("Supports ${ENV_VAR} placeholders.", "支持 ${环境变量} 占位符。"), hdrEd.wrap)]
          : [card(tr("Command", "启动命令"), "npx, uvx, node, python…", cmdBox),
            card(tr("Arguments", "命令参数"), tr("Space-separated arguments.", "空格分隔的参数列表。"), argsBox),
            card(tr("Working directory", "工作目录"), tr("Optional", "可选"), cwdBox),
            card(tr("Environment variables", "环境变量"),
              tr("Supports ${ENV_VAR} placeholders.", "支持 ${环境变量} 占位符。"), envEd.wrap)]),
        card(tr("Enabled", "启用此服务"), tr("Disabled servers are kept here but hidden from sessions.", "停用后保留配置，新会话不再加载。"),
          toggle(enabled, (on) => { enabled = on; }, tr("Enabled", "启用此服务"))),
        actions("", button(tr("Cancel", "取消"), () => { mode = null; editing = null; draw(); }, "quiet-btn"), saveBtn),
      );
      nodes.push(sheet);
    }

    if (!data.items.length) {
      nodes.push(el("div", "card empty", tr("No MCP servers yet. Add one or pick a preset template.",
        "还没有配置 MCP 服务。可点击“预设模板”快速添加，或导入 JSON。")));
    } else {
      for (const srv of data.items) {
        const box = el("div", "mcp-server-wrap");
        const inspector = el("div", "mcp-inspector");
        const badge = el("span", `mcp-badge ${srv.kind}`,
          srv.builtin ? tr("Built-in", "内置") : (srv.kind === "http" ? "HTTP" : "Stdio"));
        const checkBtn = button(tr("Test & tools", "测试 / 工具"), async () => {
          checkBtn.disabled = true;
          try {
            const res = await post("mcp-test", { name: srv.name });
            testCache.set(srv.name, res);
          } catch (err) {
            testCache.set(srv.name, { error: err.message });
          } finally {
            checkBtn.disabled = false;
            renderToolInspector(srv, inspector);
          }
        });
        const editBtn = button(tr("Edit", "编辑"), () => {
          editing = { ...srv, _existing: srv.name };
          mode = "editor"; draw();
        });
        const removeBtn = button(tr("Remove", "删除"), async () => {
          if (!await danger(tr("Remove MCP server?", "移除 MCP 服务？"), srv.name, tr("Remove", "移除"))) return;
          await post("mcp", { operation: "remove", name: srv.name, confirm: true });
          testCache.delete(srv.name);
          data = await request("mcp");
          draw();
          toast(tr("MCP server removed", "MCP 服务已移除"));
        }, "danger");
        const sw = toggle(srv.enabled, async (on) => {
          await post("mcp", { operation: "toggle", name: srv.name, enabled: on });
          data = await request("mcp");
          draw();
          toast(on ? tr(`${srv.name} enabled`, `已启用 ${srv.name}`) : tr(`${srv.name} disabled`, `已停用 ${srv.name}`));
        }, srv.name);
        const row = card(srv.name, srv.target, badge, sw, checkBtn, editBtn, removeBtn);
        if (!srv.enabled) row.classList.add("is-disabled");
        if (srv.command_available === false) {
          const warn = el("span", "mcp-missing-note",
            tr(`Missing command: ${srv.command}`, `未检测到命令：${srv.command}`)
            + (srv.missing_hint ? ` · ${tr(srv.missing_hint, srv.missing_hint_zh)}` : ""));
          row.querySelector(".what")?.append(warn);
          if (srv.install_command) {
            const copyInstall = button(tr("Copy install", "复制安装命令"), async () => {
              await navigator.clipboard.writeText(srv.install_command);
              toast(tr(`Copied: ${srv.install_command}`, `已复制安装命令：${srv.install_command}`));
            }, "quiet-btn");
            row.append(copyInstall);
          }
        }
        renderToolInspector(srv, inspector);
        box.append(row, inspector);
        nodes.push(box);
      }
    }
    body.replaceChildren(...nodes);
  };
  draw();
}
