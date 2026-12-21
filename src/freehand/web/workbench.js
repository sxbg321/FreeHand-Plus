// Human-operated workbench. Nothing here runs an agent turn or silently adds text to the model's context.
"use strict";
(() => {
  const sections = [["files", "Files", "文件"], ["git", "Git", "Git"], ["terminal", "Terminal", "终端"],
    ["preview", "Web preview", "网页预览"], ["agents", "Agents", "多智能体"], ["tasks", "Activity", "活动"],
    ["workspaces", "Workspaces", "工作空间"], ["usage", "Usage", "用量"], ["trash", "Trash", "废纸篓"],
    ["mcp", "MCP servers", "MCP 服务"], ["skills", "Skills", "技能管理"],
    ["commands", "Commands", "快捷指令"], ["hooks", "Safety & Hooks", "安全护栏与 Hooks"],
    ["appearance", "Appearance", "外观"],
    ["health", "About", "关于"], ["compaction", "Context", "上下文"], ["shortcuts", "Shortcuts", "快捷键"]];
  const preferredLanguage = desktop?.platform === "win32" ? "zh" : "en";
  const prefs = { language: preferredLanguage, font: "system", size: 14, density: "comfortable",
    ...recall("freehand.appearance", {}) };
  // The active language may change after the startup preferences were loaded.
  const tr = (en, zh) => document.documentElement.lang === "zh-CN" ? zh || en : en;
  const label = (key) => { const s = sections.find((s) => s[0] === key); return tr(s[1], s[2]); };
  const defaultKeys = { new: "Mod+N", switcher: "Mod+K", settings: "Mod+,", sidebar: "Mod+B",
    files: "Alt+1", git: "Alt+2", terminal: "Mod+J", tasks: "Alt+4", health: "Alt+5", panel: "Mod+Alt+B" };
  let recordingKey = false;
  const syncKeys = () => {
    const keys = { ...defaultKeys, ...recall("freehand.keybindings", {}) };
    desktop?.setShortcuts?.(keys).catch(() => toast("Native shortcut settings could not be updated."));
    const hint = $("new").querySelector("kbd");
    if (hint) hint.textContent = keys.new.replace("Mod+", MOD);
  };
  let selected = "files";
  // a commit message being written outlives the Git panel being drawn again (a stage, an unstage, a refresh), one per
  // repository; it is let go once committed
  const commitDrafts = new Map();
  const filesAt = new Map();                          // the Files list's folder and options, per conversation
  // pages of the settings window (the workbench draws them there) and the settings tab each is on
  const settingsTab = { workspaces: "workspaces", usage: "usage", trash: "trash", mcp: "mcp",
    skills: "skills", commands: "commands", hooks: "hooks", appearance: "appearance", health: "about",
    compaction: "context", shortcuts: "shortcuts" };
  const button = (text, run, cls = "") => {
    const node = el("button", "btn " + cls, text);
    node.type = "button";
    node.addEventListener("click", guard(async () => {
      node.disabled = true;
      try { await run(); } finally { node.disabled = false; }
    }));
    return node;
  };
  const text = (value, cls = "lede") => el("p", cls, value);
  // a settings page's pieces: a heading with tools beside it, a box, a box with its unit, a value read out
  const heading = (title, ...tools) => {
    const node = el("div", "section-head"), box = el("span", "section-tools");
    box.append(...tools);
    node.append(el("h3", "", title), box);
    return node;
  };
  const textBox = (value = "", type = "text", placeholder = "") => {
    const node = el("input");
    node.type = type;
    node.value = value ?? "";
    node.placeholder = placeholder;
    node.spellcheck = false;
    return node;
  };
  const iconButton = (glyph, title, run, cls = "") => {
    const node = el("button", `icon ${cls}`.trim());
    node.type = "button";
    node.append(icon(glyph));
    node.title = title;
    node.setAttribute("aria-label", title);
    node.addEventListener("click", guard(async () => {
      node.disabled = true;
      try { await run(); } finally { node.disabled = false; }
    }));
    return node;
  };
  const unit = (node, word) => { const box = el("span", "unit"); box.append(node, word); return box; };
  const value = (words) => el("span", "value", words);
  const actions = (note, ...buttons) => {
    const box = el("div", "settings-actions");
    if (note) box.append(el("span", "note", note));
    box.append(...buttons);
    return box;
  };
  const disclosure = (title, ...content) => {
    const box = el("details", "more-settings"), summary = el("summary");
    summary.append(icon("chev"), title);
    box.append(summary, ...content);
    return box;
  };
  // a shortcut as the system writes it: ⌥⌘B on a Mac, Ctrl+Alt+B elsewhere
  const pretty = (combo) => {
    const parts = combo.split("+"), key = parts.pop();
    if (MOD !== "⌘") return [...parts.map((p) => (p === "Mod" ? "Ctrl" : p)), key].join("+");
    return ["Alt", "Shift", "Mod"].filter((m) => parts.includes(m))
      .map((m) => ({ Alt: "⌥", Shift: "⇧", Mod: "⌘" })[m]).join("") + key;
  };
  const row = (...nodes) => { const n = el("div", "wb-row"); n.append(...nodes); return n; };
  const field = (title, value = "", type = "text") => {
    const wrap = el("label", "wb-field");
    const input = el(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") input.type = type;
    input.value = value;
    input.spellcheck = false;
    wrap.append(el("span", "", title), input);
    return { wrap, input };
  };
  const select = (options, value, change) => {
    const node = el("select");
    for (const [v, name] of options) { const opt = el("option", "", name); opt.value = v; node.append(opt); }
    node.value = value;
    if (change) node.addEventListener("change", () => change(node.value));
    return node;
  };
  const imageInputPicker = (value, change) => {
    const node = select([["", tr("Automatic", "自动")], ["true", tr("Accepts images", "支持识图")],
      ["false", tr("Text only", "仅文本")]], typeof value === "boolean" ? String(value) : "", change);
    node.setAttribute("aria-label", tr("Image input", "图片输入"));
    return node;
  };
  const imageInputDetail = (value) => value === true
    ? tr("The service lists this model as accepting images.", "服务标注此模型支持图片输入。")
    : value === false ? tr("The service lists this model as text only.", "服务标注此模型仅支持文本。")
      : tr("The service did not publish image support. Choose a setting if you know it.",
        "服务未公布图片能力。已知该模型是否支持识图时，可以手动选择。");
  const setImageInput = (config, id, value) => {
    const options = Object.assign(Object.create(null), config.model_options);
    const model = { ...options[id] };
    if (value) model.image_input = value === "true";
    else delete model.image_input;
    if (Object.keys(model).length) options[id] = model;
    else delete options[id];
    return Object.keys(options).length ? options : null;
  };
  const request = (name, data = {}, sid = view.session) => {
    const query = new URLSearchParams({ ...(sid ? { session: sid } : {}), ...data });
    return api(`/api/workbench/${name}?${query}`);
  };
  const post = async (name, data = {}, sid = view.session) => {
    const result = await api(`/api/workbench/${name}`, { session: sid, ...data });
    // Saving stays independent of the network, whichever editor submitted the connection.
    if (name === "connection" && result.check_required) checkConnection(result.id, sid, true);
    if (name === "connection" && data.operation === "delete") connectionChecks.delete(data.id);
    return result;
  };
  const connectionChecks = new Map();
  // the saved model list a connection is being edited to: ticking a checklist row edits only this map, so the
  // page is not redrawn (focus and scroll stay) and drafts of other connections are never touched
  const modelListDrafts = new Map();
  const updateConnectionChecks = () => document.querySelectorAll("[data-connection-check]")
    .forEach((node) => node.updateCheck());
  const discoveryMessage = (error) => {
    const messages = {
      probe_empty: "未收到有效文本，请检查模型、协议或推理输出限制。",
      discovery_unauthorized: "认证失败（HTTP 401），请检查 API 密钥或重新登录。",
      discovery_forbidden: "访问被拒绝（HTTP 403），请检查凭据权限。",
      discovery_unsupported: "未找到模型列表接口或接口不受支持，请检查地址；仍可手动填写模型 ID。",
      discovery_timeout: "连接检查超时，可稍后重试。",
      discovery_credentials: "凭据不可用，请检查密钥变量或重新登录。",
      discovery_signin: "无法刷新登录，请检查网络或重新登录。",
      discovery_network: "无法访问服务，请检查地址、网络和 TLS 证书。",
      discovery_invalid: "地址返回的内容不是 OpenAI 模型列表。请检查 API 地址。",
      discovery_too_large: "服务返回的模型列表超出大小上限。",
      discovery_unknown: "无法加载模型列表，服务可能不支持此功能；仍可手动填写模型 ID。",
    };
    return tr(error.message, messages[error.code]);
  };
  const checkConnection = (id, sid, force = false) => {
    const previous = connectionChecks.get(id);
    if (previous && !force) return previous.promise;
    const check = { pending: true, models: null, error: null };
    connectionChecks.set(id, check);
    check.promise = (async () => {
      let timer;
      try {
        // Bound what the person waits for even during DNS resolution or a sign-in refresh.
        const got = await Promise.race([post("connection-models", { id }, sid), new Promise((resolve, reject) => {
          timer = setTimeout(() => reject(Object.assign(new Error("Connection check timed out. Try again later."),
            { code: "discovery_timeout" })), 5000);
        })]);
        check.models = got.models;
        check.metadata = got.metadata;
      } catch (error) { check.error = error; }
      finally {
        clearTimeout(timer);
        check.pending = false;
        // A newer save owns the status; late results from an older address or key must not repaint it.
        if (connectionChecks.get(id) === check) updateConnectionChecks();
      }
      return check;
    })();
    updateConnectionChecks();
    return check.promise;
  };
  const connectionCheckCard = (id, sid, current = () => true, changed = () => {}) => {
    const status = el("span", "connection-check-status");
    status.setAttribute("role", "status");
    const retry = button(tr("Check again", "重新检查"), () => checkConnection(id, sid, true));
    const node = card(tr("Connection check", "连接检查"), "", retry);
    node.classList.add("connection-check");
    node.dataset.connectionCheck = id;
    node.querySelector(".what").append(status);
    let rendered = null, pending;
    node.updateCheck = () => {
      node.hidden = !current();
      if (node.hidden) return;
      const check = connectionChecks.get(id);
      retry.disabled = Boolean(check?.pending);
      retry.textContent = check ? tr("Check again", "重新检查") : tr("Check connection", "检查连接");
      status.textContent = !check ? tr("Lists models using the saved address and credentials.",
        "使用已保存的地址和凭据获取模型列表。") : tr("Saved · ", "已保存 · ") + (check.pending
        ? tr("Checking connection…", "正在检查连接…") : check.error ? discoveryMessage(check.error)
          : check.models?.length ? tr(`${check.models.length} models found.`, `已获取 ${check.models.length} 个模型。`)
            : tr("No models listed; a model ID can still be entered manually.", "未返回模型，仍可手动填写模型 ID。"));
      if (active(node) && (rendered !== check || pending !== check?.pending)) {
        rendered = check; pending = check?.pending; changed(check);
      }
    };
    node.updateCheck();
    queueMicrotask(() => { if (active(node)) node.updateCheck(); });
    return node;
  };
  const danger = (title, detail, action = "Continue") => confirmDialog(title, detail, action, { danger: true });
  // Settings overlays a still-usable drawer; each surface owns its attached body independently.
  const active = (body) => body.isConnected
    && (!body.closest("dialog") || body.closest("dialog").open)
    && (!body.closest("#drawer") || !$("drawer").hidden);
  const size = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : fileSize(n || 0);
  const newSession = async () => { await ensureSession(); return Boolean(view.session); };
  const explainFolder = (body) => body.append(panelEmpty("folder", tr("No conversation yet", "还没有会话"), tr(
    "A conversation's files, Git and preview show here. Starting one does not call a model.",
    "会话的文件、Git 与预览会显示在这里。新建会话不会调用模型。"), button(tr("Start a conversation", "新建会话"),
    async () => { if (await newSession()) open(selected); }, "ink")));
  function feedback(path, lines = "", line = "") {
    guard(async () => {
      const quote = (line || window.getSelection()?.toString() || "").slice(0, 4000);
      const note = await askText(tr("Review feedback", "评审反馈"), tr(
        "Describe the change you want. It will be added to your draft, not sent automatically.",
        "描述需要修改的内容。反馈会加入草稿，不会自动发送给模型。"));
      if (!note) return;
      const reference = `${path}${lines ? ":" + lines : ""}`;
      putInInput(`Review: ${reference}\n${quote ? "```\n" + quote + "\n```\n" : ""}${note}`);
      keepDraft(); saveDrafts(); input.focus();
      toast(tr("Feedback added to draft", "反馈已加入草稿"));
    })();
  }
  async function editor(path = ".", line = 1, sid = view.session) {
    await post("editor", { path, line, editor: recall("freehand.editor", "code") }, sid);
  }
  async function saveAs(path, sid) {
    const name = baseName(path);
    const destination = desktop?.saveAs ? await desktop.saveAs(name) : await askText("Save a copy",
      "Absolute destination path, including the new name. Existing files are never overwritten.");
    if (destination) { await post("save-as", { path, destination }, sid); toast("Copy saved"); }
  }
  // where Models is: a connection open, adding one, or one's advanced settings; forgotten when Settings opens
  const modelsView = {};
  let settingsHost = null, settingsKey = "";
  // A page of the settings window, drawn into *host*; open() of the same page later draws it there again.
  async function render(key, host, options = {}) {
    settingsHost = host; settingsKey = key;
    const body = el("div", "workbench");
    body.dataset.section = key;
    host.replaceChildren(body);
    body.append(text(tr("Loading…", "加载中…")));
    try {
      await panels[key](body, view.session, options);
    } catch (error) {
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        button(tr("Try again", "重试"), () => render(key, host, options)));
    }
  }
  async function open(key = selected) {
    if (key === "terminal") { window.freehandPanels?.terminal.show(); return; }
    if (settingsTab[key]) {
      if (settingsHost?.isConnected && settingsHost.closest("dialog")?.open && settingsKey === key) {
        return render(key, settingsHost);
      }
      openSettings(settingsTab[key]);                 // not awaited: it settles when the window closes
      return;
    }
    if (!sections.some((s) => s[0] === key)) return;
    selected = key;
    const sid = view.session;
    const body = el("div", "workbench");
    body.dataset.section = key;
    openDrawer("workbench", label(key), [iconButton("refresh", tr("Refresh", "刷新"), () => open(key), "refresh")],
      [body]);
    if (["files", "git", "preview"].includes(key) && !sid) { explainFolder(body); return; }
    body.append(text(tr("Loading…", "加载中…")));
    try {
      await panels[key](body, sid);
    } catch (error) {
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        button(tr("Try again", "重试"), () => open(key)));
    }
  }
  // Spending through the period as one rising line: what was spent by each day, each session counted whole on the
  // day it was last used (by month for all time). A shape of the spending, not an invoice.
  const money = (n) => n > 0 && n < 0.01 ? "<$0.01"
    : `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  function usageBuckets(found, period) {
    const byMonth = period === "year";
    const key = (t) => { const d = new Date(t * 1000);
      return byMonth ? `${d.getFullYear()}-${d.getMonth()}` : d.toDateString(); };
    const buckets = [], now = new Date();
    const name = (d) => d.toLocaleDateString(undefined, byMonth ? { month: "short" }
      : { month: "short", day: "numeric" });
    if (byMonth) {                                  // the whole year, the months still to come drawn empty
      for (let m = 0; m < 12; m++) { const d = new Date(now.getFullYear(), m, 1);
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    } else {
      const days = period === "week" ? 7 : now.getDate();
      for (let i = days - 1; i >= 0; i--) { const d = new Date(now); d.setDate(now.getDate() - i);
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    }
    const at = new Map(buckets.map((b) => [b.key, b]));
    for (const s of found) {
      const b = at.get(key(s.updated));
      if (b) b.cost += s.cost || 0;
    }
    let sum = 0;
    for (const b of buckets) { sum += b.cost; b.total = sum; }
    return buckets;
  }
  // a bar for each day (each month, for the year), each painted as the bars of the README's benchmark chart; the
  // hovered one says what was spent then and by then
  // How much of each plan is left, for the services that report it (/api/workbench/limits). Every service is drawn
  // the same way from the same shape; one that needs a program this machine lacks says which.
  function planLimits(items, again) {
    const box = el("div", "usage-limits");
    const until = (t) => {
      const mins = Math.max(0, Math.round((t * 1000 - Date.now()) / 60000)), d = Math.floor(mins / 1440);
      const h = Math.floor(mins % 1440 / 60), m = mins % 60;
      const span = d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
      return tr(`Resets in ${span}`, `${span} 后重置`);
    };
    const name = (w) => w.minutes >= 10080 ? tr("Weekly limit", "每周限额")
      : w.minutes >= 1440 ? tr(`${Math.round(w.minutes / 1440)}-day limit`, `${Math.round(w.minutes / 1440)} 天限额`)
        : w.minutes ? tr(`${Math.round(w.minutes / 60)}h limit`, `${Math.round(w.minutes / 60)} 小时限额`)
          : tr("Limit", "限额");
    for (const item of items) {
      const group = el("div", "usage-limit-group"), head = el("div", "usage-limit-head");
      head.append(el("b", "", item.name));
      if (item.plan) head.append(el("span", "plan", item.plan));
      group.append(head);
      if (item.state === "ok") {
        for (const w of item.windows) {
          const left = Math.round(100 - w.used_percent), row = el("div", "usage-limit"), what = el("div", "what");
          what.append(el("b", "", name(w)), el("span", "", w.resets_at ? until(w.resets_at) : ""));
          const ring = el("span", "ring" + (left <= 10 ? " low" : ""));
          ring.style.setProperty("--left", String(left));
          ring.setAttribute("aria-hidden", "true");
          row.append(what, el("span", "left", tr(`${left}% left`, `剩余 ${left}%`)), ring);
          group.append(row);
        }
      } else {
        const missing = item.state === "missing", hint = el("div", "usage-limit-hint");
        hint.append(text(missing ? tr(`${item.name} reports what is left of a plan only through the ${item.source}, `
          + "which is not installed on this computer. Install it and sign in to see your limits here.",
          `${item.name} 只通过 ${item.source} 提供订阅的剩余额度，而这台电脑尚未安装。安装并登录后即可在这里查看。`)
          : item.state === "signed_out" ? tr(`The ${item.source} is installed but not signed in.`,
            `${item.source} 已安装但尚未登录。`)
            : tr(`The ${item.source} could not report your limits.`, `${item.source} 未能返回额度。`)
              + (item.detail ? ` ${item.detail}` : "")));
        const steps = el("div", "steps");
        for (const command of missing ? [item.install, item.login] : [item.login]) {
          if (command) steps.append(el("code", "", command));
        }
        if (missing && item.can_install) {
          steps.append(button(tr("Install Codex CLI…", "安装 Codex CLI…"), async () => {
            // the button only asks; what will run is spelled out, and nothing runs until the person agrees
            const yes = await confirmDialog(tr("Install the Codex CLI?", "安装 Codex CLI？"),
              tr(`Freehand will run “${item.install}” on this computer. That downloads OpenAI's Codex command-line `
                + "program from the npm registry and installs it for your user account, next to your other global "
                + "npm programs. Nothing else is changed, and Freehand does not read Codex's sign-in. Afterwards, "
                + `run “${item.login}” in a terminal to sign in. You can remove it later with `
                + "“npm uninstall -g @openai/codex”.",
              `Freehand 将在这台电脑上运行“${item.install}”：从 npm 仓库下载 OpenAI 的 Codex 命令行程序，并安装到`
                + "你的用户账号下（与其他全局 npm 程序放在一起）。不会改动其他内容，Freehand 也不会读取 Codex 的登录"
                + `信息。安装后请在终端运行“${item.login}”登录。之后可用“npm uninstall -g @openai/codex”卸载。`),
              tr("Install", "安装"));
            if (!yes) return;
            const done = await post("limits-install", { service: item.id, confirm: true });
            if (!done.ok) toast(tr("Codex CLI was not installed.", "Codex CLI 未能安装。")
              + (done.detail ? ` ${done.detail}` : ""));
            await again();
          }, "ink"));
        }
        steps.append(button(tr("Check again", "重新检查"), again));
        hint.append(steps);
        group.append(hint);
      }
      const foot = el("p", "lede fine-print", item.state === "ok"
        ? tr(`Reported by the ${item.source} for the account it is signed in to. `,
          `由 ${item.source} 按其登录的账号报告。`) : "");
      if (item.manage) {
        const link = el("a", "", tr("Manage usage ↗", "管理用量 ↗"));
        link.href = item.manage; link.target = "_blank"; link.rel = "noopener noreferrer";
        foot.append(link);
      }
      group.append(foot);
      box.append(group);
    }
    return box;
  }

  const cnyMoney = (n) => {
    if (!n) return "¥0.00";
    if (n > 0 && n < 0.01) return "<¥0.01";
    return "¥" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };

  function usageChart(found, period, fmtMoney = money) {
    const buckets = usageBuckets(found, period), n = buckets.length;
    const top = Math.max(...buckets.map((b) => b.cost), 0.01);
    const chart = el("div", "usage-chart");
    chart.setAttribute("role", "img");
    chart.setAttribute("aria-label", tr("Estimated cost over time", "预估费用随时间变化"));
    const plot = el("div", "plot"), hits = el("div", "hits"), tip = el("div", "usage-tip");
    const centre = (i) => (i + 0.5) / n * 100;
    const heights = buckets.map((b) => b.cost > 0 ? b.cost / top * 100 : 0);
    const show = (i) => {
      [...hits.children].forEach((slot, k) => slot.classList.toggle("on", k === i));
      const at = centre(i), { label, total } = buckets[i];
      tip.style.left = `${at}%`;
      tip.style.bottom = `calc(${heights[i]}% + 12px)`;
      tip.style.transform = `translateX(${-at}%)`;                  // the first and last stay inside the card
      tip.replaceChildren(el("span", "", label), el("b", "", fmtMoney(buckets[i].cost)),
        el("span", "", tr(`${fmtMoney(total)} to date`, `累计 ${fmtMoney(total)}`)));
      chart.classList.add("reading");
    };
    buckets.forEach((b, i) => {
      const slot = el("div"), bar = el("div", "bar");
      if (heights[i]) { bar.style.height = `${heights[i]}%`; slot.append(bar); } else slot.classList.add("none");
      bar.style.animationDelay = `${Math.min(i * 12, 300)}ms`;
      slot.addEventListener("mouseenter", () => show(i));
      hits.append(slot);
    });
    hits.addEventListener("mouseleave", () => {
      chart.classList.remove("reading");
      for (const slot of hits.children) slot.classList.remove("on");
    });
    plot.append(hits, tip);
    const axis = el("div", "axis");
    for (const i of n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...buckets.keys()]) {
      const label = el("span", "", buckets[i].label);
      label.style.left = `${centre(i)}%`;
      label.style.transform = `translateX(${-centre(i)}%)`;
      axis.append(label);
    }
    chart.append(plot, axis);
    return chart;
  }
  // each model's share of the cost as a stretch of one ring, the ring itself the logo's colours all the way round
  // (yellow at the top, through orange, red, pink and violet, to blue and cyan), parted by a thin gap between
  // models; the total in its middle, a legend beside it, and pointing at either picks out both
  const SPECTRUM = ["#ffc42e", "#ff8a2a", "#ff4a4a", "#ff4d8d", "#d43dd0", "#7a4dff", "#3a78ff", "#22c3f3"];
  const hue = (t) => {
    const x = Math.min(Math.max(t, 0), 1) * (SPECTRUM.length - 1), i = Math.min(Math.floor(x), SPECTRUM.length - 2);
    const rgb = (c) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16));
    const [from, to] = [rgb(SPECTRUM[i]), rgb(SPECTRUM[i + 1])];
    return `rgb(${from.map((v, k) => Math.round(v + (to[k] - v) * (x - i))).join(" ")})`;
  };
  function modelRing(models, cost, fmtMoney = money) {
    const box = el("div", "usage-models"), figure = el("div", "usage-ring"), legend = el("div", "usage-legend");
    const paint = el("div", "paint"), ranked = [...models].sort((a, b) => b[1].cost - a[1].cost);
    const middle = el("div", "middle"), centre = (big, small) => middle.replaceChildren(el("b", "", big),
      el("span", "", small));
    const whole = () => centre(fmtMoney(cost), tr(`${ranked.length} model${ranked.length === 1 ? "" : "s"}`,
      `${ranked.length} 个模型`));
    // where each priced model's stretch starts and ends, as fractions of the way round
    const spans = [];
    let at = 0;
    for (const [, m] of ranked) {
      const part = cost > 0 ? m.cost / cost : 0;
      spans.push(part > 0 ? [at, at + part] : null);
      at += part;
    }
    const parts = spans.filter(Boolean).length, gap = parts > 1 ? 2.5 : 0;
    const draw = (k) => {
      const stops = [];
      spans.forEach((span, i) => {
        if (!span) return;
        const [start, end] = span.map((t) => t * 360), from = start + gap / 2, to = Math.max(end - gap / 2, from);
        const shade = (c) => k === null || k === i ? c : `color-mix(in srgb, ${c} 22%, transparent)`;
        stops.push(`transparent ${start}deg ${from}deg`);
        for (let d = from; d < to; d += 12) stops.push(`${shade(hue(d / 360))} ${d}deg`);
        stops.push(`${shade(hue(to / 360))} ${to}deg`, `transparent ${to}deg ${end}deg`);
      });
      paint.style.background = stops.length ? `conic-gradient(${stops.join(", ")})` : "var(--fill)";
    };
    // two services can offer a model of the same name: then each says which it is
    const names = ranked.map(([m]) => modelLabel(m) || "Unknown model");
    const lines = [];
    ranked.forEach(([name, m], i) => {
      const shown = modelLabel(name) || tr("Unknown model", "未知模型");
      const twin = names.filter((n) => n === shown).length > 1;
      const share = cost > 0 && m.cost > 0 ? Math.max(1, Math.round(m.cost / cost * 100)) : 0;
      const line = el("div", "usage-model"), what = el("div", "what"), dot = el("span", "dot");
      dot.style.background = spans[i] ? hue((spans[i][0] + spans[i][1]) / 2) : "var(--fill-strong)";
      what.append(el("b", "", shown), el("span", "", [twin ? name : "",
        tr(`${m.count} conversation${m.count === 1 ? "" : "s"}`, `${m.count} 个会话`)].filter(Boolean).join(" · ")));
      line.append(dot, what, el("span", "share", share ? `${share}%` : ""),
        el("span", "amount", m.cost > 0 || m.priced ? fmtMoney(m.cost) : tr("No price", "无价格")));
      line.title = name || "";
      line.addEventListener("mouseenter", () => pick(i));
      legend.append(line);
      lines.push([line, share, shown]);
    });
    let picked = null;
    const pick = (k) => {
      if (k === picked) return;
      picked = k;
      box.classList.toggle("reading", k !== null);
      lines.forEach(([line], i) => line.classList.toggle("on", i === k));
      draw(k);
      if (k === null || !lines[k][1]) whole(); else centre(`${lines[k][1]}%`, lines[k][2]);
    };
    // the ring is one painted circle: which stretch the pointer is on is read from its angle
    figure.addEventListener("mousemove", (event) => {
      const r = figure.getBoundingClientRect(), x = event.clientX - r.left - r.width / 2;
      const y = event.clientY - r.top - r.height / 2, far = Math.hypot(x, y) / (r.width / 2);
      const t = ((Math.atan2(x, -y) / (2 * Math.PI)) + 1) % 1;
      const k = far > 0.72 && far <= 1 ? spans.findIndex((span) => span && t >= span[0] && t < span[1]) : -1;
      pick(k < 0 ? null : k);
    });
    box.addEventListener("mouseleave", () => pick(null));
    draw(null);
    whole();
    figure.append(paint, middle);
    box.append(figure, legend);
    return box;
  }
  const panels = {
    async files(body, sid) {
      // where the list was, per conversation: back from a file, or the tab opened again, it is there still
      let { folder, root, order, mode } = filesAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" };
      const tree = el("div", "file-tree"), bread = el("div", "wb-breadcrumb");
      // the filter says what it is in the field itself, as a search field does
      const search = el("input", "wb-filter");
      search.type = "search";
      search.placeholder = tr("Filter this folder", "筛选当前文件夹");
      search.setAttribute("aria-label", search.placeholder);
      search.autocomplete = "off";
      search.spellcheck = false;
      let items = [];
      const select1 = (row) => {
        tree.querySelectorAll(".file-row.selected").forEach((r) => r.classList.remove("selected"));
        row.classList.add("selected");
      };
      // a row's other actions are in its menu, under the pointer, instead of a row of buttons above the list
      const rowMenu = (anchor, item, f) => {
        select1(item);
        if (f.directory) {
          popMenu(anchor, [f.name, ["Open", () => { folder = f.path; guard(load)(); }],
            ["Open in editor", () => editor(f.path, 1, sid)], "-", ["Copy path", () => copy(f.path, "path copied")]]);
        } else {
          const extra = [["Save as…", () => saveAs(f.path, sid)], ["Feedback", () => feedback(f.path)]];
          void fileMenu(anchor, sid, f.path, extra);
        }
      };
      const render = () => {
        tree.replaceChildren();
        const found = items.filter((f) => f.name.toLowerCase().includes(search.value.toLowerCase()));
        found.sort((a, b) => Number(b.directory) - Number(a.directory)
          || (order === "modified" ? b.modified - a.modified : a.name.localeCompare(b.name)));
        for (const f of found) {
          const item = el("div", "file-row");
          const name = button("", async () => {
            select1(item);
            if (f.directory) { folder = f.path; await load(); } else previewFile(sid, f.path);
          }, f.directory ? "file-name folder" : "file-name");
          name.replaceChildren(icon(f.directory ? "folder" : "file"), el("span", "", f.name));
          name.title = f.path;
          name.addEventListener("contextmenu", (event) => { event.preventDefault(); rowMenu(name, item, f); });
          const more = el("button", "icon row-more");
          more.type = "button";
          more.setAttribute("aria-label", `More for ${f.name}`);
          more.append(icon("more"));
          more.addEventListener("click", () => rowMenu(more, item, f));
          item.append(name, el("span", "sub", f.directory ? "" : size(f.bytes)), more);
          tree.append(item);
        }
        if (!found.length) {
          tree.append(text(search.value ? tr("Nothing here matches.", "没有匹配的文件。")
            : tr("This folder is empty.", "此文件夹为空。"), "lede empty"));
        }
      };
      const load = async () => {
        const data = await request("files", { root, path: folder }, sid);
        if (!active(body)) return;
        folder = data.folder;
        filesAt.set(sid, { folder, root, order, mode });
        items = data.items;
        if (mode === "changed") {
          const changes = await api(`/api/sessions/${sid}/changes`);
          const paths = new Set(changes.files.map((f) => data.root + "/" + f.path));
          items = items.filter((f) => f.directory || paths.has(f.path));
        }
        // the folder as the steps from the top one, each a way back up
        const steps = [];
        const inside = folder.startsWith(data.root) ? folder.slice(data.root.length).split(/[\\/]/).filter(Boolean) : [];
        const top = root === "session" ? tr("Conversation data", "会话数据") : baseName(data.root) || data.root;
        [top, ...inside].forEach((name, i) => {
          const target = [data.root, ...inside.slice(0, i)].join("/");
          if (i) steps.push(el("span", "crumb-sep", "/"));
          const step = button(name, () => { folder = target; return load(); }, "crumb");
          step.title = target;
          step.disabled = i === inside.length;
          steps.push(step);
        });
        bread.replaceChildren(...steps);
        bread.title = folder;
        render();
      };
      search.addEventListener("input", render);
      const promote = async () => {
        const destination = await askText("Move to project", "Choose a new absolute project folder. Files will be "
          + "copied or moved there. You will choose how to preserve the original files next.");
        if (!destination) return;
        const mode = await openDialog((box, done) => {
          box.append(el("h2", "", "Copy or move working files?"), text("The original conversation and its context "
            + "stay in place. Moving leaves its working folder empty and old file links may no longer work. "
            + "Shared workspaces can only be copied."), row(button("Cancel", () => done(null)),
            button("Copy (keep original)", () => done("copy")), button("Move files", () => done("move"))));
        });
        if (!mode) return;
        const done = await post("promote", { destination, move: mode === "move", confirm: true }, sid);
        await addProject(done.path);
        toast("Project ready. Start a new conversation there; the original conversation history is preserved.");
      };
      const tools = el("button", "icon");
      tools.type = "button";
      tools.title = tr("View options and actions", "显示选项与操作");
      tools.setAttribute("aria-label", tr("Folder actions", "文件夹操作"));
      tools.setAttribute("aria-haspopup", "menu");
      tools.append(icon("more"));
      const tick = (on, words) => `${on ? "✓ " : ""}${words}`;
      tools.addEventListener("click", () => popMenu(tools, [
        tr("Show", "显示"),
        [tick(root === "work" && mode === "all", tr("All files", "全部文件")), () => {
          root = "work"; mode = "all"; folder = "."; guard(load)(); }],
        [tick(root === "work" && mode === "changed", tr("Changed files", "改动的文件")), () => {
          root = "work"; mode = "changed"; folder = "."; guard(load)(); }],
        [tick(root === "session", tr("Conversation data", "会话数据")), () => {
          root = "session"; mode = "all"; folder = "."; guard(load)(); }],
        "-",
        tr("Sort by", "排序"),
        [tick(order === "name", tr("Name", "名称")), () => { order = "name"; filesAt.set(sid, { folder, root, order,
          mode }); render(); }],
        [tick(order === "modified", tr("Recently modified", "最近修改")), () => { order = "modified";
          filesAt.set(sid, { folder, root, order, mode }); render(); }],
        "-",
        [tr("Open working folder", "打开工作目录"), guard(() => openWorkingFolder({ session: sid }))],
        [tr("Open in editor", "在编辑器中打开"), () => editor(".", 1, sid)],
        [tr("Move to project…", "迁移到项目…"), guard(promote)],
      ]));
      const bar = row(bread, tools);
      bar.classList.add("files-bar");
      body.replaceChildren(bar, search, tree);
      await load();
    },
    async git(body, sid) {
      if (view.overview?.offer_mingit && window.freehandGitTools) {
        body.replaceChildren(text(tr("Git is not installed.", "尚未安装 Git。")));
        window.freehandGitTools.offer(body, () => { if (active(body)) open("git"); });
        return;
      }
      const data = await request("git", {}, sid);
      if (!active(body)) return;
      const content = el("div", "git-content"), tabs = el("div", "wb-tabs");
      const refresh = () => open("git");
      const op = async (action, extra = {}) => {
        const result = await post("git", { action, ...extra }, sid);
        if (result.output) toast(result.output.slice(-300));
        if (result.path) {
          await addProject(result.path);
          toast("Worktree created. New conversations here have an isolated working folder.");
        } else await refresh();
      };
      const remote = async (action) => {
        const where = action === "push" && data.push_to ? ` Push goes to ${data.push_to}.` : "";
        if (await danger(cap(action), "Use this branch's configured remote? Git credentials and hooks are used. "
          + "Pull is fast-forward only; push never force-pushes." + where, cap(action))) {
          let upstream = "";
          if (action === "push" && !data.upstream) {
            upstream = await askText("Set upstream", "Remote name for this branch", data.remotes[0] || "origin");
            if (!upstream) return;
          }
          await op(action, { confirm: true, upstream,
            ...(action === "push" && data.push_to && !upstream ? { expect: data.push_to } : {}) });
        }
      };
      const summary = el("span", "git-branch");
      summary.append(icon("gitbranch"), el("b", "", data.branch || tr("Detached HEAD", "游离 HEAD")));
      const sync = data.ahead || data.behind ? `↑${data.ahead} ↓${data.behind}`
        : data.upstream ? tr("Up to date", "已同步") : tr("No upstream", "未设置上游");
      summary.append(el("span", "git-sync", sync));
      summary.title = [data.root, data.upstream || tr("No upstream", "未设置上游")].join("\n");
      const more = iconButton("more", tr("Git actions", "Git 操作"), () => popMenu(more, [
        ...["fetch", "pull", "push"].map((action) => [tr(cap(action)), () => guard(remote)(action)]),
        [tr("Open in editor", "在编辑器中打开"), () => guard(() => editor(".", 1, sid))()],
        "-",
        [tr("Stash (including untracked)", "贮藏（含未跟踪文件）"), () => guard(op)("stash")],
        [tr("Pop stash", "恢复最近的贮藏"), () => guard(op)("stash-pop")],
      ]), "git-options");
      more.setAttribute("aria-haspopup", "menu");
      const heading = row(summary, more);
      heading.classList.add("git-heading");
      body.replaceChildren(heading, tabs, content);
      const views = {
        Changes() {
          const chosen = new Set(), list = el("div", "git-files"), patch = el("div", "git-patch diff");
          const selection = row();
          selection.hidden = true;
          selection.classList.add("git-selection");
          patch.tabIndex = 0;
          const detail = el("div", "wb-review"), selected = { path: "", staged: false };
          const show = async (file, staged) => {
            selected.path = file.path; selected.staged = staged;
            const diff = await request("git-diff", { path: file.path, staged: staged ? "1" : "0",
              untracked: file.index === "?" ? "1" : "0" }, sid);
            if (!active(body)) return;
            // coloured as the conversation's diffs are, and opened with the file rather than below the fold
            patch.innerHTML = diff.patch ? diffHtml(diff.patch) : "";
            if (!diff.patch) patch.textContent = tr("No textual difference.", "没有文本差异。");
            if (diff.cut) patch.append(text(tr("Diff truncated", "差异已截断")));
            list.querySelectorAll(".wb-row").forEach((r) => r.classList.toggle("on", r.dataset.path === file.path));
            detail.replaceChildren(row(text(tr(staged ? "Staged" : "Working tree", staged ? "已暂存" : "工作目录")),
              button("Preview", () => previewFile(sid, data.root + "/" + file.path)),
              button("Feedback", () => feedback(file.path)),
              button("Editor", () => editor(data.root + "/" + file.path, 1, sid))), patch);
          };
          for (const f of data.files) {
            const check = el("input"); check.type = "checkbox"; check.setAttribute("aria-label", `Select ${f.path}`);
            check.addEventListener("change", () => {
              if (check.checked) chosen.add(f.path); else chosen.delete(f.path);
              selection.hidden = !chosen.size;
            });
            const name = button("", () => show(f, false), "file-name");
            const code = `${f.index}${f.worktree}`.trim() || "M";
            name.replaceChildren(el("span", `git-st st-${code[0] === "?" ? "U" : code[0]}`, code), el("span", "",
              f.path));
            const line = row(check, name);
            if (f.unchecked) {
              line.title = tr("A content filter this repository configures was not run, so this file may not have "
                + "changed", "此仓库配置的内容过滤器未运行，该文件可能并未改动");
              line.append(el("span", "git-unchecked", tr("not checked", "未计算")));
            }
            line.dataset.path = f.path;
            if (f.index !== " " && f.index !== "?") line.append(button("Staged", () => show(f, true)));
            list.append(line);
          }
          if (!data.files.length) list.append(panelEmpty("checkCircle", tr("Nothing to commit", "没有可提交的内容"),
            tr("Working tree clean", "工作区干净")));
          const message = field("Commit message");
          message.input.value = commitDrafts.get(data.root) || "";
          message.input.addEventListener("input", () => commitDrafts.set(data.root, message.input.value));
          const selectedPaths = () => {
            if (!chosen.size) throw new Error("Select files first.");
            return [...chosen];
          };
          selection.append(button("Stage selected", () => op("stage", { paths: selectedPaths() })),
            button("Unstage", () => op("unstage", { paths: selectedPaths() })),
            button("Discard unstaged…", async () => {
              const paths = selectedPaths();
              if (await danger("Discard unstaged changes?", paths.join("\n"), "Discard"))
                await op("discard", { paths, confirm: true });
            }, "danger"));
          content.replaceChildren(list, selection, detail);
          if (data.files.length) content.append(message.wrap,
            button("Commit staged", async () => {
              if (await confirmDialog("Commit staged files?", "Git hooks and signing run as configured. "
                + "Only the index is committed.", "Commit")) {
                const said = message.input.value;
                commitDrafts.delete(data.root);             // before the panel is drawn again around the commit
                try { await op("commit", { message: said }); }
                catch (err) { commitDrafts.set(data.root, said); throw err; }
              }
            }));
          if (data.files.some((f) => `${f.index}${f.worktree}`.includes("U")
            || ["AA", "DD"].includes(`${f.index}${f.worktree}`))) {
            content.append(text("Resolve conflicting files in your editor, then stage."));
          }
          if (data.files.length) show(data.files[0], false).catch(() => {});
        },
        History() {
          content.replaceChildren();
          const detail = el("pre", "git-patch");
          for (const line of data.log.split("\n").filter(Boolean)) {
            content.append(button(line, async () => {
              const found = await request("git-commit", { commit: line.split("\t")[0] }, sid);
              detail.textContent = found.patch + (found.cut ? "\n[Truncated]" : "");
            }, "commit-row"));
          }
          content.append(detail, el("h3", "", "Stashes"), el("pre", "", data.stashes.join("\n") || "No stashes"));
        },
        Branches() {
          content.replaceChildren();
          for (const branch of data.branches) content.append(row(el("code", "file-name", branch),
            button("Switch", () => op("switch", { branch })), button("Delete…", async () => {
              if (await danger("Delete branch?", "Only merged branches can be deleted here. Worktrees are kept.",
                "Delete"))
                await op("branch-delete", { branch, confirm: true });
            }), button("Merge…", async () => {
              if (await danger("Merge branch?", `Merge ${branch} into ${data.branch}?`, "Merge"))
                await op("merge", { branch });
            })));
          content.append(button("Create & switch branch…", async () => {
            const branch = await askText("New branch", "Branch name");
            if (branch) await op("branch", { branch });
          }));
        },
        Remotes() {
          content.replaceChildren(text("Git uses its own credentials. Do not put passwords in remote URLs."));
          for (const name of data.remotes) content.append(card(name, "", button("Remove…", async () => {
            if (await danger("Remove remote?", "Local branches and commits are kept.", "Remove"))
              await op("remote-remove", { name, confirm: true });
          })));
          content.append(button("Add remote…", async () => {
            const name = await askText("Remote name", "For example: origin");
            if (!name) return;
            const url = await askText("Remote URL", "HTTPS or git@host:repository; no embedded passwords.");
            if (url) await op("remote-add", { name, url, confirm: true });
          }));
        },
        Worktrees() {
          content.replaceChildren(text("Parallel conversations sharing a folder can overlap. A worktree isolates "
            + "files and the Git index while sharing repository history."));
          for (const w of data.worktrees) content.append(card(w.branch || "Detached HEAD", w.worktree,
            button("Open project", () => addProject(w.worktree)), button("Remove…", async () => {
              if (await danger("Remove worktree?", "Only a clean worktree without active conversations can be removed. "
                + "Git refuses dirty trees. The branch and history are kept.", "Remove"))
                await op("worktree-remove", { path: w.worktree, confirm: true });
            }, "danger")));
          content.append(button("New isolated worktree…", async () => {
            const branch = await askText("New worktree",
              "New branch name. The folder is managed under Freehand/worktrees.");
            if (branch) await op("worktree-add", { branch });
          }));
        },
      };
      for (const [name, draw] of Object.entries(views)) {
        const tab = button(name, () => {
          tabs.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.name === name)); draw();
        });
        tab.dataset.name = name; tabs.append(tab);
      }
      tabs.firstChild.classList.add("on"); views.Changes();
    },
    async preview(body, sid) {
      const saved = recall("freehand.previewURLs", {});
      const frame = el("iframe", "dev-preview"); frame.title = "Local development server";
      frame.setAttribute("sandbox", "allow-scripts allow-forms allow-same-origin allow-modals allow-downloads");
      frame.referrerPolicy = "no-referrer";
      const tool = iconButton;
      const address = textBox(saved[sid] || "", "text", "localhost:3000");
      address.className = "preview-address";
      address.setAttribute("aria-label", tr("Development server URL", "开发服务器地址"));
      const stage = el("div", "preview-stage");
      const problem = el("p", "preview-problem");
      const errorsBox = el("div", "preview-errors-panel");
      errorsBox.hidden = true;
      let phone = recall("freehand.previewPhone", false);
      let inspectSession = null, picking = false, errorsOpen = false;
      const capturedErrors = [];

      const insertDraftSnippet = (snippet) => {
        const cur = input.value || "";
        const sep = cur && !cur.endsWith("\n") ? "\n\n" : "";
        const next = cur + sep + snippet + "\n";
        setInput(next, next.length);
        grow();
        input.focus();
      };
      const formatError = (err) => {
        const tag = { console: "console.error", runtime: "Runtime Error",
          promise: "Unhandled Rejection", network: "Network Error" }[err.kind] || err.kind;
        return `[Preview ${tag} · ${err.url || "/"}]\n${err.message}`
          + (err.detail && err.detail !== err.message ? `\n${err.detail}` : "");
      };
      const formatElement = (info) => {
        const zh = document.documentElement.lang === "zh-CN";
        const cls = (info.classes || []).length ? `.${info.classes.join(".")}` : "";
        const head = zh ? `[页面元素 · ${info.url || "/"} · ${info.viewport || ""}]`
          : `[Page Element · ${info.url || "/"} · ${info.viewport || ""}]`;
        const lines = [
          head,
          `- ${zh ? "选择器" : "Selector"}: \`${info.selector || info.tag}\``,
          `- ${zh ? "标签" : "Element"}: \`<${info.tag}${info.id ? `#${info.id}` : ""}${cls}>\``
            + (info.text ? ` · "${info.text}"` : ""),
        ];
        if (info.rect) {
          lines.push(`- ${zh ? "尺寸位置" : "Box"}: ${info.rect.w}×${info.rect.h}px @ (${info.rect.x}, ${info.rect.y})`);
        }
        if (info.styles) lines.push(`- ${zh ? "计算样式" : "Styles"}: ${info.styles}`);
        return lines.join("\n");
      };

      const errBtn = el("button", "icon preview-errors-btn");
      errBtn.type = "button";
      const errCount = el("span", "preview-err-count", "0");
      errBtn.append(icon("bug"), errCount);
      errBtn.title = tr("Console & network errors from preview", "预览页控制台与网络报错");
      errBtn.setAttribute("aria-label", errBtn.title);
      const drawErrors = () => {
        errCount.textContent = String(capturedErrors.length);
        errBtn.classList.toggle("has-errors", capturedErrors.length > 0);
        errBtn.setAttribute("aria-pressed", String(errorsOpen));
        errorsBox.hidden = !errorsOpen;
        if (!errorsOpen) return;
        const head = el("div", "preview-errors-head");
        head.append(el("b", "", tr(`Preview errors (${capturedErrors.length})`,
          `预览页报错（${capturedErrors.length}）`)));
        if (capturedErrors.length) {
          head.append(
            button(tr("Insert all to draft", "全部带入草稿"), () => {
              insertDraftSnippet(capturedErrors.map(formatError).join("\n\n"));
              toast(tr("Errors inserted into draft", "已将全部报错填入草稿"));
            }, "ink"),
            button(tr("Clear", "清空"), () => { capturedErrors.length = 0; drawErrors(); }, "quiet-btn"),
          );
        }
        const rows = capturedErrors.length
          ? capturedErrors.slice().reverse().map((err) => {
            const r = el("div", "preview-error-row");
            const info = el("div", "preview-error-text");
            info.append(el("span", "mcp-badge", err.kind), el("code", "", err.message));
            if (err.detail && err.detail !== err.message) {
              info.append(el("small", "", err.detail.slice(0, 220)));
            }
            r.append(info, button(tr("To draft", "入稿"), () => {
              insertDraftSnippet(formatError(err));
              toast(tr("Error inserted into draft", "已将报错填入草稿"));
            }));
            return r;
          })
          : [el("p", "lede", tr("No console, runtime, or failed-fetch errors captured yet.",
            "暂未捕获到控制台报错、脚本异常或失败的网络请求。"))];
        errorsBox.replaceChildren(head, ...rows);
      };
      errBtn.addEventListener("click", () => { errorsOpen = !errorsOpen; drawErrors(); });

      const setPick = (on) => {
        picking = Boolean(on);
        pickBtn.setAttribute("aria-pressed", String(picking));
        pickBtn.classList.toggle("on", picking);
        if (inspectSession && frame.contentWindow) {
          frame.contentWindow.postMessage({
            source: "freehand-preview-host", token: inspectSession.token, command: "pick", active: picking,
          }, inspectSession.proxy_origin);
        }
      };
      const pickBtn = tool("crosshair", tr("Pick element to draft", "拾取页面元素填入草稿"), async () => {
        if (!inspectSession) await connect();
        if (!inspectSession) {
          toast(tr("Element picker works on local HTTP dev servers.", "元素拾取仅支持本地 HTTP 开发服务器。"));
          return;
        }
        setPick(!picking);
        if (picking) toast(tr("Click any element in the preview (Esc cancels)", "请点击预览页中的任意元素（Esc 取消）"));
      }, "toggle");

      const onPreviewMessage = (event) => {
        if (!active(body)) { window.removeEventListener("message", onPreviewMessage); return; }
        if (!inspectSession || event.origin !== inspectSession.proxy_origin) return;
        const d = event.data;
        if (!d || d.source !== "freehand-preview-inspector" || d.token !== inspectSession.token) return;
        if (d.type === "picked" && d.element) {
          setPick(false);
          insertDraftSnippet(formatElement(d.element));
          toast(tr("Element context inserted into draft", "已将页面元素上下文填入草稿"));
        } else if (d.type === "pick_cancelled") {
          setPick(false);
        } else if (d.type === "error") {
          capturedErrors.push(d);
          if (capturedErrors.length > 50) capturedErrors.shift();
          drawErrors();
        }
      };
      window.addEventListener("message", onPreviewMessage);

      const fit = () => {
        stage.classList.toggle("phone", phone);
        for (const [node, on] of [[wide, !phone], [narrow, phone]]) node.setAttribute("aria-pressed", String(on));
      };
      const load = async () => {
        const typed = address.value.trim() || "localhost:3000";
        const u = new URL(/^[a-z]+:\/\//i.test(typed) ? typed : `http://${typed}`);
        if (!["http:", "https:"].includes(u.protocol) || !["127.0.0.1", "localhost"].includes(u.hostname)
          || !u.port || u.username || u.password || u.port === location.port) throw new Error("Use a different local "
            + "development port, not Freehand's own service. Example: http://localhost:3000");
        address.value = typed;
        saved[sid] = typed; keep("freehand.previewURLs", saved);
        capturedErrors.length = 0;
        setPick(false);
        drawErrors();
        if (u.protocol === "http:") {
          try {
            inspectSession = await api("/api/workbench/preview-inspect", { url: u.href });
            frame.src = inspectSession.proxy_url;
            stage.replaceChildren(frame);
            problem.textContent = tr("Inspector active: pick elements or capture console/fetch errors into draft.",
              "拾取器已就绪：可点击准星拾取页面元素，报错会自动归集并支持一键填入草稿。");
            return;
          } catch { inspectSession = null; }
        }
        inspectSession = null;
        // Cookies are host-scoped, not port-scoped. Never disclose this app's cookie to a development server.
        u.hostname = location.hostname === "localhost" ? "127.0.0.1" : "localhost";
        frame.src = u.href;
        stage.replaceChildren(frame);
        problem.textContent = tr("A blank page? The server may refuse to be framed: open it in your browser.",
          "页面空白？服务器可能禁止嵌入，请在浏览器中打开。");
      };
      const connect = async () => { try { await load(); } catch (error) { problem.textContent = error.message; } };
      const form = el("form", "preview-bar");
      const wide = tool("monitor", tr("As wide as the panel", "与面板同宽"), () => { phone = false;
        keep("freehand.previewPhone", false); fit(); }, "toggle");
      const narrow = tool("phone", tr("As wide as a phone", "手机宽度"), () => { phone = true;
        keep("freehand.previewPhone", true); fit(); }, "toggle");
      const devices = el("span", "preview-devices");
      devices.append(pickBtn, errBtn, wide, narrow);
      form.append(tool("refresh", tr("Load again", "重新加载"), connect), address, devices,
        tool("external", tr("Open in your browser", "在浏览器中打开"), async () => {
          await connect();
          const raw = address.value.trim() || "localhost:3000";
          const target = /^[a-z]+:\/\//i.test(raw) ? raw : `http://${raw}`;
          window.open(target, "_blank", "noopener,noreferrer");
        }));
      form.addEventListener("submit", (event) => { event.preventDefault(); void connect(); });
      const terminal = button(tr("Open a terminal", "打开终端"), () => window.freehandPanels?.terminal.show());
      const go = button(tr("Open", "打开"), connect, "ink");
      stage.append(panelEmpty("globe", tr("Preview a local site", "预览本地网站"), tr("Start your dev server in a "
        + "terminal, then type its address above. Only addresses on this computer open here.", "先在终端里启动开发"
        + "服务器，再在上方输入它的地址。这里只能打开本机地址。"), terminal, go));
      fit();
      drawErrors();
      body.replaceChildren(form, errorsBox, stage, problem);
      if (saved[sid]) void connect();
    },
    async tasks(body) {
      // Cards are kept by conversation and changed in place as the list is fetched again, so a clock keeps
      // running, a button pressed keeps its state, and a card that leaves the tab folds away instead of vanishing.
      let filter = "running", first = true, items = [];
      const cards = new Map(), list = el("div", "act-list"), tabs = el("div", "wb-tabs act-tabs");
      const bar = el("div", "act-bar"), all = el("button", "btn act-all", tr("Mark all reviewed", "全部标为已查看"));
      all.type = "button";
      bar.append(tabs, all);
      body.replaceChildren(bar, list);
      const reviewedAt = (s) => (s.id in seen ? seen[s.id] : s.seen || 0);
      const unread = (s) => !s.busy && s.updated > reviewedAt(s) + 1;
      const failed = (s) => !s.busy && ["error", "failed", "interrupted"].includes(s.status);
      // failed ones wait here until looked at, as the unread do: reviewed, they leave, and All still lists them
      const tests = { running: (s) => s.busy, failed: (s) => failed(s) && unread(s), unread, all: () => true };
      const ago = (ts) => {
        const m = Math.round(Math.max(Date.now() / 1000 - ts, 0) / 60);
        return m < 1 ? tr("just now", "刚刚") : m < 60 ? tr(`${m} min ago`, `${m} 分钟前`)
          : m < 1440 ? tr(`${Math.round(m / 60)} h ago`, `${Math.round(m / 60)} 小时前`)
            : tr(`${Math.round(m / 1440)} d ago`, `${Math.round(m / 1440)} 天前`);
      };
      const clock = (since) => {
        const t = Math.max(0, Math.floor(Date.now() / 1000 - since));
        const pad = (n) => String(n).padStart(2, "0");
        return t < 60 ? `${t}s` : t < 3600 ? `${Math.floor(t / 60)}:${pad(t % 60)}`
          : `${Math.floor(t / 3600)}:${pad(Math.floor(t / 60) % 60)}:${pad(t % 60)}`;
      };
      const doingText = (d) => !d ? tr("Working in another window", "在另一个窗口中运行")
        : { thinking: tr("Working", "工作中"), writing: tr("Writing a reply", "正在写回复"),
          retrying: tr("Retrying…", "正在重试…"), compacting: tr("Compacting the context…", "正在压缩上下文…"),
          tool: tr(`Using ${d.text}…`, `正在使用 ${d.text}…`) }[d.kind] || d.text || tr("Working…", "运行中…");
      const statusText = (s) => ({ replied: tr("Done", "已完成"), error: tr("Failed", "失败"),
        failed: tr("Failed", "失败"), interrupted: tr("Interrupted", "已中断") })[s.status]
        || (s.status ? s.status.replace(/_/g, " ") : tr("Idle", "空闲"));
      const leave = (card) => {                       // fold away, then go; the list says so when it is empty
        if (card.classList.contains("leaving")) return;
        card.style.height = `${card.offsetHeight}px`;
        card.classList.add("leaving");
        requestAnimationFrame(() => { card.style.height = "0px"; });
        setTimeout(() => { card.remove(); drawEmpty(); }, 260);
      };
      const review = (ids) => {
        const before = ids.map((id) => [id, seen[id]]);
        for (const id of ids) markSeen(id);
        drawSessions();
        for (const id of ids) if (cards.get(id) && !tests[filter](items.find((s) => s.id === id) || {})) {
          leave(cards.get(id)); cards.delete(id);
        }
        drawTabs();
        toast(ids.length === 1 ? tr("Marked as reviewed", "已标为已查看")
          : tr(`${ids.length} marked as reviewed`, `已将 ${ids.length} 个标为已查看`), [tr("Undo", "撤销"), () => {
          for (const [id, at] of before) unmarkSeen(id, at);
          drawSessions();
          load().catch(() => {});
        }]);
      };
      const make = (s) => {
        const card = el("div", "act-card");
        card.tabIndex = 0;
        card.setAttribute("role", "button");
        card.dataset.id = s.id;
        const dot = el("span", "act-dot"), main = el("div", "act-main"), side = el("div", "act-side");
        const title = el("div", "act-title"), sub = el("div", "act-sub"), now = el("div", "act-now");
        const actions = el("div", "act-actions");
        main.append(title, sub, now);
        card.append(dot, main, side, actions);
        const go = () => openSession(s.id);
        card.addEventListener("click", (event) => { if (!event.target.closest("button")) go(); });
        card.addEventListener("keydown", (event) => {
          if (event.key === "Enter" && event.target === card) { event.preventDefault(); go(); }
        });
        return card;
      };
      const fill = (card, s) => {
        const [dot, main, side, actions] = card.children;
        const [title, sub, now] = main.children;
        const kind = s.busy ? "working" : failed(s) ? "failed" : unread(s) ? "unread" : "idle";
        if (card.dataset.kind !== kind) {
          card.dataset.kind = kind;
          dot.className = `act-dot ${kind}`;
          if (kind === "working") dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
          actions.replaceChildren();
          if (s.busy) {
            // a small round stop, there while the row is pointed at or reached by keyboard
            const stop = el("button", "icon act-stop");
            stop.type = "button";
            stop.title = tr("Stop", "停止");
            stop.setAttribute("aria-label", tr("Stop", "停止"));
            stop.append(icon("stop"));
            stop.addEventListener("click", guard(async () => {
              stop.disabled = true;
              stop.title = tr("Stopping…", "正在停止…");
              await api(`/api/sessions/${s.id}/interrupt`, {});
            }));
            actions.append(stop);
          } else if (kind !== "idle") {
            const done = el("button", "icon act-review");
            done.type = "button";
            done.title = tr("Mark reviewed", "标为已查看");
            done.setAttribute("aria-label", done.title);
            done.append(icon("check"));
            done.addEventListener("click", () => review([s.id]));
            actions.append(done);
          }
        }
        title.textContent = s.title || tr("(no title)", "（无标题）");
        // where, with what, and how far it has got: one quiet line
        const project = s.project === "No project" ? tr("Conversation", "对话") : s.project;
        const progress = s.busy ? [s.steps ? tr(`${s.steps} steps`, `${s.steps} 步`) : "",
          s.commands ? tr(`${s.commands} commands`, `${s.commands} 条命令`) : ""] : [];
        sub.textContent = [project, s.branch, modelLabel(s.model), ...progress].filter(Boolean).join(" · ");
        if (s.busy) {
          // what the conversation's own live line says: its latest step's description, kept while the model
          // thinks between steps; a command only when its step has none, as the conversation shows it
          const d = s.doing, raw = d?.kind === "command" && !d.label;
          now.className = "act-now" + (raw ? " cmd" : "");
          now.replaceChildren(...(raw ? [icon("prompt"), el("code", "", d.text)]
            : [el("span", "shimmer", d?.label || doingText(d))]));
          now.title = raw ? d.text : d?.label || "";
          card.dataset.since = String(s.since || s.updated);
          side.replaceChildren(el("span", "act-clock", clock(Number(card.dataset.since))));
        } else {
          now.className = "act-now" + (failed(s) ? " bad" : "");
          now.title = s.summary || "";
          now.textContent = failed(s) && s.summary ? `${statusText(s)}: ${s.summary}` : statusText(s);
          side.replaceChildren(el("span", "act-ago", ago(s.updated)));
        }
      };
      const empty = () => panelEmpty("activity", { running: tr("Nothing running", "没有运行中的会话"),
        failed: tr("Nothing failed", "没有失败的会话"), unread: tr("All caught up", "都看过了"),
        all: tr("No conversations", "没有会话") }[filter], {
        running: tr("Conversations that are working appear here, with what they are doing.",
          "正在运行的会话会显示在这里，以及它们此刻在做什么。"),
        all: "" }[filter] ?? tr("Reviewed ones leave this list; All still has them.",
        "标为已查看后会离开这个列表，“全部”里仍然能找到。"));
      const drawEmpty = () => {
        const none = !list.querySelector(".act-card:not(.leaving)"), shown = list.querySelector(".act-empty");
        if (none && !shown) { const e = empty(); e.classList.add("act-empty"); list.append(e); }
        if (!none && shown) shown.remove();
        all.hidden = !(filter === "failed" || filter === "unread") || none;
      };
      const drawTabs = () => {
        for (const tab of tabs.children) {
          const n = tab.dataset.filter === "all" ? 0 : items.filter(tests[tab.dataset.filter]).length;
          tab.classList.toggle("on", tab.dataset.filter === filter);
          tab.querySelector(".count").textContent = n ? String(n) : "";
        }
      };
      const load = async () => {
        const data = await request("tasks");
        if (!active(body)) return;
        items = data.items;
        // opened with nothing running, it shows what finished since it was looked at: what its badge counted
        if (first && !items.some((s) => s.busy) && items.some(unread)) filter = "unread";
        first = false;
        const shown = items.filter(tests[filter]);
        const ids = new Set(shown.map((s) => s.id));
        for (const [id, card] of cards) if (!ids.has(id)) { leave(card); cards.delete(id); }
        let at = null;                                  // in the order of the list, new ones in their place
        for (const s of shown) {
          let card = cards.get(s.id);
          if (!card) { card = make(s); cards.set(s.id, card); card.classList.add("entering"); }
          fill(card, s);
          const next = at ? at.nextElementSibling : list.firstElementChild;
          if (next !== card) list.insertBefore(card, next);
          at = card;
        }
        drawTabs();
        drawEmpty();
      };
      for (const [key, en, zh] of [["running", "Running", "运行中"], ["failed", "Failed", "失败"],
        ["unread", "Needs review", "待查看"], ["all", "All", "全部"]]) {
        const tab = el("button", "btn", tr(en, zh));
        tab.type = "button";
        tab.dataset.filter = key;
        tab.append(el("span", "count"));
        tab.addEventListener("click", () => {
          if (filter === key) return;
          filter = key;
          for (const card of cards.values()) card.remove();
          cards.clear();
          list.replaceChildren();
          load().catch(() => {});
        });
        tabs.append(tab);
      }
      all.addEventListener("click", () => review(items.filter(tests[filter]).map((s) => s.id)));
      await load();
      if (!active(body)) return;
      let tick = 0;
      const timer = setInterval(() => {
        if (!active(body)) { clearInterval(timer); return; }
        for (const card of cards.values()) {
          const clockNode = card.querySelector(".act-clock");
          if (clockNode) clockNode.textContent = clock(Number(card.dataset.since));
        }
        if (++tick % 3 === 0) load().catch(() => {});
      }, 1000);
    },
    async workspaces(body) {
      const data = await request("workspaces");
      if (!active(body)) return;
      const total = data.items.reduce((n, w) => n + w.bytes, 0);
      body.replaceChildren(card(tr("Space used", "已用空间"), tr(`${size(data.free)} free on this disk`,
        `磁盘剩余 ${size(data.free)}`), value(size(total))), el("h3", "", tr("Folders", "目录")));
      for (const w of data.items) {
        const owners = w.owners.map((o) => o.title || o.id);
        const files = `${w.files}${w.partial ? "+" : ""} ${tr(w.files === 1 ? "file" : "files", "个文件")}`;
        const row = card(owners.length ? owners.join(", ") : tr("Not used by a conversation", "未被会话使用"),
          `${short(w.path)} · ${files}`, value(size(w.bytes)));
        row.querySelector(".what span")?.classList.add("mono");
        const live = w.owners.filter((o) => !o.trash);
        if (live.length === 1) row.append(button(tr("Open", "打开"), () => openSession(live[0].id)));
        if (!w.owners.length) row.append(button(tr("Clean up…", "清理…"), async () => {
          const confirm = await askText(tr("Permanently remove workspace", "永久删除工作空间"), tr(`Type ${w.id} to `
            + "delete these files. This cannot be undone. Export anything important first.",
          `输入 ${w.id} 以删除这些文件。此操作无法撤销，请先导出重要内容。`));
          if (confirm) { await post("cleanup", { id: w.id, confirm }); await open("workspaces"); }
        }, "danger"));
        body.append(row);
      }
      if (!data.items.length) body.append(el("div", "card empty", tr("No workspaces yet.", "还没有工作空间。")));
      body.append(text(tr("A project folder is yours and is never cleaned up here. A workspace of a conversation in "
        + "the Trash stays until that conversation is deleted for good.", "项目目录属于你，这里不会清理。废纸篓中会话"
        + "的工作空间会保留，直到该会话被永久删除。")));
    },
    async usage(body) {
      let data = await request("usage");
      if (!active(body)) return;
      let period = "week";
      const billing = data.billing || {};
      let currency = billing.currency || (document.documentElement.lang === "zh-CN" ? "CNY" : "USD");
      let rate = Number(billing.usd_cny_rate) || 7.25;
      const fmtMoney = (usd) => {
        if (currency === "CNY") return cnyMoney(usd * rate);
        if (currency === "BOTH") return `${cnyMoney(usd * rate)} (${money(usd)})`;
        return money(usd);
      };
      // The page is about one service at a time: what a plan covered is not money spent with a key. It opens on the
      // service of the conversation in view (or the one a new conversation would use).
      // Rows that do not say their service (a server from before they did) are all shown: none can be told apart.
      const known = data.items.some((s) => s.service);
      const current = known ? (view.state || view.overview || {}).service || "" : "";
      const services = [...new Set([current, ...data.items.map((s) => s.service)].filter(Boolean))];
      let service = current, limitItems = [];
      const mine = (s) => !service || s.service === service;
      const onPlan = () => Boolean(service) && data.items.some((s) => s.service === service && s.plan);
      const PERIODS = [["week", tr("7 days", "7 天")], ["month", tr("This month", "本月")],
        ["year", tr("This year", "本年")]];
      const periods = seg(PERIODS, period, (v) => { period = v; draw(); });
      periods.setAttribute("role", "group");
      periods.setAttribute("aria-label", tr("Period", "时间范围"));
      const tokens = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M`
        : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);
      const since = (p, back = 0) => {
        const d = new Date();
        if (p === "year") d.setFullYear(d.getFullYear() - back, 0, 1);
        else if (p === "month") d.setMonth(d.getMonth() - back, 1);
        else d.setDate(d.getDate() - 7 * (back + 1));
        d.setHours(0, 0, 0, 0);
        return d.getTime() / 1000;
      };
      const result = el("div", "usage-result"), draw = () => {
        periods.querySelectorAll("button").forEach((b, i) => b.classList.toggle("on", PERIODS[i][0] === period));
        const from = since(period);
        const found = data.items.filter((s) => s.updated >= from && mine(s));
        const cost = found.reduce((n, s) => n + (s.cost || 0), 0);
        // the same stretch of the period before, so "up 30%" compares like with like
        let change = null;
        {
          const start = since(period, 1), stop = period === "week" ? from : start + (Date.now() / 1000 - from);
          const earlier = data.items.filter((s) => s.updated >= start && s.updated < stop && mine(s))
            .reduce((n, s) => n + (s.cost || 0), 0);
          if (earlier > 0) change = cost / earlier - 1;
        }

        const overview = el("div", "usage-overview"), head = el("div", "usage-head"), total = el("div", "usage-total");
        const whole = fmtMoney(cost), cents = /^[\$¥][\d,]+\.\d\d$/.test(whole) ? whole.slice(-3) : "";
        const figure = el("b", "", cents ? whole.slice(0, -3) : whole);
        if (cents) figure.append(el("small", "", cents));
        const caption = onPlan() ? { month: tr("Covered by your plan this month, at API prices",
          "本月由订阅承担（按 API 价格折算）"), week: tr("Covered by your plan in the last 7 days, at API prices",
          "最近 7 天由订阅承担（按 API 价格折算）"), year: tr("Covered by your plan this year, at API prices",
          "今年由订阅承担（按 API 价格折算）") }[period]
          : { month: tr("Spent this month", "本月花费"), week: tr("Spent in the last 7 days",
            "最近 7 天花费"), year: tr("Spent this year", "今年花费") }[period];
        total.append(el("span", "label", caption), figure);
        if (currency === "CNY") {
          total.append(el("span", "usage-subcost", tr(`≈ ${money(cost)} USD (rate ${rate})`,
            `约合 ${money(cost)} 美元（汇率 ${rate}）`)));
        } else if (currency === "USD" && cost > 0) {
          total.append(el("span", "usage-subcost", tr(`≈ ${cnyMoney(cost * rate)} CNY`,
            `约合 ${cnyMoney(cost * rate)} 人民币`)));
        }
        if (change !== null) {
          const was = { month: tr("the same days last month", "上月同期"), week: tr("the 7 days before",
            "前 7 天"), year: tr("the same days last year", "去年同期") }[period];
          const pct = `${Math.abs(Math.round(change * 100))}%`;
          total.append(el("span", "change", change >= 0
            ? tr(`↑ ${pct} on ${was}`, `较${was}上升 ${pct}`) : tr(`↓ ${pct} on ${was}`, `较${was}下降 ${pct}`)));
        }
        head.append(total, periods);
        overview.append(head);
        // nothing spent in the period: a sentence that says so, not an empty chart that looks broken
        overview.append(cost > 0 ? usageChart(found, period, fmtMoney)
          : el("div", "usage-empty", onPlan() ? tr("Nothing used on this plan in this period.",
            "这段时间没有使用该订阅。") : tr("Nothing spent in this period.", "这段时间没有花费。")));
        const totalIn = found.reduce((n, s) => n + (s.input || 0), 0);
        const totalCached = found.reduce((n, s) => n + (s.cached || 0), 0);
        const totalOut = found.reduce((n, s) => n + (s.output || 0), 0);
        const totalCalls = found.reduce((n, s) => n + (s.model_calls || s.calls || 0), 0);
        const cacheRate = totalIn > 0 ? `${Math.round(totalCached / totalIn * 100)}%` : "—";
        const figures = el("div", "usage-figures");
        const stat = (label, n) => { const box = el("div", "usage-stat");
          box.append(el("span", "", label), el("b", "", n)); return box; };
        figures.append(
          stat(tr("Conversations", "会话数"), found.length.toLocaleString()),
          stat(tr("Per conversation", "单会话均价"), found.length ? fmtMoney(cost / found.length) : "—"),
          stat(tr("Input tokens", "输入 Tokens"), tokens(totalIn)),
          stat(tr("Output tokens", "输出 Tokens"), tokens(totalOut)),
          stat(tr("Cached tokens", "缓存命中"), `${tokens(totalCached)} (${cacheRate})`),
          stat(tr("Total tokens", "总计 Tokens"), tokens(totalIn + totalOut)),
          stat(tr("Requests", "请求次数"), totalCalls.toLocaleString()),
          stat(tr("Est. RMB", "人民币估算"), cnyMoney(cost * rate)),
        );
        overview.append(figures);
        result.replaceChildren(overview);

        const models = new Map();
        for (const s of found) {
          const m = models.get(s.model) || { cost: 0, priced: false, count: 0, input: 0, cached: 0, output: 0, calls: 0 };
          m.cost += s.cost || 0; m.count += 1; m.priced = m.priced || s.cost_known !== false;
          m.input += s.input || 0; m.cached += s.cached || 0; m.output += s.output || 0;
          m.calls += s.model_calls || s.calls || 0;
          models.set(s.model, m);
        }
        if (!models.size) return;
        result.append(el("h3", "", tr("By model", "按模型统计")), modelRing(models, cost, fmtMoney));
        // Per-model detailed token & CNY breakdown table
        const table = el("table", "usage-table");
        const thead = el("thead");
        const hr = el("tr");
        for (const col of [tr("Model", "模型"), tr("Calls", "调用"), tr("Input", "输入"), tr("Cached", "缓存"),
          tr("Output", "输出"), tr("USD", "美元"), tr("CNY (¥)", "人民币")]) {
          hr.append(el("th", "", col));
        }
        thead.append(hr);
        const tbody = el("tbody");
        for (const [name, m] of [...models].sort((a, b) => (b[1].cost - a[1].cost) || (b[1].input - a[1].input))) {
          const trEl = el("tr");
          trEl.append(
            el("td", "raw", modelLabel(name) || tr("Unknown", "未知")),
            el("td", "", String(m.calls)),
            el("td", "", tokens(m.input)),
            el("td", "", tokens(m.cached)),
            el("td", "", tokens(m.output)),
            el("td", "", m.priced ? money(m.cost) : "—"),
            el("td", "", m.priced ? cnyMoney(m.cost * rate) : tr("Unpriced", "未定价")),
          );
          tbody.append(trEl);
        }
        table.append(thead, tbody);
        const tableWrap = el("div", "usage-table-wrap");
        tableWrap.append(table);
        result.append(tableWrap);
        if (found.some((s) => s.cost_known === false)) {
          result.append(text(tr("Some models have no known price, so the totals leave them out. You can add custom pricing below.",
            "部分模型没有已知价格，总计未包含它们。可在下方为任意模型配置自定义单价。")));
        }
      };
      // asked apart from the totals: a service may take seconds to answer, and the page should not wait for it
      const limitsBox = el("div", "usage-limits-slot");
      const drawLimits = () => {
        const shown = limitItems.filter((item) => !service || item.service === service);
        limitsBox.replaceChildren(...(shown.length ? [el("h3", "", tr("Plan limits", "订阅额度")),
          planLimits(shown, () => loadLimits(true))] : []));
      };
      const loadLimits = async (fresh) => {
        const found = await request("limits", fresh ? { fresh: 1 } : {}).catch(() => ({ items: [] }));
        if (!active(body)) return;
        limitItems = found.items;
        drawLimits();
      };
      loadLimits(false);
      const filter = el("label", "usage-filter");
      filter.append(el("span", "", tr("Service", "服务")), select([["", tr("All services", "全部服务")],
        ...services.map((name) => [name, name])], service, (value) => { service = value; drawLimits(); draw(); }));
      filter.hidden = !services.length;

      // Billing toolbar: currency toggle (CNY / USD / Both), editable USD->CNY rate, and CSV export.
      const billingBar = el("div", "usage-billing-bar");
      const curSel = select([
        ["CNY", tr("CNY (¥)", "人民币 (¥)")],
        ["USD", tr("USD ($)", "美元 ($)")],
        ["BOTH", tr("CNY + USD", "双币 (¥/$)")],
      ], currency, async (value) => {
        currency = value;
        draw();
        if (data.billing) {
          await post("usage-settings", { currency: value }).catch(() => {});
        }
      });
      curSel.setAttribute("aria-label", tr("Currency", "计费币种"));
      const rateBox = textBox(String(rate), "number", "7.25");
      rateBox.step = "0.01"; rateBox.min = "0.1"; rateBox.max = "100"; rateBox.className = "usage-rate-input";
      rateBox.setAttribute("aria-label", tr("USD to CNY rate", "美元兑人民币汇率"));
      const saveRate = button(tr("Save rate", "保存汇率"), async () => {
        const val = Number(rateBox.value);
        if (!Number.isFinite(val) || val < 0.1 || val > 100) {
          throw new Error(tr("Enter a valid rate (0.1–100).", "请输入有效汇率（0.1–100）。"));
        }
        rate = val;
        if (data.billing) {
          await post("usage-settings", { usd_cny_rate: rate });
          data = await request("usage");
        }
        draw();
        toast(tr(`Exchange rate saved: 1 USD = ${rate} CNY`, `汇率已保存：1 USD = ${rate} CNY`));
      });
      const exportCsv = button(tr("Export CSV", "导出账单 CSV"), () => {
        const from = since(period);
        const found = data.items.filter((s) => s.updated >= from && mine(s));
        const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
        const header = ["session_id", "title", "model", "service", "calls", "input_tokens", "cached_tokens",
          "output_tokens", "total_tokens", "cost_usd", "cost_cny", "updated"];
        const lines = [header.join(",")];
        for (const s of found) {
          const usd = Number(s.cost || 0);
          lines.push([
            s.id, s.title || "", s.model || "", s.service || "", s.model_calls || s.calls || 0,
            s.input || 0, s.cached || 0, s.output || 0, (s.input || 0) + (s.output || 0),
            usd.toFixed(6), (usd * rate).toFixed(4), new Date((s.updated || 0) * 1000).toISOString(),
          ].map(esc).join(","));
        }
        const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `freehand-usage-${period}-${new Date().toISOString().slice(0, 10)}.csv`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        toast(tr("Usage CSV exported", "用量账单 CSV 已导出"));
      });
      billingBar.append(
        el("span", "usage-bar-label", tr("Currency", "币种")), curSel,
        el("span", "usage-bar-label", tr("1 USD =", "1 美元 =")), rateBox, el("span", "usage-bar-label", "CNY"),
        saveRate, exportCsv,
      );

      // Custom model price editor (for unpriced domestic/private gateway models)
      const customWrap = el("div", "settings-block");
      const priceModel = textBox("", "text", "deepseek-v3 / qwen-max");
      const priceCur = select([["CNY", "CNY (¥ / 1M)"], ["USD", "USD ($ / 1M)"]], "CNY");
      const priceIn = textBox("", "number", "2.0"); priceIn.step = "0.01";
      const priceOut = textBox("", "number", "8.0"); priceOut.step = "0.01";
      const savePrice = button(tr("Save price", "保存单价"), async () => {
        const m = priceModel.value.trim();
        if (!m) throw new Error(tr("Enter a model ID.", "请填写模型 ID。"));
        await post("usage-settings", {
          model: m, price_currency: priceCur.value,
          input_per_m: Number(priceIn.value || 0), output_per_m: Number(priceOut.value || 0),
        });
        data = await request("usage");
        if (active(body)) { draw(); toast(tr("Custom model price saved", "模型自定义单价已保存")); }
      }, "ink");
      customWrap.append(
        card(tr("Model ID", "模型 ID"), tr("Exact model ID or base name.", "输入完整模型 ID 或基础名称。"), priceModel),
        card(tr("Unit", "计价单位"), "", priceCur),
        card(tr("Input / 1M tokens", "输入单价 / 百万 Tokens"), "", priceIn),
        card(tr("Output / 1M tokens", "输出单价 / 百万 Tokens"), "", priceOut),
        actions("", savePrice),
      );
      const customDisclosure = disclosure(tr("Custom model pricing (¥ / $ per 1M tokens)",
        "自定义模型单价（每百万 Tokens）"), customWrap);

      body.replaceChildren(filter, billingBar, limitsBox, result, customDisclosure,
        text(data.note, "lede fine-print"),
        text(tr("A conversation counts in the period it was last used in, whole; this is not an invoice. Not every "
          + "service reports its quota, and none is made up here.", "会话按最后使用时间整体计入；这不是账单。并非所有服务"
          + "都会报告额度，这里不会编造。"), "lede fine-print"));
      draw();
    },
    async trash(body) {
      const data = await request("trash");
      if (!active(body)) return;
      body.replaceChildren();
      for (const s of data.items) {
        const forget = button(tr("Delete…", "删除…"), async () => {
          if (!await danger(tr("Delete for good?", "永久删除？"), tr(`“${s.title || s.id}” and its history cannot `
            + "be brought back. The files it changed stay as they are.", `“${s.title || s.id}”及其记录将无法恢复。`
            + "它改动过的文件保持不变。"), tr("Delete", "删除"))) return;
          await post("purge", { id: s.id, confirm: s.id }); await open("trash");
        }, "danger");
        forget.title = tr("Delete permanently", "永久删除");
        body.append(card(s.title || s.id, s.cwd ? short(s.cwd) : tr("No project", "无项目"),
          button(tr("Restore", "恢复"), async () => {
            const done = await post("restore", { id: s.id }); await loadOverview(); await openSession(done.id);
          }), forget));
      }
      if (!data.items.length) body.append(el("div", "card empty", tr("Trash is empty.", "废纸篓是空的。")));
      body.append(text(tr("Restoring brings back the history, attachments and snapshots. Deleting for good does not "
        + "touch the files a conversation changed.", "恢复会带回记录、附件与快照。永久删除不会改动会话改过的文件。")));
    },
    async compaction(body) {
      const data = await request("advanced");
      if (!active(body)) return;
      const sid = view.session;
      let defaults = data.values.compaction || {};
      let scope = sid ? "current" : "defaults";
      const draw = () => {
        const current = scope === "current";
        const saved = current ? view.state.compaction || {} : defaults;
        let enabled = Boolean(saved.enabled);
        const threshold = textBox(saved.threshold_tokens ?? "", "number", tr("Auto", "自动"));
        const reserve = textBox(saved.reserve_tokens ?? 16384, "number");
        const recent = textBox(saved.keep_recent_tokens ?? 20000, "number");
        threshold.min = "1";
        reserve.min = recent.min = "0";
        threshold.setAttribute("aria-label", tr("Start at (tokens)", "触发阈值（tokens）"));
        reserve.setAttribute("aria-label", tr("Headroom (tokens)", "预留空间（tokens）"));
        recent.setAttribute("aria-label", tr("Keep recent (tokens)", "保留最近（tokens）"));
        const overrides = field(tr("Per-model overrides (JSON)", "按模型覆盖（JSON）"),
          saved.model_overrides ? JSON.stringify(saved.model_overrides, null, 2) : "", "textarea");
        overrides.input.placeholder = '{ "model-name": { "threshold_tokens": 150000 } }';
        const tuning = el("div", "settings-block");
        tuning.append(el("h3", "", tr("When to summarize", "何时压缩")),
          card(tr("Start at", "触发阈值"), tr("Tokens in context. Empty: the window, less the headroom",
            "上下文中的 tokens。留空：窗口减去预留空间"), unit(threshold, "tokens")),
          card(tr("Headroom", "预留空间"), tr("Kept free for the model's reply", "为模型回复预留"),
            unit(reserve, "tokens")),
          card(tr("Keep recent", "保留最近"), tr("The newest messages, kept word for word", "最新消息原样保留"),
            unit(recent, "tokens")),
          disclosure(tr("Per-model overrides", "按模型覆盖"), overrides.wrap));
        tuning.hidden = !enabled;
        const target = select([["defaults", tr("New conversations", "新会话")],
          ...(sid ? [["current", tr("This conversation and new ones", "当前会话及新会话")]] : [])], scope,
        (v) => { scope = v; draw(); });
        target.setAttribute("aria-label", tr("Apply to", "应用于"));
        const save = button(tr("Save", "保存"), async () => {
          const next = { enabled, threshold_tokens: threshold.value.trim() ? Number(threshold.value) : null,
            reserve_tokens: Number(reserve.value), keep_recent_tokens: Number(recent.value) };
          if (overrides.input.value.trim()) next.model_overrides = JSON.parse(overrides.input.value);
          if (current) {
            const result = await api(`/api/sessions/${sid}/config`, { key: "compaction", value: next });
            if (view.session === sid) setState(result.state);
            toast(result.state.busy ? tr("Applies after the current turn", "将在当前轮次结束后生效")
              : tr("Context settings saved", "上下文设置已保存"));
          } else {
            await post("advanced", { values: { compaction: next } });
            defaults = next;
            toast(tr("Defaults saved for new conversations", "已保存新会话默认值"));
          }
        }, "ink");
        body.replaceChildren(
          card(tr("Summarize automatically", "自动压缩"), tr("Off: the model manages its own context. On: older "
            + "messages are summarized once the context fills up, and the original is archived.", "关闭：模型自主管理"
            + "上下文。开启：上下文将满时总结较早消息，并归档原文。"), toggle(enabled, (on) => {
            enabled = on; tuning.hidden = !on;
          }, tr("Summarize automatically", "自动压缩"))),
          ...(sid ? [card(tr("Apply to", "应用于"), "", target)] : []),
          tuning,
          actions("", save),
          text(tr("A summary loses detail and costs tokens of its own. A start above the window, less the headroom, "
            + "is capped there.", "摘要会丢失细节，并产生额外用量。超过“窗口减预留”的阈值会被截到该值。")));
      };
      draw();
    },
    // Models, as a newcomer meets it: what new conversations will use and whether it works, the connections as
    // rows that open in place (model from a list, effort from three steps, the key pasted where it is missing),
    // and adding one as two steps: pick a service, then sign in or paste its key. Everything else about a
    // connection (protocol, endpoint, gateway, limits) is under its Advanced settings, the full editor.
    async models(body, sid, options = {}) {
      if (modelsView.advanced === "active") {
        modelsView.advanced = (await request("connections")).active;
        if (!active(body)) return;
      }
      if (modelsView.advanced) {
        const back = button(tr("Back to Models", "返回模型"), () => {
          modelsView.advanced = null; panels.models(body, sid, options);
        }, "quiet-btn back-link");
        back.prepend(icon("back"));
        const inner = el("div", "workbench");
        inner.dataset.section = "models";
        body.replaceChildren(back, inner);
        await panels.connections(inner, sid, { ...options, connectionId: modelsView.advanced,
          selected: (id) => { modelsView.advanced = id; options.selected?.(id); } });
        return;
      }
      let data = await request("connections");
      if (!active(body)) return;
      body.classList.add("models-simple");
      const mainland = { deepseek: "DeepSeek", "qwen-cn": "通义千问 · 百炼", "kimi-cn": "月之暗面 · Kimi",
        zhipu: "智谱 · GLM", "minimax-cn": "MiniMax 国内版", siliconflow: "硅基流动",
        volcengine: "火山方舟 · 豆包", hunyuan: "腾讯混元", qianfan: "百度千帆 · 文心",
        stepfun: "阶跃星辰 · StepFun", yi: "零一万物 · Yi", baichuan: "百川智能",
        spark: "讯飞星火", modelscope: "魔搭社区 · ModelScope" };
      const common = ["custom", "chatgpt", "ollama", "lmstudio"];
      const first = [...common, ...Object.keys(mainland)];
      const ordered = [...first.map((id) => data.presets.find((p) => p.id === id)).filter(Boolean),
        ...data.presets.filter((p) => !first.includes(p.id))];
      const serviceName = (p) => tr(p.name, mainland[p.id]);
      const testPanel = (getTarget, saved = false, onVision = null) => {
        const note = tr("Each test calls this model once (latency runs 3 probes) and may incur charges. Vision uses a generated color chart.",
          "连接与识图各调用一次模型（延迟测试采样 3 次），可能计费。识图测试只发送随机生成的色块图。");
        const result = el("span", "probe-result");
        result.setAttribute("role", "status");
        const applySlot = el("span", "probe-apply");
        let revision = 0;
        const reset = () => { revision++; result.textContent = ""; applySlot.replaceChildren(); };
        const run = async (kind) => {
          const version = ++revision, target = getTarget();
          applySlot.replaceChildren();
          const show = (message, tone = "") => {
            if (version !== revision || !result.isConnected) return;
            result.textContent = message;
            result.dataset.tone = tone;
          };
          if (!saved && (!target.api_base || !target.model)) {
            show(tr("Enter an address and model ID.", "请先填写地址并选择模型。"), "warn");
            return;
          }
          for (const node of [connect, latency, vision]) node.disabled = true;
          show(kind === "vision" ? tr("Checking image recognition…", "正在验证色块顺序…")
            : kind === "latency" ? tr("Measuring latency (3 probes)…", "正在测试首字与往返延迟（3 次）…")
              : tr("Waiting for a reply…", "正在等待模型回复…"));
          try {
            const r = await post("connection-probe", { ...target, kind });
            if (r.error_status) {
              const code = r.error_status;
              const reason = [401, 403].includes(code) ? tr("Check the key and permissions.", "请检查密钥与权限。")
                : code === 429 ? tr("Check quota and rate limits.", "请检查额度或稍后重试。")
                  : tr("Check address, model and input support.", "请检查地址、模型和输入类型。");
              show("HTTP " + code + " · " + reason, "warn");
            } else if (kind === "latency") {
              show(tr(`Latency · TTFT ${r.ttft_ms} ms · avg ${r.avg_ms} ms (${r.min_ms}–${r.max_ms} ms)`,
                `延迟测试通过 · 首字 ${r.ttft_ms} ms · 平均 ${r.avg_ms} ms（${r.min_ms}–${r.max_ms} ms）`), "ok");
            } else {
              const verdict = !r.passed ? tr("Image order mismatch. Try again.", "色块顺序不符，未确认识图能力，可重试。")
                : kind === "vision" ? tr("Vision verified", "识图验证通过") : tr("Connected", "连接成功");
              show(verdict + " · " + tr("Round trip ", "往返耗时 ") + r.latency_ms + " ms",
                r.passed ? "ok" : "warn");
              if (kind === "vision" && onVision && version === revision && applySlot.isConnected) {
                const applyBtn = button(r.passed ? tr("Enable image input", "设为支持识图")
                  : tr("Set text-only", "设为仅文本"), async () => {
                  await onVision(Boolean(r.passed));
                  applySlot.replaceChildren();
                });
                applySlot.replaceChildren(applyBtn);
              }
            }
          } catch (error) {
            show(discoveryMessage(error), "warn");
          } finally {
            for (const node of [connect, latency, vision]) node.disabled = false;
          }
        };
        const connect = button(tr("Test connection", "测试连接"), () => run("text"));
        const latency = button(tr("Test latency", "测试延迟"), () => run("latency"));
        const vision = button(tr("Test vision", "测试识图"), () => run("vision"));
        const buttons = el("div", "wb-row");
        buttons.append(connect, latency, vision, applySlot);
        const panel = card(tr("Model test", "模型测试"), note, buttons, result);
        panel.classList.add("probe-card");
        if (saved) panel.classList.add("conn-sub");
        return { panel, reset };
      };
      // the service a connection is to; none for a gateway, which routes each model where its name says, whatever
      // the endpoint left beside it
      const serviceOf = (p) => p.config.gateway ? null : data.presets.find((x) => x.name === p.name)
        || data.presets.find((x) => x.id !== "custom" && (x.config.api_base || "") === (p.config.api_base || "")
          && x.config.provider === p.config.provider
          && (x.config.auth === "chatgpt") === (p.config.auth === "chatgpt"));
      const mark = (p) => {
        const initial = ((p.name || "?").trim() || "?").slice(0, 1).toUpperCase(), service = serviceOf(p);
        if (p.config.gateway) return brandTile([], initial);
        return service ? serviceTile(service.id, initial) : brandTile([p.config.model || p.default_model], initial);
      };
      // a model as people say it (Claude Opus 5.5), with the gateway's word for where it comes from (acme);
      // the exact ID stays in the tooltip and in what is saved
      const modelOf = (p) => p.config.model || p.default_model || "";
      const nameOf = (id) => id ? [modelLabel(id), modelSource(id)].filter(Boolean).join(" · ") : "";
      const signs = (p) => p.config.provider === "copilot" || p.config.auth === "chatgpt"
        || (serviceOf(p)?.id === "chatgpt");
      const state = (p) => p.credential?.ready ? ["ok", tr("Ready", "可以使用")]
        : signs(p) || p.config.auth === "google" ? ["warn", tr("Needs you to sign in", "需要登录")]
          : ["warn", tr("Needs an API key", "需要 API 密钥")];
      const save = async (p, change, key = null) => {
        await post("connection", { id: p.id, name: p.name, config: { ...p.config, ...change }, key });
        await loadOverview();
        if (!view.session) { view.models = null; drawModel(); }
        data = await request("connections");
        if (active(body)) draw();
      };
      const draw = () => {
        const current = data.items.find((p) => p.id === data.active);
        if (modelsView.open === undefined) {
          const first = current?.credential?.ready ? null : (current || null);
          modelsView.open = first ? first.id : null;
          if (!data.items.some((p) => p.credential?.ready)) modelsView.adding = modelsView.adding || "pick";
        }
        const nodes = [];
        // what new conversations use, and whether it works yet
        const hero = el("div", "models-hero");
        if (current) {
          const [tone, said] = state(current);
          const words = el("div", "what");
          const id = modelOf(current);
          const title = el("b", "raw", id ? current.config.model_catalog?.[id]?.name || modelLabel(id) : current.name);
          title.title = id;
          words.append(el("span", "eyebrow", tr("New conversations use", "新会话将使用")), title,
            el("span", `status ${tone}`, [current.name, modelSource(id), said].filter(Boolean).join(" · ")));
          // the model's brand in the large tile: what new conversations use is a model, not a route
          const tile = brandTile([id], ((current.name || "?").trim() || "?").slice(0, 1).toUpperCase());
          tile.classList.add("large");
          hero.append(tile, words);
        } else {
          hero.append(el("div", "what", tr("No model is set up yet. Pick a service below to start.",
            "还没有可用的模型。在下面选择一个服务开始。")));
        }
        nodes.push(hero);
        if (modelsView.adding) nodes.push(...adding());
        else {
          const add = button(tr("Add connection", "添加连接"), () => {
            modelsView.transfer = null; modelsView.adding = "pick"; draw();
          }, "quiet-btn");
          add.prepend(icon("plus"));
          const exportBtn = button(tr("Export", "导出配置"), () => {
            modelsView.transfer = modelsView.transfer === "export" ? null : "export"; draw();
          }, "quiet-btn");
          const importBtn = button(tr("Import", "导入配置"), () => {
            modelsView.transfer = modelsView.transfer === "import" ? null : "import"; draw();
          }, "quiet-btn");
          nodes.push(heading(tr("Your connections", "你的连接"), importBtn, exportBtn, add));
          if (modelsView.transfer === "export") {
            let includeKeys = false;
            const sheet = el("div", "settings-block transfer-sheet");
            const downloadJson = button(tr("Download JSON", "下载 JSON 文件"), async () => {
              const bundle = await post("connections-export", { include_keys: includeKeys });
              const text = JSON.stringify(bundle, null, 2);
              const blob = new Blob([text], { type: "application/json;charset=utf-8" });
              const url = URL.createObjectURL(blob);
              const link = document.createElement("a");
              link.href = url;
              link.download = `freehand-models-${new Date().toISOString().slice(0, 10)}.json`;
              link.click();
              setTimeout(() => URL.revokeObjectURL(url), 1000);
              toast(tr(`Exported ${bundle.connections.length} connections`,
                `已导出 ${bundle.connections.length} 个模型连接`));
            }, "ink");
            const copyJson = button(tr("Copy JSON", "复制 JSON"), async () => {
              const bundle = await post("connections-export", { include_keys: includeKeys });
              await navigator.clipboard.writeText(JSON.stringify(bundle, null, 2));
              toast(tr("Configuration copied", "模型配置已复制到剪贴板"));
            });
            sheet.append(
              el("h3", "", tr("Export model connections", "导出模型配置")),
              card(tr("Include saved API keys", "包含已保存的 API 密钥"),
                tr("Off by default for safe sharing. Only turn on for private backup.",
                  "默认关闭以便安全分享；仅在个人迁移备份时开启，请妥善保管导出文件。"),
                toggle(false, (on) => { includeKeys = on; }, tr("Include saved API keys", "包含已保存的 API 密钥"))),
              actions("", button(tr("Close", "关闭"), () => { modelsView.transfer = null; draw(); }, "quiet-btn"),
                copyJson, downloadJson),
            );
            nodes.push(sheet);
          } else if (modelsView.transfer === "import") {
            let conflict = "rename", importKeys = true, parsedBundle = null;
            const sheet = el("div", "settings-block transfer-sheet");
            const box = field(tr("Configuration JSON", "配置 JSON"), "", "textarea");
            box.input.rows = 8;
            box.input.placeholder = '{"format": "freehand-connections", "version": 1, "connections": [...]}';
            const summary = el("span", "connection-check-status");
            const fileInput = el("input");
            fileInput.type = "file"; fileInput.accept = ".json,application/json"; fileInput.hidden = true;
            const inspect = () => {
              const raw = box.input.value.trim();
              if (!raw) { parsedBundle = null; summary.textContent = ""; return; }
              try {
                const obj = JSON.parse(raw);
                const list = Array.isArray(obj) ? obj : Array.isArray(obj?.connections) ? obj.connections
                  : obj?.connections && typeof obj.connections === "object" ? Object.values(obj.connections)
                    : obj?.config && obj?.name ? [obj] : null;
                if (!list || !list.length) throw new Error();
                parsedBundle = obj;
                const withKeys = list.filter((c) => Boolean(c?.api_key)).length;
                summary.textContent = tr(`Detected ${list.length} connection(s)`
                  + (withKeys ? ` (${withKeys} with API keys)` : ""),
                `已识别 ${list.length} 个连接` + (withKeys ? `（含 ${withKeys} 个密钥）` : ""));
              } catch {
                parsedBundle = null;
                summary.textContent = tr("Invalid JSON configuration.", "JSON 格式无效，请检查内容。");
              }
            };
            box.input.addEventListener("input", inspect);
            fileInput.addEventListener("change", guard(async () => {
              const f = fileInput.files[0]; if (!f) return;
              if (f.size > 2_000_000) throw new Error(tr("File is too large.", "文件过大（上限 2 MB）。"));
              box.input.value = await f.text();
              fileInput.value = "";
              inspect();
            }));
            const conflictSel = select([
              ["rename", tr("Rename duplicates", "重命名保留双方")],
              ["overwrite", tr("Overwrite same name", "覆盖同名连接")],
              ["skip", tr("Skip same name", "跳过同名连接")],
            ], conflict, (v) => { conflict = v; });
            const doImport = button(tr("Import connections", "开始导入"), async () => {
              inspect();
              if (!parsedBundle) throw new Error(tr("Select or paste a valid JSON configuration first.",
                "请先选择或粘贴有效的 JSON 配置文件。"));
              const r = await post("connections-import", {
                bundle: parsedBundle, conflict, import_keys: importKeys,
              });
              await loadOverview();
              if (!view.session) { view.models = null; drawModel(); }
              data = await request("connections");
              modelsView.transfer = null;
              if (active(body)) draw();
              toast(tr(`Imported ${r.imported}, updated ${r.updated}, skipped ${r.skipped}`,
                `导入完成：新增 ${r.imported} 个，更新 ${r.updated} 个，跳过 ${r.skipped} 个`));
            }, "ink");
            sheet.append(
              el("h3", "", tr("Import model connections", "导入模型配置")),
              card(tr("From file", "从文件导入"), tr("Choose a previously exported Freehand JSON file.",
                "选择之前导出的 Freehand 模型配置 JSON 文件。"),
                button(tr("Choose JSON file…", "选择 JSON 文件…"), () => fileInput.click())),
              box.wrap,
              card(tr("Conflict handling", "同名连接处理"), "", conflictSel),
              card(tr("Import embedded API keys", "导入内置 API 密钥"),
                tr("Only applies if the file was exported with API keys.", "仅当导入文件包含密钥时生效。"),
                toggle(true, (on) => { importKeys = on; }, tr("Import embedded API keys", "导入内置 API 密钥"))),
              actions(summary, button(tr("Cancel", "取消"), () => { modelsView.transfer = null; draw(); }, "quiet-btn"),
                doImport),
              fileInput,
            );
            nodes.push(sheet);
          }
          for (const p of data.items) nodes.push(...row(p, p.id === data.active));
          nodes.push(...sceneProfilesSection());
        }
        body.replaceChildren(...nodes);
      };
      const sceneProfilesSection = () => {
        const sp = data.scene_profiles || { items: [], active: "", templates: [] };
        const out = [];
        out.push(heading(tr("Scene profiles", "场景配置档"),
          button(tr("Templates", "场景模板"), () => {
            modelsView.sceneTpl = !modelsView.sceneTpl;
            modelsView.editProfile = null;
            draw();
          }),
          button(tr("New profile", "新建配置档"), () => {
            modelsView.sceneTpl = false;
            modelsView.editProfile = {
              id: "", name: "", tag: "custom", description: "",
              connection_id: data.active || data.items[0]?.id || "", model: "",
              reasoning_effort: "", fallback_connection_id: "",
            };
            draw();
          }, "ink")));
        if (modelsView.sceneTpl) {
          const grid = el("div", "preset-grid");
          for (const tpl of sp.templates || []) {
            const c = el("div", "card preset-card");
            const w = el("div", "what");
            w.append(el("b", "", tr(tpl.name, tpl.name_zh)),
              el("span", "", tr(tpl.description, tpl.description_zh)));
            c.append(w, button(tr("Create", "套用"), () => {
              modelsView.sceneTpl = false;
              modelsView.editProfile = {
                id: "", name: tr(tpl.name, tpl.name_zh), tag: tpl.tag,
                description: tr(tpl.description, tpl.description_zh),
                connection_id: data.active || data.items[0]?.id || "", model: "",
                reasoning_effort: tpl.reasoning_effort || "", fallback_connection_id: "",
              };
              draw();
            }));
            grid.append(c);
          }
          const box = el("div", "settings-block transfer-sheet");
          box.append(heading(tr("Scene templates", "场景配置档模板"),
            button(tr("Close", "关闭"), () => { modelsView.sceneTpl = false; draw(); }, "quiet-btn")), grid);
          out.push(box);
        }
        if (modelsView.editProfile) {
          const ep = modelsView.editProfile;
          const form = el("div", "settings-block transfer-sheet");
          const pName = textBox(ep.name, "text", tr("e.g. Daily Economy", "如：省钱日常"));
          const pDesc = textBox(ep.description || "", "text", tr("Short note", "用途说明"));
          const connSel = select(data.items.map((c) => [c.id, c.name]), ep.connection_id || data.active || "");
          const pModel = textBox(ep.model || "", "text",
            tr("Optional model ID override", "可选：覆盖模型 ID（留空用连接默认）"));
          const pEffort = select([["", tr("Default", "默认")], ["low", tr("Low", "低")],
            ["medium", tr("Medium", "中")], ["high", tr("High", "高")]], ep.reasoning_effort || "");
          const fbSel = select([["", tr("None", "无备用容灾")], ...data.items.map((c) => [c.id, c.name])],
            ep.fallback_connection_id || "");
          form.append(
            heading(ep.id ? tr("Edit scene profile", "编辑场景配置档") : tr("New scene profile", "新建场景配置档"),
              button(tr("Close", "关闭"), () => { modelsView.editProfile = null; draw(); }, "quiet-btn")),
            card(tr("Name", "名称"), "", pName),
            card(tr("Description", "说明"), "", pDesc),
            card(tr("Primary connection", "主连接"), "", connSel),
            card(tr("Model override", "指定模型"), "", pModel),
            card(tr("Reasoning effort", "思考强度"), "", pEffort),
            card(tr("Fallback connection", "备用容灾连接"),
              tr("Optional backup when primary hits 429/5xx or timeout.", "主连接遇到 429/5xx 或超时时自动切换。"), fbSel),
            actions("", button(tr("Cancel", "取消"), () => { modelsView.editProfile = null; draw(); }),
              button(tr("Save profile", "保存配置档"), async () => {
                await post("scene-profile", {
                  operation: "save", id: ep.id, name: pName.value, tag: ep.tag || "custom",
                  description: pDesc.value, connection_id: connSel.value, model: pModel.value,
                  reasoning_effort: pEffort.value,
                  fallback_connection_id: fbSel.value === connSel.value ? "" : fbSel.value,
                });
                modelsView.editProfile = null;
                data = await request("connections");
                if (active(body)) draw();
                toast(tr("Scene profile saved", "场景配置档已保存"));
              }, "ink")),
          );
          out.push(form);
        }
        if (!sp.items.length) {
          out.push(el("div", "card empty", tr(
            "Bind connections + models + fallbacks into 1-click scene profiles (e.g. Daily Economy, Deep Refactor).",
            "将连接、模型与备用容灾绑定为一键场景档（如省钱日常、深度重构、看图调试、纯离线本地）。")));
        } else {
          for (const item of sp.items) {
            const isCur = sp.active === item.id;
            const detail = [item.connection_name, item.model,
              item.reasoning_effort ? `${tr("effort", "强度")}:${item.reasoning_effort}` : "",
              item.fallback_name ? `${tr("fallback", "容灾")}→${item.fallback_name}` : ""]
              .filter(Boolean).join(" · ");
            const controls = [];
            if (isCur) {
              const badge = el("span", "mcp-badge http", tr("Active", "当前"));
              controls.push(badge);
            }
            controls.push(button(tr("Switch", "切换"), async () => {
              const res = await post("scene-profile", { operation: "apply", id: item.id });
              await loadOverview();
              if (!view.session) { view.models = null; drawModel(); }
              data = await request("connections");
              if (active(body)) draw();
              toast(tr(`Switched to ${res.applied} (${res.model})`, `已切换场景档：${res.applied}（${res.model}）`));
            }, isCur ? "" : "ink"));
            controls.push(button(tr("Edit", "编辑"), () => {
              modelsView.sceneTpl = false;
              modelsView.editProfile = { ...item };
              draw();
            }));
            controls.push(button(tr("Remove…", "移除…"), async () => {
              await post("scene-profile", { operation: "delete", id: item.id });
              data = await request("connections");
              if (active(body)) draw();
              toast(tr("Scene profile removed", "已移除场景配置档"));
            }, "danger"));
            out.push(card(item.name, detail || item.description, ...controls));
          }
        }
        return out;
      };
      const row = (p, isDefault) => {
        const open = modelsView.open === p.id;
        const line = el("div", "card svc model-conn");
        line.dataset.connection = p.id;
        line.tabIndex = 0;
        line.setAttribute("role", "button");
        line.setAttribute("aria-expanded", String(open));
        const [tone, said] = state(p), what = el("div", "what"), sub = el("span", "svc-line");
        what.append(el("b", "raw", p.name));
        const shown = el("span", "svc-detail", nameOf(modelOf(p)));
        shown.title = modelOf(p);
        sub.append(shown, el("span", `state ${tone}`, said));
        what.append(sub);
        line.append(mark(p), what);
        if (isDefault) {
          const badge = el("span", "svc-default");
          badge.append(icon("check"), el("span", "", tr("Default", "默认")));
          badge.title = tr("New conversations use this connection", "新会话使用这个连接");
          line.append(badge);
        } else {
          const use = button(tr("Make default", "设为默认"), async () => {
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            data = await request("connections");
            if (active(body)) draw();
            toast(tr(`New conversations will use ${p.name}`, `新会话将使用 ${p.name}`));
          });
          use.classList.add("reveal");
          line.append(use);
        }
        const chevron = icon("down");
        chevron.classList.add("chevron");
        line.append(chevron);
        const toggleOpen = (event) => {
          if (event.target.closest("button")) return;
          modelsView.open = open ? null : p.id; modelsView.replacing = false; draw();
        };
        line.addEventListener("click", toggleOpen);
        line.addEventListener("keydown", (event) => {
          if (event.target === line && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault(); toggleOpen(event);
          }
        });
        if (!open) return [line];
        line.classList.add("open");
        return [line, ...details(p, isDefault)];
      };
      const details = (p, isDefault) => {
        const rows = [];
        const sub = (title, detail, ...controls) => { const c = card(title, detail, ...controls);
          c.classList.add("conn-sub"); return c; };
        // the key first when it is missing: nothing else works without it
        const keyRow = () => {
          if (p.config.auth === "none") return sub(tr("Key", "密钥"), tr("Not needed for this service.", "这个服务不需要密钥。"));
          if (p.config.provider === "copilot") {
            return sub("GitHub Copilot", p.credential?.ready
              ? tr("Signed in with your Copilot subscription.", "已用你的 Copilot 订阅登录。")
              : tr("Requires the optional official SDK; uses your Copilot subscription.",
                "需要安装可选的官方 SDK；使用你的 Copilot 订阅。"),
            button(tr("Sign in with GitHub", "使用 GitHub 登录"), () => signIn(() => request("connections")
              .then((d) => { data = d; if (active(body)) draw(); }), "copilot"), "ink"));
          }
          if (signs(p)) {
            if (p.credential?.ready) return sub(tr("ChatGPT", "ChatGPT"), tr("Signed in with your ChatGPT plan.",
              "已用你的 ChatGPT 订阅登录。"));
            return sub(tr("ChatGPT", "ChatGPT"), tr("Sign in with your ChatGPT plan to use it.",
              "用你的 ChatGPT 订阅登录后即可使用。"), button(tr("Sign in with ChatGPT", "使用 ChatGPT 登录"),
              () => signIn(() => request("connections").then((d) => { data = d; if (active(body)) draw(); })), "ink"));
          }
          // Vertex AI: Google's own tools keep the sign-in; there is no key to paste here
          if (p.config.auth === "google") return sub(tr("Google Cloud sign-in", "Google Cloud 登录"),
            p.credential?.ready ? tr("Found on this computer.", "已在本机找到。")
              : tr("Run `gcloud auth application-default login`, and install freehand-ai[vertex].",
                "请运行 `gcloud auth application-default login`，并安装 freehand-ai[vertex]。"));
          const box = textBox("", "password", tr("Paste your API key", "粘贴 API 密钥"));
          box.autocomplete = "new-password";
          box.setAttribute("aria-label", "API key");
          const keep = button(tr("Save key", "保存密钥"), async () => {
            if (!box.value.trim()) { box.focus(); return; }
            await save(p, {}, box.value.trim());
            toast(tr("Key saved", "密钥已保存"));
          }, "ink");
          const where = { environment: tr("From your environment.", "来自环境变量。"),
            saved: tr("Saved on this computer.", "已保存在本机。") }[p.credential?.source];
          if (where && !modelsView.replacing) {
            const change = button(tr("Replace", "更换"), () => { modelsView.replacing = true; draw(); });
            return sub(tr("API key", "API 密钥"), where, change);
          }
          const r = sub(tr("API key", "API 密钥"), where || tr("Paste the key from your account with this service.",
            "粘贴你在这个服务上的账户密钥。"), box, keep);
          r.classList.add("key-entry");
          box.addEventListener("keydown", (event) => { if (event.key === "Enter") keep.click(); });
          if (!where) setTimeout(() => box.isConnected && box.focus());
          return r;
        };
        let editingKey = false;
        const keyCard = keyRow();
        keyCard.addEventListener("input", () => { editingKey = true; checkCard.updateCheck(); });
        rows.push(keyCard);
        // the model, from what the service lists; any other ID can still be typed
        const currentModel = p.config.model || "";
        let listed = connectionChecks.get(p.id)?.models;
        const picker = select([], "");
        picker.setAttribute("aria-label", tr("Model", "模型"));
        const fillPicker = () => {
          const names = [...new Set([currentModel, ...(p.models || listed || [])].filter(Boolean))];
          picker.replaceChildren();
          const option = (value, label) => { const o = el("option", "", label); o.value = value; o.title = value;
            picker.append(o); };
          const fallback = p.default_model ? nameOf(p.default_model) : "";
          option("", fallback ? tr(`Service default (${fallback})`, `服务默认（${fallback}）`)
            : tr("Service default", "服务默认"));
          names.forEach((n) => option(n, p.config.model_catalog?.[n]?.name || nameOf(n)));
          option("\u0000other", tr("Other model…", "其他模型…"));
          picker.value = currentModel;
        };
        fillPicker();
        const custom = textBox(currentModel, "text", tr("Model ID", "模型 ID"));
        custom.setAttribute("aria-label", tr("Model ID", "模型 ID"));
        custom.hidden = true;
        const choose = async (model) => {
          await save(p, { model });
          if (model && modelsView.pendingDefault === p.id) {
            modelsView.pendingDefault = null;
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            if (!view.session) { view.models = null; drawModel(); }
            data = await request("connections");
            if (active(body)) draw();
            toast(tr(`New conversations will use ${modelLabel(model)}; another can be chosen here`,
              `新会话将使用 ${modelLabel(model)}，可在这里更换`));
          } else toast(tr("Model saved", "模型已保存"));
        };
        picker.addEventListener("change", guard(async () => {
          if (picker.value === "\u0000other") { custom.hidden = false; custom.focus(); return; }
          await choose(picker.value || null);
        }));
        custom.addEventListener("change", guard(async () => {
          if (custom.value.trim() === currentModel) return;
          await choose(custom.value.trim() || null);
        }));
        const modelCard = sub(tr("Model", "模型"), "", picker, custom);
        const modelDetail = el("span");
        modelCard.querySelector(".what").append(modelDetail);
        rows.push(modelCard);
        const imageModel = currentModel || p.default_model;
        if (imageModel) {
          const setting = p.config.model_options?.[imageModel]?.image_input;
          const imageInput = imageInputPicker(setting, guard(async (value) => {
            try {
              imageInput.disabled = true;
              await save(p, { model_options: setImageInput(p.config, imageModel, value) });
              toast(tr("Image setting saved", "识图设置已保存"));
            } catch (error) {
              imageInput.value = typeof setting === "boolean" ? String(setting) : "";
              throw error;
            } finally { imageInput.disabled = false; }
          }));
          rows.push(sub(tr("Image input", "图片输入"), imageInputDetail(p.config.model_catalog?.[imageModel]?.image_input),
            imageInput));
          if (!p.config.gateway && !signs(p) && p.config.auth !== "google" && p.credential?.ready) {
            rows.push(testPanel(() => ({ id: p.id }), true, async (supported) => {
              const val = supported ? "true" : "false";
              imageInput.value = val;
              await save(p, { model_options: setImageInput(p.config, imageModel, val) });
              toast(tr("Image setting saved", "识图设置已保存"));
            }).panel);
          }
        }
        // Models: the list this connection's pickers offer. Saved names and names the last check found are shown
        // (plus names typed below); ticking only edits a per-connection draft, so nothing is fetched or redrawn.
        const modelsCard = sub(tr("Model list", "模型列表"), "");
        modelsCard.classList.add("model-list-card");
        const modelStatus = el("span", "model-list-status");
        modelStatus.setAttribute("role", "status");
        modelsCard.querySelector(".what").append(modelStatus);
        const modelFilter = textBox("", "search", tr("Filter models", "筛选模型"));
        modelFilter.setAttribute("aria-label", tr("Filter models", "筛选模型"));
        modelFilter.hidden = true;
        const addBox = textBox("", "text", tr("Add model ID", "添加模型 ID"));
        addBox.setAttribute("aria-label", tr("Add model ID", "添加模型 ID"));
        const checklist = el("div", "model-checklist");
        const modelListDraft = () => {
          let draft = modelListDrafts.get(p.id);
          if (!draft) {
            draft = { checked: new Set(p.models || []), added: [] };
            modelListDrafts.set(p.id, draft);
          }
          return draft;
        };
        // the candidates in the checklist's own order (default, saved, discovered, typed), independent of the
        // filter: saving and the limit checks use the same order the rows are shown in
        const candidateNames = () => [...new Set([...(currentModel ? [currentModel] : []), ...(p.models || []),
          ...(listed || []), ...(modelListDrafts.get(p.id)?.added || [])])];
        const saveList = button(tr("Save list", "保存列表"), async () => {
          const draft = modelListDrafts.get(p.id);
          const checked = draft ? draft.checked : new Set(p.models || []);
          const names = candidateNames().filter((name) => name === currentModel || checked.has(name));
          await post("connection", { operation: "models", id: p.id, models: names });
          await loadOverview();
          view.models = null;              // the composer's next open starts from the new list, not the old one
          if (!view.session) drawModel();
          data = await request("connections");
          modelListDrafts.delete(p.id);
          if (active(body)) draw();
          toast(tr("Model list saved", "模型列表已保存"));
        }, "ink");
        const useService = button(tr("Use the service's list", "使用服务列表"), async () => {
          await post("connection", { operation: "models", id: p.id, models: [] });
          await loadOverview();
          view.models = null;
          if (!view.session) drawModel();
          data = await request("connections");
          modelListDrafts.delete(p.id);
          if (active(body)) draw();
          toast(tr("Saved list removed; pickers ask the service again",
            "已移除保存列表；选择器将重新询问服务"));
        });
        const updateSaveButton = () => {
          const draft = modelListDrafts.get(p.id);
          const checked = draft ? draft.checked : new Set(p.models || []);
          const names = candidateNames().filter((name) => name === currentModel || checked.has(name));
          let reason = "";
          if (!names.length) {
            reason = tr("Tick the models to offer — up to 1000.",
              "勾选要提供的模型 —— 最多 1000 个。");
          } else if (names.length > 1000) {
            reason = tr(`At most 1000 models; ${names.length} are ticked.`,
              `最多 1000 个模型；已勾选 ${names.length} 个。`);
          } else if (names.some((name) => name.length > 1000)) {
            reason = tr("Each model ID is at most 1000 characters.", "每个模型 ID 最多 1000 个字符。");
          } else if (JSON.stringify(names).length > 100000) {
            reason = tr("The list is too large to save.", "列表过大，无法保存。");
          }
          saveList.disabled = Boolean(reason);
          saveList.title = reason;
          // button() re-enables its node after a run, so this must run on every draw, not before a click
          useService.disabled = !p.models?.length;
          useService.title = p.models?.length ? ""
            : tr("No saved list to remove", "没有可移除的已保存列表");
        };
        const drawModelsList = () => {
          const discovered = new Set(listed || []);
          const saved = new Set(p.models || []);
          const draft = modelListDrafts.get(p.id);
          const typed = draft ? [...draft.added] : [];
          const all = candidateNames();
          const query = modelFilter.value.trim().toLowerCase();
          // a check that finishes while the person ticks must not drop their place
          const focusedName = checklist.contains(document.activeElement)
            ? document.activeElement.closest(".model-checklist-row")?.querySelector("input")?.dataset.name : null;
          const checklistScroll = checklist.scrollTop;
          checklist.replaceChildren();
          for (const name of all.filter((n) => !query || n.toLowerCase().includes(query))) {
            const row = el("label", "model-checklist-row");
            const box = el("input");
            box.type = "checkbox";
            box.dataset.name = name;
            const isDefault = name === currentModel;
            box.checked = isDefault || (draft ? draft.checked.has(name) : saved.has(name));
            box.disabled = isDefault;    // the composer shows the in-use model only when the list has it
            box.addEventListener("change", () => {
              const d = modelListDraft();
              if (box.checked) d.checked.add(name); else d.checked.delete(name);
              updateSaveButton();
            });
            row.append(box, el("span", "model-checklist-name", name));
            if (saved.has(name)) row.append(el("span", "model-checklist-mark", tr("saved", "已保存")));
            if (listed && !discovered.has(name) && !typed.includes(name)) {
              row.append(el("span", "model-checklist-mark", tr("not listed by the service", "服务未列出")));
            }
            checklist.append(row);
          }
          if (focusedName) {
            [...checklist.querySelectorAll(".model-checklist-row input")]
              .find((b) => b.dataset.name === focusedName)?.focus();
            checklist.scrollTop = checklistScroll;
          }
          modelFilter.hidden = all.length <= 10;
          modelStatus.textContent = saved.size
            ? tr(`Saved list: ${saved.size} models — pickers use it without asking the service`,
              `已保存列表：${saved.size} 个模型 —— 选择器无需询问服务即可使用`)
            : tr("No saved list — pickers ask the service", "没有已保存列表 —— 选择器会询问服务");
          updateSaveButton();
        };
        const addName = button(tr("Add", "添加"), () => {
          const name = addBox.value.trim();
          if (!name) return;
          const draft = modelListDraft();
          if (!draft.added.includes(name)) { draft.added.push(name); draft.checked.add(name); }
          addBox.value = "";
          drawModelsList();
        });
        modelFilter.addEventListener("input", drawModelsList);
        addBox.addEventListener("keydown", (event) => {
          if (event.key === "Enter") { event.preventDefault(); addName.click(); }
        });
        const modelTools = el("div", "model-list-tools");
        modelTools.append(modelFilter, addBox, addName, saveList, useService);
        modelsCard.append(modelTools, checklist);
        drawModelsList();
        const updateModels = (check) => {
          listed = check?.models;
          const selected = picker.value;
          fillPicker();
          if ([...picker.options].some((o) => o.value === selected)) picker.value = selected;
          const offered = p.models?.length ? p.models : listed;
          const detail = modelsView.pendingDefault === p.id && !offered?.length
            ? tr("Choose a model to start using this connection.", "选择一个模型后即可开始使用这个连接。")
            : check?.pending ? tr("Loading the models this service offers…", "正在读取这个服务提供的模型…")
              : !offered?.length
                ? tr("Choose Other model to type a model ID.", "可选“其他模型…”手动填写模型 ID。")
                : tr("Pick one, or choose Other model to type one.", "选择一个，或选“其他模型…”手动填写。");
          modelDetail.textContent = detail;
          if (offered?.length && modelsView.pendingDefault === p.id && !p.config.model && selected !== "\u0000other") {
            guard(() => choose(offered[0]))();
          }
          if (!check?.pending) drawModelsList();   // a pending re-check must not rebuild under a ticking finger
        };
        const checkCard = connectionCheckCard(p.id, sid, () => !editingKey, updateModels);
        checkCard.classList.add("conn-sub");
        rows.push(checkCard);
        rows.push(modelsCard);
        if (p.credential?.ready && !connectionChecks.has(p.id)) checkConnection(p.id, sid);
        // effort in three steps, with the model's own default first
        const efforts = [["", tr("Default", "默认")], ["low", tr("Low", "低")], ["medium", tr("Medium", "中")],
          ["high", tr("High", "高")]];
        const effortNow = p.config.reasoning_effort || "";
        if (effortNow && !efforts.some(([v]) => v === effortNow)) efforts.push([effortNow, effortNow]);
        rows.push(sub(tr("Thinking", "思考强度"), tr("How hard the model thinks before it answers.",
          "模型回答前思考的深度。"), seg(efforts, effortNow, guard(async (v) => {
          await save(p, { reasoning_effort: v || null });
          toast(tr("Saved", "已保存"));
        }))));
        const others = data.items.filter((o) => o.id !== p.id);
        const fbNow = p.config.fallback_connection_id || "";
        const fbSel = select([["", tr("None (no auto-failover)", "无（不自动容灾）")],
          ...others.map((o) => [o.id, o.name])], fbNow, guard(async (v) => {
          await save(p, { fallback_connection_id: v || null });
          toast(v ? tr("Fallback connection saved", "备用容灾连接已保存")
            : tr("Fallback connection cleared", "已清除备用容灾连接"));
        }));
        fbSel.setAttribute("aria-label", tr("Fallback connection", "备用容灾连接"));
        rows.push(sub(tr("Fallback connection", "备用容灾连接"),
          tr("Automatically fail over on 429 rate limits, 5xx errors or network timeouts.",
            "主连接遇到 429 限流、5xx 故障或超时时自动切换到备用连接，用量按实际模型统计。"), fbSel));
        const more = el("div", "card conn-sub conn-links");
        const advanced = button(tr("Advanced settings", "高级设置"), () => {
          modelsView.advanced = p.id; panels.models(body, sid, options);
        }, "quiet-btn");
        more.append(advanced);
        if (!isDefault) {
          more.append(button(tr("Delete connection", "删除连接"), async () => {
            if (!await danger(tr("Delete connection?", "删除连接？"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept.",
              "仅删除此连接配置；已有会话和已保存的密钥会保留。"), tr("Delete connection", "删除连接"))) return;
            await post("connection", { operation: "delete", id: p.id, confirm: true });
            data = await request("connections");
            if (active(body)) draw();
          }, "quiet-btn danger"));
        }
        rows.push(more);
        return rows;
      };
      // adding a connection: the service first, then how to reach it
      const adding = () => {
        const nodes = [];
        const cancel = data.items.length ? button(tr("Cancel", "取消"), () => { modelsView.adding = null; draw(); },
          "quiet-btn") : null;
        if (modelsView.adding === "pick") {
          nodes.push(heading(tr("Add a connection", "添加连接"), ...(cancel ? [cancel] : [])),
            text(tr("Choose the service you have an account with.", "选择你有账户的服务。")));
          const grid = el("div", "service-grid");
          let other = false;
          for (const preset of ordered) {
            if (preset.id === "deepseek" || (!other && !first.includes(preset.id))) {
              other = preset.id !== "deepseek";
              grid.append(el("h4", "service-group", other ? tr("More providers", "更多服务")
                : tr("Mainland China", "国内常用服务")));
            }
            const tile = el("button", "service-tile");
            tile.type = "button";
            tile.dataset.service = preset.id;
            const hint = preset.id === "copilot" ? tr("Your Copilot subscription, official SDK", "Copilot 订阅，官方 SDK")
              : preset.id === "chatgpt" ? tr("Your ChatGPT plan, no key", "用 ChatGPT 订阅，无需密钥")
              : ["ollama", "lmstudio"].includes(preset.id) ? tr("Runs on this computer", "在本机运行")
                : preset.id === "custom" ? tr("Any compatible endpoint", "任意兼容接口")
                  : preset.config.auth === "google" ? tr("Google Cloud sign-in, no key", "Google Cloud 登录，无需密钥")
                    : tr("API key", "API 密钥");
            const words = el("span", "words");
            const title = preset.id === "chatgpt" ? "ChatGPT" : serviceName(preset).replace(/ \(local\)$/, "");
            words.append(el("b", "", title),
              el("span", "", hint));
            tile.append(preset.id === "custom" ? brandTile([], preset.name.slice(0, 1))
              : serviceTile(preset.id, preset.name.slice(0, 1)), words);
            tile.addEventListener("click", () => { modelsView.adding = preset.id; draw(); });
            grid.append(tile);
          }
          nodes.push(grid);
          return nodes;
        }
        const preset = data.presets.find((p) => p.id === modelsView.adding);
        const back = button(tr("Other services", "选择其他服务"), () => { modelsView.adding = "pick"; draw(); },
          "quiet-btn back-link");
        back.prepend(icon("back"));
        const name = preset.id === "chatgpt" ? "ChatGPT" : preset.id === "custom" ? "" : serviceName(preset);
        nodes.push(back, heading(tr(`Connect ${name || "a compatible service"}`,
          `连接 ${name || "兼容服务"}`), ...(cancel ? [cancel] : [])));
        const rows = [];
        const config = { ...preset.config };
        const fieldsOf = {};
        const domestic = Object.hasOwn(mainland, preset.id);
        const importing = domestic || ["custom", "ollama", "lmstudio"].includes(preset.id);
        const compatible = () => importing && config.provider !== "anthropic";
        const presetRef = domestic ? { preset: preset.id } : {};
        const named = textBox(name, "text", tr("e.g. Work gateway", "例如：工作网关"));
        named.setAttribute("aria-label", tr("Name", "名称"));
        if (preset.id === "custom") {
          rows.push(card(tr("Name", "名称"), tr("How it is listed here.", "在列表中显示的名称。"), named));
          fieldsOf.api_base = textBox("", "url", "https://…/v1");
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          rows.push(card(tr("Address", "地址"), tr("The service's API address, usually ending in /v1.",
            "服务的 API 地址，通常以 /v1 结尾。"), fieldsOf.api_base));
          const protocols = [["openai-chat", "Chat Completions"], ["openai-responses", "Responses"],
            ["anthropic", "Anthropic"]];
          let protocolChosen = false;
          const speaks = select(protocols, config.provider, (value) => {
            protocolChosen = true;
            config.provider = value;
            invalidateImport();
          });
          fieldsOf.api_base.addEventListener("input", () => {
            if (protocolChosen) return;
            const address = fieldsOf.api_base.value.trim();
            config.provider = /\/responses\/?$/i.test(address) ? "openai-responses" : "openai-chat";
            speaks.value = config.provider;
          });
          speaks.setAttribute("aria-label", tr("Protocol", "接口协议"));
          rows.push(card(tr("Protocol", "接口协议"),
            tr("Most OpenAI-compatible gateways use Chat Completions.", "大多数 OpenAI 兼容网关使用 Chat Completions。"),
            speaks));
        } else if (domestic) {
          fieldsOf.api_base = textBox(config.api_base, "url");
          fieldsOf.api_base.readOnly = true;
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          rows.push(card(tr("Address", "地址"), preset.id === "volcengine"
            ? tr("Use your model or endpoint ID.", "可输入已开通的模型 ID 或推理接入点 ID。")
            : "Chat Completions", fieldsOf.api_base));
        } else if (config.auth === "none") {
          fieldsOf.api_base = textBox(config.api_base || "", "url", "http://localhost…");
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          rows.push(card(tr("Address", "地址"), tr("Where it runs on this computer.", "它在本机运行的地址。"),
            fieldsOf.api_base));
        }
        // what a service's address leaves open (Amazon Bedrock's region, an Azure resource), and the name Azure
        // calls a model by: asked here and filled in when the connection is added
        const placeNames = { region: [tr("Region", "区域"), tr("Where your account's models are enabled, like us-east-1.",
          "账户中模型已启用的区域，例如 us-east-1。")], resource: [tr("Resource", "资源名"),
          tr("Your resource's name, as it appears in its endpoint address.", "资源名称，即端点地址中的那一段。")],
          project: [tr("Project", "项目"), tr("Your Google Cloud project's ID, as `gcloud config get project` shows it.",
            "Google Cloud 项目 ID，即 `gcloud config get project` 显示的值。")] };
        const places = Object.entries(preset.places || {}).map(([place, spec]) => {
          const [title, hint] = placeNames[place] || [place, ""];
          const box = textBox(spec.value || "", "text", { region: "us-east-1", project: "my-project" }[place]
            || "my-resource");
          box.setAttribute("aria-label", title);
          rows.push(card(title, hint, box));
          return { place, spec, title, box };
        });
        const deployment = preset.deployment ? textBox(config.model || "", "text", config.model || "") : null;
        if (deployment) {
          deployment.setAttribute("aria-label", tr("Deployment", "部署名"));
          rows.push(card(tr("Deployment", "部署名"), tr("The name the model was given when it was deployed.",
            "部署模型时为它起的名称。"), deployment));
        }
        const key = textBox("", "password", tr("Paste your API key", "粘贴 API 密钥"));
        key.autocomplete = "new-password";
        key.setAttribute("aria-label", tr("API key", "API 密钥"));
        if (config.auth === "api_key") {
          const known = data.items.find((p) => p.config.api_key_env && p.config.api_key_env === config.api_key_env
            && p.credential?.ready);
          rows.push(card(tr("API key", "API 密钥"), preset.id === "custom"
            ? tr("Leave empty if the service does not require a key.", "服务无需认证时可留空。")
            : known ? tr("Already on this computer; leave empty to use it.",
            "本机已有这个服务的密钥，留空即可使用。") : tr(`From your ${name || "service"} account.`,
            `在你的 ${name || "服务"} 账户中获取。`), key));
        }
        // Vertex AI: no key; requests are signed with the Google Cloud sign-in Google's own tools keep
        if (config.auth === "google") rows.push(card(tr("Google Cloud sign-in", "Google Cloud 登录"),
          preset.signin || tr("Found on this computer; requests are signed with it.", "已在本机找到，请求将用它签名。")));
        let discovered = null, revision = 0;
        const status = el("span", "connection-check-status");
        status.setAttribute("role", "status");
        const model = textBox(config.model || "", "text", tr("Enter a model ID manually", "也可手动输入模型 ID"));
        model.setAttribute("aria-label", tr("Model ID", "模型 ID"));
        model.maxLength = 200;
        const imageInput = imageInputPicker(null);
        const imageDetail = el("span", "model-import-detail");
        const list = select([], "", (value) => {
          tests.reset();
          model.value = value;
          imageInput.value = "";
          renderMetadata();
          void readModelDetails();
        });
        list.setAttribute("aria-label", tr("Discovered models", "已获取的模型"));
        list.hidden = true;
        const detail = el("span", "model-import-detail");
        const renderMetadata = () => {
          const meta = discovered?.metadata?.[model.value.trim()];
          const count = (n) => n.toLocaleString(document.documentElement.lang);
          detail.textContent = [
            meta?.context_window && tr(`Context ${count(meta.context_window)}`, `上下文 ${count(meta.context_window)}`),
            meta?.max_output_tokens && tr(`Output limit ${count(meta.max_output_tokens)}`,
              `输出上限 ${count(meta.max_output_tokens)}`),
          ].filter(Boolean).join(" · ");
          imageDetail.textContent = imageInputDetail(meta?.image_input);
        };
        let detailsRequest;
        const readModelDetails = async () => {
          const result = discovered, id = model.value.trim(), meta = result?.metadata?.[id];
          if (!meta || meta.name && meta.context_window && meta.max_output_tokens
            && typeof meta.image_input === "boolean") return;
          const task = post("connection-discover", { ...presetRef, api_base: result.api_base, model: id,
            key: key.value.trim() || null });
          detailsRequest = task;
          try {
            const { metadata } = await task;
            if (discovered !== result || !active(body)) return;
            result.metadata[id] = { ...meta, ...metadata };
            const option = [...list.options].find((entry) => entry.value === id);
            if (option && metadata.name && metadata.name !== id) option.textContent = `${metadata.name} · ${id}`;
            renderMetadata();
          } catch {
            // The list remains usable when the optional model-details endpoint is unavailable.
          } finally {
            if (detailsRequest === task) detailsRequest = null;
          }
        };
        const discover = button(tr("Fetch models", "获取模型"), async () => {
          if (!fieldsOf.api_base.value.trim()) {
            status.textContent = tr("Enter the service's address.", "请填写服务地址。");
            fieldsOf.api_base.focus();
            return;
          }
          tests.reset();
          const version = ++revision;
          discovered = null;
          list.hidden = true;
          renderMetadata();
          discover.disabled = true;
          status.textContent = tr("Fetching models…", "正在获取模型…");
          try {
            const got = await post("connection-discover", { ...presetRef, api_base: fieldsOf.api_base.value.trim(),
              key: key.value.trim() || null });
            if (version !== revision || !active(body)) return;
            discovered = got;
            const selected = got.models.includes(model.value.trim()) ? model.value.trim() : got.models[0] || "";
            list.replaceChildren(...got.models.map((id) => {
              const name = got.metadata[id]?.name;
              const row = el("option", "raw", name && name !== id ? `${name} · ${id}` : id);
              row.value = id;
              return row;
            }));
            list.hidden = !got.models.length;
            list.value = selected;
            if (selected && selected !== model.value) {
              model.value = selected;
              imageInput.value = "";
            }
            renderMetadata();
            status.textContent = got.models.length
              ? tr(`${got.models.length} models found.`, `已获取 ${got.models.length} 个模型。`)
                + (got.truncated ? tr(" Partial list.", " 当前显示部分模型。") : "")
              : tr("No models returned. Enter a model ID manually.", "服务未返回模型，可手动填写模型 ID。");
            if (selected) await readModelDetails();
          } catch (error) {
            if (version === revision && active(body)) status.textContent = discoveryMessage(error);
          } finally {
            if (version === revision) discover.disabled = false;
          }
        });
        const importCard = card(tr("Import models", "导入模型"), "", discover, status, list, model, detail);
        importCard.classList.add("model-import-card");
        const resolvedBase = () => {
          if (discovered) return discovered.api_base;
          const raw = fieldsOf.api_base.value.trim();
          if (!raw || !compatible()) return raw;
          try {
            const url = new URL(raw);
            const root = url.pathname.replace(/\/+$/, "").replace(/\/(?:models|chat\/completions|responses)$/i, "");
            url.pathname = root || "/v1";
            return url.href;
          } catch { return raw; }
        };
        const tests = testPanel(() => ({ ...presetRef, api_base: resolvedBase(), provider: config.provider,
          key: key.value.trim() || null, model: model.value.trim() }), false, async (supported) => {
          imageInput.value = supported ? "true" : "false";
          toast(tr("Image setting updated", "识图设置已更新"));
        });
        const invalidateImport = () => {
          tests.reset();
          revision++;
          if (discovered?.models.includes(model.value)) model.value = "";
          discovered = null;
          detailsRequest = null;
          imageInput.value = "";
          list.hidden = true;
          discover.disabled = false;
          discover.hidden = !compatible();
          status.textContent = "";
          renderMetadata();
        };
        if (importing) {
          fieldsOf.api_base.addEventListener("input", invalidateImport);
          key.addEventListener("input", invalidateImport);
          model.addEventListener("input", () => {
            tests.reset();
            list.value = model.value.trim();
            imageInput.value = "";
            renderMetadata();
          });
          const imageCard = card(tr("Image input", "图片输入"), "", imageInput);
          imageCard.querySelector(".what").append(imageDetail);
          rows.push(importCard, imageCard, tests.panel);
          renderMetadata();
        }
        let asDefault = true;
        rows.push(card(tr("Use for new conversations", "用于新会话"), "", toggle(true, (on) => { asDefault = on; },
          tr("Use for new conversations", "用于新会话"))));
        nodes.push(...rows);
        const unique = (n) => {
          const taken = new Set(data.items.map((p) => p.name));
          if (!taken.has(n)) return n;
          for (let i = 2; ; i++) if (!taken.has(`${n} ${i}`)) return `${n} ${i}`;
        };
        const create = async () => {
          if (compatible() && discover.disabled) throw new Error(tr("Wait for the model list to finish loading.",
            "请等模型列表加载完成。"));
          for (const [k, node] of Object.entries(fieldsOf)) config[k] = node.value.trim() || config[k] || null;
          if (places.length) {
            let address = preset.address;
            for (const { place, spec, title, box } of places) {
              const value = box.value.trim();
              if (!new RegExp(`^(?:${spec.pattern})$`).test(value)) throw new Error(tr(`Enter ${spec.what}.`,
                `请填写有效的${title}。`));
              address = address.replace(`{${place}}`, value);
            }
            config.api_base = address;
          }
          if (deployment) {
            if (!deployment.value.trim()) throw new Error(tr("Enter the deployment's name.", "请填写部署名。"));
            config.model = deployment.value.trim();
          }
          if (preset.id === "custom" && !config.api_base) throw new Error(tr("Enter the service's address.",
            "请填写服务地址。"));
          if (preset.id === "custom") config.auth = key.value.trim() ? "api_key" : "none";
          if (importing && (compatible() || model.value.trim())) {
            if (!model.value.trim() && (domestic || preset.id === "custom")) {
              throw new Error(tr("Fetch and select a model, or enter its ID.", "请先获取并选择模型，或手动填写模型 ID。"));
            }
            const version = revision;
            if (detailsRequest) await detailsRequest.catch(() => {});
            if (version !== revision || !active(body)) return;
            if (model.value.trim()) {
              config.model = model.value.trim();
              config.model_options = setImageInput(config, config.model, imageInput.value);
            }
            if (discovered) {
              config.api_base = discovered.api_base;
              config.model_catalog = discovered.metadata;
            } else {
              config.api_base = resolvedBase();
              delete config.model_catalog;
            }
          }
          // a connection to this service that never worked (a new install's own) is finished, not doubled
          const unfinished = preset.id !== "custom" && data.items.find((p) => serviceOf(p)?.id === preset.id
            && !p.credential?.ready);
          // a local server or a custom endpoint has no model anyone could name in advance: it is saved first, and
          // made the default once a model is chosen from what it lists
          const later = asDefault && !config.model && ["ollama", "lmstudio", "custom"].includes(preset.id);
          const result = await post("connection", unfinished
            ? { id: unfinished.id, name: unfinished.name, config: { ...unfinished.config, ...config },
              key: key.value.trim() || null, default: asDefault && !later,
              ...(compatible() && discovered ? { models: discovered.models } : {}) }
            : { name: unique(named.value.trim() || name || tr("Custom endpoint", "自定义接口")), config,
              key: key.value.trim() || null, default: asDefault && !later,
              ...(compatible() && discovered ? { models: discovered.models } : {}) });
          if (later) modelsView.pendingDefault = result?.id;
          await loadOverview();
          if (!view.session) { view.models = null; drawModel(); }
          data = await request("connections");
          modelsView.adding = null;
          modelsView.open = result?.id || null;
          if (active(body)) draw();
          toast(tr("Connection added", "连接已添加"));
        };
        if (preset.id === "copilot") {
          const ready = data.items.some((p) => p.config.provider === "copilot" && p.credential?.ready);
          nodes.push(actions(tr("Authorize with a GitHub device code. Requires freehand-ai[copilot].",
            "通过 GitHub 设备码授权。需要安装 freehand-ai[copilot]。"),
          button(ready ? tr("Add", "添加") : tr("Sign in with GitHub", "使用 GitHub 登录"),
            () => ready ? create() : signIn(create, "copilot"), "ink")));
        } else if (preset.id === "chatgpt") {
          const ready = data.items.some((p) => serviceOf(p)?.id === "chatgpt" && p.credential?.ready);
          nodes.push(actions(tr("Opens ChatGPT in your browser to sign in.", "将在浏览器中打开 ChatGPT 登录。"),
            button(ready ? tr("Add", "添加") : tr("Sign in with ChatGPT", "使用 ChatGPT 登录"),
              () => ready ? create() : signIn(create), "ink")));
        } else nodes.push(actions("", button(tr("Add connection", "添加连接"), create, "ink")));
        return nodes;
      };
      // SDK startup can take time on first use; keep polling until the device code is ready.
      const signIn = async (then, service = "chatgpt", agreed = false) => {
        let { signin } = await api("/api/login", agreed ? { service, allow_plaintext: true } : { service });
        if (signin?.consent) {
          // Copilot's runtime runs with its keychain off: the person agrees to a credential file before any device
          // code is issued, instead of authorizing on GitHub and being refused afterwards.
          const ask = el("div", "card signin-consent", tr("Freehand runs the official Copilot runtime with its "
            + "system keychain turned off, so your GitHub sign-in is kept in a file under "
            + `${signin.consent} instead of the keychain.`,
            "Freehand 运行官方 Copilot 运行时时关闭了系统钥匙串，因此你的 GitHub 登录信息会保存在 "
            + `${signin.consent} 下的文件中，而不是钥匙串里。`));
          ask.setAttribute("role", "group");
          ask.append(actions("", button(tr("Cancel", "取消"), () => ask.remove()),
            button(tr("Continue", "继续"), () => { ask.remove(); return signIn(then, service, true); }, "ink")));
          body.querySelector(".signin-consent")?.remove();
          body.prepend(ask);
          return;
        }
        let opened = false;
        const notice = el("div", "card", tr("Starting sign-in…", "正在启动登录…"));
        notice.setAttribute("role", "status");
        body.prepend(notice);
        try {
          for (let i = 0; i < 400 && active(body); i++) {
            if (signin?.error) throw new Error(signin.error);
            if (signin?.url && !opened) {
              opened = true;
              window.open(signin.url, "_blank", "noopener");
              const link = el("a", "", tr("Open sign-in page", "打开登录页面"));
              link.href = signin.url; link.target = "_blank"; link.rel = "noopener noreferrer";
              notice.replaceChildren(text(signin.code
                ? tr(`Enter code ${signin.code} on GitHub.`, `在 GitHub 上输入设备码 ${signin.code}。`)
                : tr("Finish signing in in your browser.", "请在浏览器中完成登录。")), link);
            }
            if (signin?.done) { await then(); return; }
            await new Promise((r) => setTimeout(r, 1500));
            const next = await api(withCwd("/api/settings")).catch(() => null);
            if (next?.signin) signin = next.signin;
          }
          if (active(body)) throw new Error(tr("Sign-in timed out. Try again.", "登录超时，请重试。"));
        } finally { notice.remove(); }
      };
      draw();
    },
    // how commands and requests behave, whatever the model: folded at the foot of General
    async limits(body) {
      const data = await request("advanced");
      if (!active(body)) return;
      const values = data.values, nodes = {};
      const defaults = { request_max_retries: 4, stream_max_retries: 5, stream_idle_timeout_ms: 300000 };
      const number = (key, title, detail, word = "") => {
        const node = textBox(values[key] ?? defaults[key] ?? "", "number", "");
        node.setAttribute("aria-label", title);
        nodes[key] = node;
        return card(title, detail, word ? unit(node, word) : node);
      };
      let network = values.unbounded_connection_retries ?? true;
      const policy = field(tr("Shell environment policy", "Shell 环境策略"), values.shell_environment_policy
        ? JSON.stringify(values.shell_environment_policy, null, 2) : "", "textarea");
      policy.input.setAttribute("aria-label", tr("Shell environment policy", "Shell 环境策略"));
      policy.wrap.querySelector("span").append(el("small", "", tr("Which variables commands see (JSON)",
        "命令可以读取哪些环境变量（JSON）")));
      const save = button(tr("Save", "保存"), async () => {
        const next = { unbounded_connection_retries: network };
        for (const [key, node] of Object.entries(nodes)) next[key] = node.value.trim() ? Number(node.value) : null;
        const typed = policy.input.value.trim();
        try { next.shell_environment_policy = typed ? JSON.parse(typed) : null; }
        catch { throw new Error(tr("The shell environment policy must be JSON.", "Shell 环境策略必须是 JSON。")); }
        await post("advanced", { values: next });
        toast(tr("Saved for new conversations", "已保存，新会话生效"));
      }, "ink");
      body.replaceChildren(disclosure(tr("Commands and network", "命令与网络"),
        number("bash_timeout_s", tr("Command timeout", "命令超时"), tr("How long one shell command may run",
          "单条 shell 命令的最长运行时间"), "s"),
        number("request_max_retries", tr("Request retries", "请求重试"), tr("When a request fails", "请求失败时")),
        number("stream_max_retries", tr("Reconnects", "重连次数"), tr("When a reply's stream breaks", "回复流中断时")),
        number("stream_idle_timeout_ms", tr("Silence before reconnecting", "重连前的静默时长"), "", "ms"),
        number("retry_budget_s", tr("Retry wait budget", "累计重试等待上限"), tr("Optional; excludes request time",
          "可选；不含请求本身的耗时"), "s"),
        card(tr("Wait for the network", "等待网络恢复"), tr("Keep retrying while the connection is down",
          "断网时持续重试"), toggle(network, (on) => { network = on; }, tr("Wait for the network", "等待网络恢复"))),
        policy.wrap,
        actions(tr("New conversations use these.", "新会话使用这些设置。"), save)));
    },
    async connections(body, sid, options = {}) {
      let data = await request("connections");
      if (!active(body)) return;
      let selected = data.items.find((p) => p.id === options.connectionId)
        || data.items.find((p) => p.id === data.active);
      let dirty = false;
      const discard = async () => !dirty || await confirmDialog(tr("Discard unsaved changes?", "放弃未保存的修改？"),
        tr("The saved connection will not change.", "不会修改已保存的连接。"), tr("Discard changes", "放弃修改"));
      const reload = async (id) => {
        options.selected?.(id);
        if (options.saved) await options.saved();
        else {
          data = await request("connections");
          if (active(body)) await redraw(data.items.find((p) => p.id === id)
            || data.items.find((p) => p.id === data.active));
        }
      };
      // what a row says under its name: the model, then whether it can be used yet
      const status = (p) => {
        const source = p.credential?.source, signs = p.config.auth === "chatgpt" || p.config.provider === "copilot";
        const said = { environment: tr("Key from environment", "密钥来自环境变量"), saved: tr("Key saved", "密钥已保存"),
          "sign-in": tr("Signed in", "已登录"), none: tr("No key needed", "无需密钥") }[source];
        return [p.config.model || p.default_model || tr("Service default", "服务默认"),
          said || (signs ? tr("Sign in below", "请在下方登录") : tr("Needs a key", "需要密钥")), !said];
      };
      // a connection's mark: its service's brand, or for a gateway or a custom endpoint the brand of its model
      const brands = (p) => {
        const preset = data.presets.find((x) => x.id === p.preset || x.name === p.name);
        return [preset && serviceBrand(preset.id), p.config?.model || p.default_model];
      };
      const redraw = async (profile) => {
        selected = profile; dirty = false;
        options.selected?.(profile.id);
        body.classList.add("connections-panel");
        // Every saved connection in sight, one row each: which is the default and which still needs a key is read
        // at a glance, and the one being edited is the one lit.
        const list = el("div", "connection-list");
        list.setAttribute("role", "list");
        list.setAttribute("aria-label", "Saved connections");
        const pick = async (p) => {
          if (p.id === selected.id) return;
          if (await discard()) await redraw(p);
        };
        const rowOf = (p) => {
          const row = el("div", "card svc connection-row");
          row.setAttribute("role", "listitem");
          row.dataset.connection = p.id || "";
          const isDefault = p.id && p.id === data.active, editing = p === profile || (p.id && p.id === profile.id);
          if (isDefault) row.classList.add("svc-current");
          if (editing) { row.classList.add("selected"); row.setAttribute("aria-current", "true"); }
          const tile = brandTile(brands(p), ((p.name || "+").trim() || "+").slice(0, 1).toUpperCase());
          const what = el("div", "what");
          // a name the person gave is theirs: "Gateway" stays Gateway in Chinese too
          what.append(el("b", p.name ? "raw" : "", p.name || tr("New connection", "新连接")));
          if (p.id) {
            const [model, state, missing] = status(p);
            const line = el("span", "svc-line");
            line.append(el("span", "svc-detail mono", model), el("span", missing ? "state warn" : "state", state));
            what.append(line);
          } else what.append(el("span", "", tr("Not saved yet", "尚未保存")));
          row.append(tile, what);
          if (isDefault) {
            const badge = el("span", "svc-default");
            badge.append(icon("check"), el("span", "", tr("Default", "默认")));
            badge.title = tr("New conversations use this connection", "新会话使用这个连接");
            row.append(badge);
          } else if (p.id) {
            const makeDefault = button(tr("Make default", "设为默认"), async () => {
              if (dirty) throw new Error(tr("Save or cancel your changes first.", "请先保存或取消修改。"));
              await post("connection", { id: p.id, operation: "activate" });
              await loadOverview();
              await reload(p.id);
              toast(tr(`New conversations will use ${p.name}`, `新会话将使用 ${p.name}`));
            });
            makeDefault.classList.add("reveal");
            row.append(makeDefault);
          }
          if (p.id && !editing) {
            row.tabIndex = 0;
            row.title = tr("Edit this connection", "编辑这个连接");
            row.addEventListener("click", guard(async (event) => {
              if (!event.target.closest("button")) await pick(p);
            }));
            row.addEventListener("keydown", guard(async (event) => {
              if (event.target === row && (event.key === "Enter" || event.key === " ")) {
                event.preventDefault(); await pick(p);
              }
            }));
          }
          return row;
        };
        for (const p of data.items) list.append(rowOf(p));
        if (!profile.id) list.append(rowOf(profile));
        const add = button(tr("Add connection", "添加连接"), async () => {
          if (!await discard()) return;
          const preset = data.presets[0];
          await redraw({ name: "", config: { ...preset.config }, preset: preset.id });
        }, "quiet-btn");
        add.prepend(icon("plus"));
        add.disabled = !profile.id;
        const editor = el("div", "connection-editor");
        const title = profile.id ? tr(`Edit ${profile.name}`, `编辑 ${profile.name}`)
          : tr("New connection", "新连接");
        body.replaceChildren(heading(tr("Connections", "连接"), add), list, heading(title), editor);
        const footer = [];
        if (profile.id && profile.id !== data.active) footer.push(button(tr("Delete connection", "删除连接"),
          async () => {
            if (!await danger(tr("Delete connection?", "删除连接？"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept.",
              "仅删除此连接配置；已有会话和已保存的密钥会保留。"), tr("Delete connection", "删除连接"))) return;
            await post("connection", { operation: "delete", id: profile.id, confirm: true });
            await reload(data.active);
          }, "danger quiet-btn delete"));
        footer.push(button(profile.id ? tr("Cancel changes", "取消修改") : tr("Cancel", "取消"), async () => {
          if (await discard()) await redraw(data.items.find((p) => p.id === (profile.id || data.active)));
        }));
        await panels.modelConfiguration(editor, true, { ...options, connection: profile, footer,
          presets: profile.id ? null : data.presets, pickPreset: async (id) => {
            const preset = data.presets.find((p) => p.id === id);
            if (!await discard()) return false;
            await redraw({ name: preset.id === "custom" ? "" : preset.name, config: { ...preset.config },
              preset: preset.id });
            return true;
          },
          isDefault: profile.id === data.active, saved: async (result) => {
            dirty = false;
            await reload(result?.id || profile.id);
          } });
        if (!active(editor)) return;
        editor.addEventListener("input", () => { dirty = true; });
        editor.addEventListener("change", () => { dirty = true; });
        editor.addEventListener("click", (event) => {
          if (event.target.closest('[role="switch"]')) dirty = true;
        });
      };
      await redraw(selected);
    },
    async modelConfiguration(body, modelOnly, options = {}) {
      const data = await request("advanced");
      if (!active(body)) return;
      const profile = options.connection;
      const values = profile ? profile.config : data.values;
      const profileName = textBox(profile?.name || "", "text", tr("e.g. Work gateway", "例如：工作网关"));
      profileName.setAttribute("aria-label", "Connection name");
      let makeDefault = false, removeKey = false;
      const protocols = { "openai-responses": "OpenAI Responses", "openai-chat": "OpenAI Chat Completions",
        anthropic: "Anthropic Messages", copilot: "GitHub Copilot (official SDK)" };
      const provider = select(data.providers.map((p) => [p, protocols[p] || p]), values.provider || "openai-responses");
      provider.setAttribute("aria-label", "Protocol");
      const authentication = select([["auto", tr("Automatic", "自动")], ["api_key", tr("API key", "API 密钥")],
        ["chatgpt", tr("ChatGPT sign-in", "ChatGPT 登录")], ["google", tr("Google Cloud sign-in", "Google Cloud 登录")],
        ["none", tr("No authentication", "无需认证")]],
      values.auth || "auto");
      authentication.setAttribute("aria-label", "Authentication");
      const fields = {};
      const numbers = new Set(["bash_timeout_s", "retry_budget_s", "request_max_retries", "stream_max_retries",
        "stream_idle_timeout_ms", "context_window", "max_output_tokens"]);
      const defaults = { request_max_retries: 4, stream_max_retries: 5, stream_idle_timeout_ms: 300000 };
      let network = values.unbounded_connection_retries ?? true;
      const entry = (key, title, detail, placeholder = "", word = "") => {
        const node = textBox(values[key] ?? defaults[key] ?? "", numbers.has(key) ? "number" : "text", placeholder);
        node.setAttribute("aria-label", title);
        fields[key] = node;
        return card(title, detail, word ? unit(node, word) : node);
      };
      const ready = profile?.credential?.ready;
      const key = textBox("", "password", profile && !ready ? tr("Paste your API key", "粘贴 API 密钥")
        : tr("Leave empty to keep the saved key", "留空保留已保存的密钥"));
      key.autocomplete = "new-password";
      key.setAttribute("aria-label", profile ? "API key" : "Endpoint key");
      const jsonField = (name, title, detail) => {
        const f = field(title, values[name] ? JSON.stringify(values[name], null, 2) : "", "textarea");
        f.input.setAttribute("aria-label", title);
        f.wrap.querySelector("span").append(el("small", "", detail));
        fields[name] = f.input;
        return f.wrap;
      };
      const signInHint = text(tr("Use Continue with ChatGPT in Accounts and keys below to sign in. "
        + "Signing in and choosing a default connection are separate steps.",
      "请使用下方“账号和密钥”中的“使用 ChatGPT 继续”完成登录；登录与选择默认连接是两个独立操作。"));
      const showSignIn = () => { signInHint.hidden = authentication.value !== "chatgpt"; };
      authentication.addEventListener("change", showSignIn);
      showSignIn();
      const model = entry("model", profile ? tr("Model", "模型") : tr("Default model", "默认模型"),
        profile ? tr("Any model ID the service offers; empty uses its default.",
          "服务支持的任意模型 ID；留空使用服务默认值。")
          : tr("Exact model ID. Custom IDs are welcome; empty uses the service default.",
            "填写完整模型 ID，也支持自定义模型；留空使用服务默认值。"), data.defaults?.models?.[provider.value] || "");
      model.classList.add("model-row");
      fields.model.setAttribute("aria-label", tr("Default model", "默认模型"));
      provider.addEventListener("change", () => {
        fields.model.placeholder = data.defaults?.models?.[provider.value] || "";
      });
      const effort = entry("reasoning_effort", tr("Reasoning effort", "推理强度"),
        tr("A level your model supports, such as low, medium or high.",
          "填写模型支持的级别，例如 low、medium 或 high。"), data.defaults?.reasoning_effort || "high");
      const tierSelect = (value, inherited = false) => {
        const choices = [["", inherited ? tr("Inherit connection", "继承连接设置")
          : tr("Unspecified (server default)", "未指定（跟随服务端）")],
        ["default", tr("Standard (default)", "标准（default）")],
        ["priority", tr("Priority (fast mode)", "优先（priority）")],
        ["auto", tr("Automatic (auto)", "自动（auto）")], ["flex", "Flex (flex)"],
        ["fast", "Fast (fast)"], ["ultrafast", "Ultrafast (ultrafast)"], ["scale", "Scale (scale)"]];
        // Preserve explicit values from newer APIs or compatible services when editing other settings.
        if (value && !choices.some(([key]) => key === value)) choices.push([value, value]);
        return select(choices, value || "");
      };
      const tier = tierSelect(values.service_tier);
      tier.setAttribute("aria-label", tr("Processing tier", "处理档位"));
      fields.service_tier = tier;
      const tierCard = card(tr("Processing tier", "处理档位"), tr(
        "Unspecified sends no tier. Model and effort stay unchanged. Availability and pricing depend on the service; "
          + "Priority/Fast can cost more. ChatGPT plan support is not confirmed. Applies to new conversations only.",
        "未指定时不发送档位，不改变模型和推理强度。支持情况和计费由服务决定，优先处理可能费用更高；"
          + "ChatGPT 订阅支持情况尚未确认。保存后仅影响新会话。"), tier);
      const tierRows = [tierCard];
      const showTiers = () => {
        for (const row of tierRows) row.hidden = provider.value !== "openai-responses";
      };
      provider.addEventListener("change", showTiers);
      showTiers();
      const connection = [
        card(tr("Protocol", "协议"), tr("How Freehand talks to the service", "Freehand 与服务通信的方式"), provider),
        entry("api_base", tr("Endpoint", "接口地址"), tr("Empty: the service's own. OpenAI APIs usually include /v1.",
          "留空使用服务默认地址。OpenAI 兼容接口通常需要包含 /v1。"), "https://…"),
        card(tr("Authentication", "认证方式"), tr("Automatic prefers ChatGPT on OpenAI's own endpoint. "
          + "Use API key for compatible services, or no authentication for a local server.",
        "自动模式在 OpenAI 官方接口优先使用 ChatGPT 登录；兼容服务选择 API 密钥，本地服务可选择无需认证。"), authentication),
        entry("api_key_env", tr("Key variable", "密钥变量"), tr("Environment first, then saved credentials. "
          + "Use a separate variable for a custom service to avoid reusing another service's key.",
        "优先读取环境变量，其次读取已保存的凭据。自定义服务请使用独立变量名，避免误用其他服务的密钥。"),
        "CUSTOM_API_KEY"),
      ];
      const keyState = { environment: tr("From the environment variable", "来自环境变量"),
        saved: tr("Saved on this computer. Paste a new one to replace it.", "已保存在本机。粘贴新密钥即可替换。") };
      const keyCard = profile
        ? card(tr("API key", "API 密钥"), keyState[profile.credential?.source]
          || tr("Needed before this connection can be used.", "设置后才能使用这个连接。"), key)
        : card(tr("Endpoint key", "接口密钥"), tr("Optional replacement. Stored in auth.json, not config.json. "
          + "A key from the environment takes priority.",
        "可选，用于保存或替换密钥。仅保存在 auth.json，不写入 config.json；环境变量中的密钥优先。"), key);
      if (profile && !ready && profile.id) keyCard.classList.add("needs");
      if (!profile) connection.push(keyCard);
      if (profile?.credential?.saved) connection.push(card(tr("Remove saved key", "移除已保存的密钥"), tr(
        "Applied when saving. Shared key variables affect other connections too; environment variables stay unchanged.",
        "保存时生效。不会删除环境变量；使用同一密钥变量的其他连接也会受影响。"),
      toggle(false, (on) => { removeKey = on; forgetChoices(); }, tr("Remove saved key", "移除已保存的密钥"))));
      const budgets = [
        entry("context_window", tr("Context window", "上下文窗口"), tr(
          "Tokens available for context. Your entry overrides the connection's catalog defaults.",
          "上下文可用 Token 数；手动填写可覆盖目录建议值。"), "", "tokens"),
        entry("max_output_tokens", tr("Output token limit", "输出 Token 上限"), tr(
          "Maximum tokens per reply. ChatGPT sign-in ignores this setting.",
          "每次回复的 Token 上限；ChatGPT 登录模式不使用此项。"), "", "tokens"),
      ];
      const limitNote = text("", "model-limit-note");
      limitNote.setAttribute("role", "status");
      const automaticLimits = new Map(), manualLimits = new Set(), scopedLimits = new Set();
      const removedModelLimits = new Set();
      const metadata = new Map();
      let limitsRevision = 0, limitsTimer;
      for (const name of ["context_window", "max_output_tokens"]) {
        if (fields[name].value) manualLimits.add(name);
        fields[name].addEventListener("input", () => {
          manualLimits.add(name);
          automaticLimits.delete(name);
          fields[name].removeAttribute("data-catalog");
          const row = modelRows.find((row) => row.box.isConnected && row.id.value.trim() === fields.model.value.trim());
          if (scopedLimits.has(name) && row) row.inputs[name].value = fields[name].value;
        });
      }
      const refreshLimits = async () => {
        clearTimeout(limitsTimer);
        const revision = ++limitsRevision, id = fields.model.value.trim();
        let info = metadata.get(id), failed = false;
        if (id && !info) {
          try {
            info = (await request("model-metadata", { model: id }, null)).metadata || {};
            metadata.set(id, info);
          } catch { failed = true; }
        }
        if (!active(body) || revision !== limitsRevision || fields.model.value.trim() !== id) return;
        if (profile?.config?.model_catalog?.[id] && provider.value === profile.config.provider
          && fields.api_base.value.trim().replace(/\/+$/, "") === profile.config.api_base) {
          info = { ...info, ...profile.config.model_catalog[id] };
        }
        const saved = modelRows.find((row) => row.box.isConnected && row.id.value.trim() === id)?.inputs || {};
        let found = false, filled = false;
        for (const name of ["context_window", "max_output_tokens"]) {
          // An empty explicit model override inherits the connection; do not silently pin a catalog value.
          const suggested = saved[name] ? saved[name].value : (!removedModelLimits.has(id) && info?.[name]);
          found ||= Boolean(suggested);
          // Even an intentionally cleared field must survive a late lookup or a subsequent model pick.
          if (manualLimits.has(name)) continue;
          const value = suggested ? String(suggested) : "";
          fields[name].value = value;
          automaticLimits.set(name, value);
          if (saved[name]) scopedLimits.add(name);
          if (value) {
            fields[name].dataset.catalog = "true";
            scopedLimits.add(name);
            filled = true;
          } else fields[name].removeAttribute("data-catalog");
        }
        limitNote.textContent = filled ? tr(
          "Model limits filled in · Saved for this model only. Your entries are kept; service limits may differ.",
          "已自动填入模型限额 · 自动值仅为此模型保存，保留手动填写值；服务实际限额可能不同。")
          : Object.keys(saved).length && !manualLimits.size ? tr(
            "This model inherits connection defaults. Empty output uses the runtime default.",
            "此模型沿用连接默认限额，输出上限留空时使用运行时默认值。")
          : found ? tr("Your manual limits are kept. You can also set limits for individual models below.",
            "已保留手动限额，也可在下方为单个模型设置限额。")
          : failed ? tr("Could not read the local catalog. You can still enter limits manually.",
            "暂时无法读取本地目录，仍可手动填写限额。")
          : id ? tr("No limits in the local catalog. Enter your service's limits, or leave empty for defaults.",
            "本地目录暂无此模型的限额。可按服务说明填写，或留空使用默认值。")
          : tr("Choose or type a model ID to fill limits from the local catalog. No network lookup is needed.",
            "选择或输入模型 ID，即可从本地目录填入限额，无需联网查询。");
      };
      fields.model.addEventListener("input", () => {
        ++limitsRevision;
        clearTimeout(limitsTimer);
        limitsTimer = setTimeout(refreshLimits, 150);
      });
      fields.model.addEventListener("change", () => { void refreshLimits(); });
      const requestFields = [
        jsonField("gateway", tr("Gateway (JSON)", "网关（JSON）"), tr(
          "Uses api_base, api_key_env, accounts and optional anthropic_api_base. Overrides the endpoint; "
            + "routes by model name.",
          "包含 api_base、api_key_env、accounts，可另设 anthropic_api_base。覆盖上面的地址，并按模型名称路由。")),
        jsonField("request_extra", tr("Extra request parameters (JSON)", "额外请求参数（JSON）"), tr(
          "Chat Completions only. For example: {\"temperature\": 0.7}. Not applied to Responses or Anthropic.",
          "仅用于 Chat Completions，例如 {\"temperature\": 0.7}；不作用于 Responses 或 Anthropic。")),
      ];
      const modelOptions = el("div", "model-overrides");
      modelOptions.append(el("h4", "", tr("Per-model overrides", "单模型覆盖")), text(tr(
        "Settings for one model ID of this connection. Empty fields use the connection's own.",
        "按完整模型 ID 单独设置；留空沿用连接的设置。")));
      const modelRows = [];
      const addModel = (id = "", values = {}) => {
        const box = el("div", "connection-model-row");
        const idField = field(tr("Model ID", "模型 ID"), id);
        idField.input.setAttribute("aria-label", "Override model ID");
        const inputs = {};
        for (const [key, title] of [["reasoning_effort", tr("Reasoning effort", "推理强度")],
          ["context_window", tr("Context window", "上下文窗口")],
          ["max_output_tokens", tr("Output token limit", "输出 Token 上限")]]) {
          const f = field(title, values[key] ?? "", key === "reasoning_effort" ? "text" : "number");
          f.input.setAttribute("aria-label", `Override ${key}`);
          inputs[key] = f.input;
          f.input.addEventListener("input", () => {
            if (idField.input.value.trim() !== fields.model.value.trim() || !scopedLimits.has(key)) return;
            fields[key].value = f.input.value;
            manualLimits.delete(key);
            automaticLimits.set(key, f.input.value);
          });
          box.append(f.wrap);
        }
        const modelTier = tierSelect(values.service_tier, true);
        modelTier.setAttribute("aria-label", "Override service_tier");
        inputs.service_tier = modelTier;
        const tierRow = field(tr("Processing tier", "处理档位"), "");
        tierRow.input.replaceWith(modelTier);
        tierRows.push(tierRow.wrap);
        box.append(tierRow.wrap);
        showTiers();
        const imageInput = imageInputPicker(values.image_input);
        const imageRow = field(tr("Image input", "图片输入"), "");
        imageRow.input.replaceWith(imageInput);
        inputs.image_input = imageInput;
        box.append(imageRow.wrap);
        // Request bodies remain opt-in raw JSON; they are never implied to work for every protocol.
        const extra = field(tr("Extra parameters (Chat only, JSON)", "额外参数（仅 Chat，JSON）"),
          values.request_extra ? JSON.stringify(values.request_extra, null, 2) : "", "textarea");
        extra.input.setAttribute("aria-label", "Override request_extra");
        inputs.request_extra = extra.input;
        box.prepend(idField.wrap);
        box.append(extra.wrap, button(tr("Remove model override", "移除模型覆盖"), () => {
          removedModelLimits.add(idField.input.value.trim());
          box.remove();
          void refreshLimits();
          box.dispatchEvent(new Event("input", { bubbles: true }));
          modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
        }));
        modelRows.push({ box, id: idField.input, inputs });
        modelOptions.insertBefore(box, addOverride);
      };
      const addOverride = el("div", "override-add");
      addOverride.append(button(tr("Add model override", "添加模型覆盖"), () => {
        addModel(); modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
      }));
      modelOptions.append(addOverride);
      for (const [id, config] of Object.entries(values.model_options || {})) addModel(id, config);
      const connectionState = () => JSON.stringify([provider.value, authentication.value, fields.api_base.value,
        fields.api_key_env.value, fields.gateway.value, key.value, removeKey]);
      let savedConnection = connectionState(), saving = false;
      const choices = select([["", tr("Choose a model…", "选择模型…")]], "", (picked) => {
        if (picked) {
          fields.model.value = picked;
          fields.model.dispatchEvent(new Event("input", { bubbles: true }));
          void refreshLimits();
        }
      });
      choices.setAttribute("aria-label", "Available models");
      const available = card(tr("Available models", "可用模型"),
        tr("From this saved connection. You can also type a custom ID below.", "来自当前编辑的已保存连接，也可以在下方填写自定义 ID。"),
        choices);
      const checkCard = profile?.id ? connectionCheckCard(profile.id, view.session,
        () => !saving && connectionState() === savedConnection) : null;
      const forgetChoices = () => { available.remove(); checkCard?.updateCheck(); };
      for (const node of [provider, authentication, fields.api_base, fields.api_key_env, fields.gateway, key]) {
        node.addEventListener("input", forgetChoices);
        node.addEventListener("change", forgetChoices);
      }
      const browse = button(tr("Load models", "加载模型列表"), async () => {
        if (connectionState() !== savedConnection) {
          toast(tr("Save connection changes before loading models.", "请先保存连接配置，再加载模型列表。"));
          return;
        }
        const connection = savedConnection;
        if (profile && !profile.id) {
          toast(tr("Save this connection before loading models.", "请先保存连接，再加载模型列表。"));
          return;
        }
        const got = profile ? await checkConnection(profile.id, view.session) : await api(withCwd("/api/models"));
        if (!active(body) || saving || connectionState() !== connection) return;
        if (got.error) throw got.error;
        for (const [id, info] of Object.entries(got.metadata || {})) metadata.set(id, info);
        choices.replaceChildren();
        for (const [id, label] of [["", tr("Choose a model…", "选择模型…")],
          ...got.models.map((id) => [id, id])]) {
          const option = el("option", "", label); option.value = id; choices.append(option);
        }
        if (got.models.length) model.before(available);
        else {
          available.remove();
          toast(tr("No models listed. You can still enter a custom ID.", "服务未返回模型列表，仍可手动填写模型 ID。"));
        }
      });
      // a link under the field it fills, so the box lines up with every other box
      browse.className = "link-btn load-models";
      model.querySelector(".what").append(browse);
      const save = button(profile ? tr("Save", "保存") : tr("Save defaults", "保存默认配置"), async () => {
        const selectedModel = fields.model.value.trim();
        await refreshLimits();
        if (fields.model.value.trim() !== selectedModel) throw new Error(tr(
          "The selected model changed. Review its limits and save again.", "所选模型已更改，请确认限额后重新保存。"));
        const next = { provider: provider.value, auth: authentication.value };
        // Preserve advanced image budgets that have no dedicated form field.
        if (values.image_max_bytes) next.image_max_bytes = values.image_max_bytes;
        if (!modelOnly) next.unbounded_connection_retries = network;
        const overrides = Object.create(null);
        for (const entry of modelRows.filter((r) => r.box.isConnected)) {
          const id = entry.id.value.trim();
          if (!id || Object.hasOwn(overrides, id)) throw new Error(tr(
            "Each override needs a unique model ID.", "每项覆盖需要填写不重复的模型 ID。"));
          overrides[id] = {};
          const bytes = values.model_options?.[id]?.image_max_bytes;
          if (bytes) overrides[id].image_max_bytes = bytes;
          for (const [key, input] of Object.entries(entry.inputs)) {
            const value = input.value.trim();
            if (!value || (key === "service_tier" && provider.value !== "openai-responses")) continue;
            if (key === "request_extra") {
              try { overrides[id][key] = JSON.parse(value); }
              catch { throw new Error(tr("Extra parameters must be valid JSON.", "额外参数必须是有效 JSON。")); }
            } else if (key === "image_input") overrides[id][key] = value === "true";
            else overrides[id][key] = ["reasoning_effort", "service_tier"].includes(key) ? value : Number(value);
          }
        }
        for (const [name, node] of Object.entries(fields)) {
          const typed = name === "service_tier" && provider.value !== "openai-responses" ? "" : node.value.trim();
          const automatic = automaticLimits.has(name) && typed === automaticLimits.get(name);
          if (automatic || scopedLimits.has(name) && selectedModel) {
            // Edits to a suggested limit must change that model's value, not a lower-priority connection default.
            if (selectedModel && typed) {
              overrides[selectedModel] ||= {};
              if (automatic) overrides[selectedModel][name] ??= Number(typed);
              else overrides[selectedModel][name] = Number(typed);
            } else if (selectedModel && overrides[selectedModel] && !automatic) {
              delete overrides[selectedModel][name];
              if (!Object.keys(overrides[selectedModel]).length) delete overrides[selectedModel];
            }
            next[name] = null;
          } else if (["gateway", "request_extra", "shell_environment_policy"].includes(name) && typed) {
            try {
              next[name] = JSON.parse(typed);
              if (!next[name] || Array.isArray(next[name]) || typeof next[name] !== "object") throw new Error();
            } catch { throw new Error(tr(`${name} must be a JSON object.`, `${name} 必须是 JSON 对象。`)); }
          } else next[name] = !typed ? null : numbers.has(name) ? Number(typed) : typed;
        }
        next.model_options = Object.keys(overrides).length ? overrides : null;
        const name = next.gateway?.api_key_env || next.api_key_env
          || (next.provider === "anthropic" ? "ANTHROPIC_API_KEY" : "OPENAI_API_KEY");
        if (key.value && !/^[A-Z_][A-Z0-9_]{0,100}$/.test(name)) {
          throw new Error(tr("Use an uppercase key variable, such as CUSTOM_API_KEY.",
            "请使用大写密钥变量名，例如 CUSTOM_API_KEY。"));
        }
        if (authentication.value === "chatgpt" && (next.provider !== "openai-responses" || next.gateway
            || next.api_base && next.api_base.replace(/\/+$/, "") !== "https://api.openai.com/v1")) {
          throw new Error(tr("ChatGPT sign-in is only for the official OpenAI Responses endpoint.",
            "ChatGPT 登录仅用于 OpenAI 官方 Responses 接口。"));
        }
        // Lock the submitted draft so a late refresh cannot discard edits made during the save.
        // the whole page, Models' way back included, not only the form
        let lock = body.closest(".connections-panel") || body;
        lock = lock.parentElement?.closest("[data-section]") || lock;
        const controls = [...lock.querySelectorAll("input, select, textarea, button")]
          .map((node) => [node, node.disabled]);
        for (const [node] of controls) node.disabled = true;
        saving = true;
        try {
          let result;
          if (profile) {
            result = await post("connection", { id: profile.id || null, name: profileName.value,
              config: next, key: key.value || null, remove_key: removeKey, default: makeDefault });
            key.value = "";
          } else await post("advanced", { values: next });
          if (!profile && key.value) {
            try { await post("endpoint-key", { name, key: key.value }); }
            catch (error) { throw new Error(tr("Defaults saved, but the key was not saved: ",
              "默认配置已保存，但密钥保存失败：") + error.message); }
            key.value = "";
          }
          savedConnection = connectionState();
          await loadOverview();
          if (!view.session) { view.models = null; drawModel(); log.replaceChildren(welcome()); }
          if (options.saved) await options.saved(result);
          toast(profile && !options.isDefault && !makeDefault ? tr("Connection saved", "连接已保存")
            : tr("Defaults saved for new conversations", "已保存新会话默认值"));
        } finally {
          saving = false;
          for (const [node, disabled] of controls) node.disabled = disabled;
        }
      }, "ink");
      const identity = [];
      if (options.presets) {
        const presets = select(options.presets.map((p) => [p.id, p.name]), profile.preset || "custom");
        presets.setAttribute("aria-label", "Service preset");
        presets.addEventListener("change", guard(async () => {
          if (!await options.pickPreset(presets.value)) presets.value = profile.preset || "custom";
        }));
        identity.push(card(tr("Service", "服务"), tr("A known service, or any compatible endpoint.",
          "选择已知服务，或任意兼容接口。"), presets));
      }
      if (profile) identity.push(card(tr("Name", "名称"), "", profileName));
      const forNew = profile && !profile.id ? [card(tr("Use for new conversations", "用于新会话"), "",
        toggle(false, (on) => { makeDefault = on; }, tr("Use for new conversations", "用于新会话")))] : [];
      // A key means nothing to a ChatGPT sign-in or to a local server without authentication.
      const showKey = () => {
        keyCard.hidden = provider.value === "copilot" || (Boolean(profile)
          && ["chatgpt", "none"].includes(authentication.value));
      };
      authentication.addEventListener("change", showKey);
      showKey();
      if (modelOnly) {
        body.replaceChildren(...identity, ...(checkCard ? [checkCard] : []), model, ...budgets, limitNote,
          effort, tierCard, keyCard, ...forNew, signInHint,
          disclosure(tr("Endpoint and authentication", "接口与认证"), ...connection, ...requestFields),
          disclosure(tr("Per-model overrides", "单模型覆盖"), modelOptions),
          actions("", ...(options.footer || []), save));
      }
      if (profile && !profile.id && profile.preset === "custom") body.querySelector("details").open = true;
      void refreshLimits();
    },
    async agents(body, sid) {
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
            actions("", addAgent, button(tr("Cancel", "取消"), () => { modeUI = null; editDraft = null; draw(); }, "quiet-btn"), saveTeam),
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
    },
    async mcp(body) {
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

      const draw = () => {
        const nodes = [];
        const addBtn = button(tr("Add server", "添加服务"), () => {
          editing = { name: "", kind: "stdio", enabled: true, command: "", args: [], env: {}, cwd: "", url: "", headers: {} };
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
            const use = button(tr("Use preset", "使用模板"), () => {
              editing = {
                name: preset.name, kind: preset.kind, enabled: true,
                command: preset.command || "", args: [...(preset.args || [])],
                env: { ...(preset.env || {}) }, cwd: "", url: preset.url || "", headers: {},
              };
              mode = "editor"; draw();
            });
            c.append(w, use);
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
          area.input.placeholder = '{\n  "mcpServers": {\n    "fetch": { "command": "uvx", "args": ["mcp-server-fetch"] }\n  }\n}';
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
          sheet.append(el("h3", "", tr("Import MCP JSON (Claude / Cursor compatible)", "导入 MCP JSON（兼容 Claude / Cursor 格式）")),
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
                : { command: cmdBox.value.trim(), args: parsedArgs, env: envEd.read(), cwd: cwdBox.value.trim() || null }),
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
                card(tr("HTTP Headers", "HTTP 请求头"), tr("Supports ${ENV_VAR} placeholders.", "支持 ${环境变量} 占位符。"), hdrEd.wrap)]
              : [card(tr("Command", "启动命令"), "npx, uvx, node, python…", cmdBox),
                card(tr("Arguments", "命令参数"), tr("Space-separated arguments.", "空格分隔的参数列表。"), argsBox),
                card(tr("Working directory", "工作目录"), tr("Optional", "可选"), cwdBox),
                card(tr("Environment variables", "环境变量"), tr("Supports ${ENV_VAR} placeholders.", "支持 ${环境变量} 占位符。"), envEd.wrap)]),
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
            const badge = el("span", `mcp-badge ${srv.kind}`, srv.kind === "http" ? "HTTP" : "Stdio");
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
    },
    async skills(body, sid) {
      let data = await request("skills", sid ? { session: sid } : {});
      if (!active(body)) return;
      let query = "", scope = "all", previewMode = false, showTemplates = false, showRemote = false, editing = false;
      let importedSource = "";
      const about = (words) => ((words || "").match(/^description:\s*["']?(.+?)["']?\s*$/m) || [])[1] || "";
      const name = textBox("", "text", "release-notes");
      const desc = textBox("", "text", tr("Short description of when to use this skill", "简述适用场景，便于模型自动匹配"));
      const content = field("SKILL.md", "", "textarea");
      name.setAttribute("aria-label", tr("Skill name", "技能名称"));
      desc.setAttribute("aria-label", tr("Description", "技能描述"));
      content.input.rows = 14;
      content.input.placeholder = "---\nname: release-notes\ndescription: Write release notes from the git log\n---\n";
      const previewPane = el("div", "skill-preview md");
      previewPane.hidden = true;
      const syncFrontmatter = () => {
        const n = name.value.trim(), d = desc.value.trim();
        let text = content.input.value;
        if (/^---\r?\n[\s\S]*?\r?\n---/.test(text)) {
          text = text.replace(/^(---\r?\n)([\s\S]*?)(\r?\n---)/, (_, a, mid, b) => {
            let out = mid;
            if (n) out = /^name:/m.test(out) ? out.replace(/^name:.*$/m, `name: ${n}`) : `name: ${n}\n${out}`;
            if (d) out = /^description:/m.test(out) ? out.replace(/^description:.*$/m, `description: ${d}`) : `${out}\ndescription: ${d}`;
            return a + out.trim() + b;
          });
          content.input.value = text;
        } else if (n || d) {
          content.input.value = `---\nname: ${n || "my-skill"}\ndescription: ${d}\n---\n\n${text}`;
        }
      };
      desc.addEventListener("change", syncFrontmatter);
      const sheet = el("div", "settings-block skill-editor transfer-sheet");
      sheet.hidden = true;
      const updatePreview = () => {
        previewPane.hidden = !previewMode;
        content.wrap.hidden = previewMode;
        if (previewMode) {
          const bodyMd = content.input.value.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, "");
          previewPane.innerHTML = typeof renderMarkdown === "function" ? renderMarkdown(bodyMd) : "";
          if (!previewPane.innerHTML) previewPane.textContent = bodyMd;
        }
      };
      const sourceNote = el("div", "mcp-test-ok");
      sourceNote.hidden = true;
      const edit = (skill, asCopy = false, remoteUrl = "") => {
        name.value = skill ? (asCopy ? `${skill.name}-copy` : skill.name) : "";
        content.input.value = skill ? skill.text : "";
        desc.value = skill ? (skill.description || about(skill.text)) : "";
        importedSource = remoteUrl || "";
        sourceNote.hidden = !importedSource;
        sourceNote.textContent = importedSource
          ? tr(`Fetched from ${importedSource}. Review carefully before saving.`,
            `已从 ${importedSource} 拉取。请仔细审阅内容后再点击保存。`) : "";
        editing = Boolean(skill && !asCopy);
        previewMode = false;
        showTemplates = false;
        showRemote = false;
        sheet.hidden = false;
        updatePreview();
        drawList();
        (skill && !asCopy ? content.input : name).focus();
      };
      const upload = el("input"); upload.type = "file"; upload.accept = ".md,text/markdown"; upload.hidden = true;
      upload.setAttribute("aria-label", "Import SKILL.md");
      upload.addEventListener("change", guard(async () => {
        const file = upload.files[0]; if (!file) return;
        if (file.size > 1e6) throw new Error("Skill files are limited to 1 MB.");
        edit(null);
        content.input.value = await file.text();
        name.value = (about(content.input.value) && (content.input.value.match(/^name:\s*(.+)$/m) || [])[1]?.trim())
          || file.name.replace(/\.md$/i, "").replace(/^SKILL$/i, "");
        desc.value = about(content.input.value);
        upload.value = "";
      }));
      const modeSwitch = seg([["source", tr("Source", "源码")], ["preview", tr("Preview", "预览")]], "source", (v) => {
        previewMode = v === "preview"; updatePreview();
      });
      const nameRow = card(tr("Name", "名称"), tr("Letters, digits and dashes", "字母、数字和连字符"), name);
      const descRow = card(tr("Description", "描述"), tr("Synced to YAML frontmatter.", "自动同步至 YAML 头部描述。"), desc);
      sheet.append(heading(tr("Write a skill", "编写技能"), modeSwitch), sourceNote, nameRow, descRow, content.wrap, previewPane,
        actions(tr("Review a skill before you save it: conversations follow it.", "保存前请检查：会话会照做。"),
          button(tr("Cancel", "取消"), () => { sheet.hidden = true; }, "quiet-btn"),
          button(tr("Save skill", "保存技能"), async () => {
            const targetName = name.value.trim();
            const exists = data.items.some((s) => s.scope === "user" && s.name === targetName);
            if (exists && !editing && !await danger("Replace skill?", "New conversations can discover these "
              + "instructions.", "Replace")) return;
            await post("skill", { name: targetName, text: content.input.value, replace: editing || exists });
            data = await request("skills", sid ? { session: sid } : {});
            sheet.hidden = true; drawList(); toast("Skill saved");
          }, "ink")));

      const searchBox = textBox("", "search", tr("Filter skills…", "搜索技能名称或描述…"));
      const scopeSel = select([["all", tr("All skills", "全部技能")], ["user", tr("User skills", "用户技能")],
        ["project", tr("Project skills", "项目技能")]], scope, (v) => { scope = v; drawList(); });
      searchBox.addEventListener("input", () => { query = searchBox.value.trim().toLowerCase(); drawList(); });
      const filterBar = el("div", "usage-billing-bar");
      filterBar.append(searchBox, scopeSel);
      const templatesHost = el("div");
      const remoteHost = el("div");
      const listHost = el("div");

      const drawList = () => {
        remoteHost.replaceChildren();
        if (showRemote) {
          const box = el("div", "settings-block transfer-sheet");
          const urlBox = textBox("", "text",
            "https://github.com/owner/repo/blob/main/skills/my-skill/SKILL.md");
          urlBox.setAttribute("aria-label", tr("GitHub or SKILL.md URL", "GitHub 链接或 SKILL.md 地址"));
          const fetchBtn = button(tr("Fetch & review", "拉取并审阅"), async () => {
            if (!urlBox.value.trim()) { urlBox.focus(); return; }
            const got = await post("skill-fetch", { url: urlBox.value.trim() });
            edit({ name: got.name, description: got.description, text: got.text }, false, got.source_url);
            toast(tr("Skill fetched for review", "已拉取技能，请审阅后保存"));
          }, "ink");
          urlBox.addEventListener("keydown", (e) => { if (e.key === "Enter") fetchBtn.click(); });
          box.append(
            heading(tr("Import skill from GitHub / URL", "从 GitHub / URL 导入技能"),
              button(tr("Close", "关闭"), () => { showRemote = false; drawList(); }, "quiet-btn")),
            card(tr("Source link or shorthand", "链接或仓库简写"),
              tr("Supports GitHub blob/tree links, owner/repo/path, or HTTPS SKILL.md URLs. Nothing is saved until you review it.",
                "支持 GitHub 文件/目录链接、owner/repo/子路径 简写或 HTTPS SKILL.md 地址；仅拉取至编辑器审阅，不会自动写入。"),
              urlBox),
            actions("", fetchBtn),
          );
          remoteHost.append(box);
        }
        templatesHost.replaceChildren();
        if (showTemplates) {
          const grid = el("div", "preset-grid");
          for (const tpl of data.templates || []) {
            const c = el("div", "card preset-card");
            const w = el("div", "what");
            w.append(el("b", "", tr(tpl.label, tpl.label_zh)), el("span", "", tr(tpl.description, tpl.description_zh)));
            c.append(w, button(tr("Use template", "套用模板"), () => edit({ name: tpl.name, description: tpl.description, text: tpl.text }, false)));
            grid.append(c);
          }
          const box = el("div", "settings-block transfer-sheet");
          box.append(heading(tr("Skill templates", "技能起始模板"),
            button(tr("Close", "关闭"), () => { showTemplates = false; drawList(); }, "quiet-btn")), grid);
          templatesHost.append(box);
        }
        const filtered = data.items.filter((s) => {
          if (scope !== "all" && s.scope !== scope) return false;
          if (query && !(`${s.name} ${s.description || ""}`.toLowerCase().includes(query))) return false;
          return true;
        });
        const rows = filtered.map((skill) => {
          const badge = el("span", `mcp-badge ${skill.scope === "project" ? "http" : "stdio"}`,
            skill.scope === "project" ? tr("Project", "项目") : tr("User", "用户"));
          const sw = toggle(skill.enabled !== false, async (on) => {
            await post("skill", { operation: "toggle", name: skill.name, enabled: on });
            data = await request("skills", sid ? { session: sid } : {});
            drawList();
            toast(on ? tr(`${skill.name} enabled`, `已启用技能 ${skill.name}`)
              : tr(`${skill.name} disabled`, `已停用技能 ${skill.name}`));
          }, skill.name);
          const exportBtn = button(tr("Export", "导出"), () => {
            const blob = new Blob([skill.text], { type: "text/markdown;charset=utf-8" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url; a.download = `${skill.name}-SKILL.md`; a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
          });
          const controls = [badge, sw];
          if (skill.editable !== false) {
            controls.push(button(tr("Edit", "编辑"), () => edit(skill, false)));
            controls.push(exportBtn);
            controls.push(button(tr("Remove…", "移除…"), async () => {
              if (await danger("Remove skill?", skill.name, "Remove")) {
                await post("skill", { name: skill.name, remove: true, confirm: true });
                data = await request("skills", sid ? { session: sid } : {});
                drawList();
              }
            }, "danger"));
          } else {
            controls.push(button(tr("Copy to user", "复制到用户技能"), () => edit(skill, true)));
            controls.push(exportBtn);
          }
          const r = card(skill.name, skill.description || about(skill.text) || short(skill.path), ...controls);
          if (skill.enabled === false) r.classList.add("is-disabled");
          return r;
        });
        listHost.replaceChildren(...(rows.length ? rows : [el("div", "card empty",
          tr("No skills match. Write one, pick a template, or import a SKILL.md.",
            "暂无匹配的技能。可以新建、套用模板或导入 SKILL.md。"))]));
      };
      drawList();
      body.replaceChildren(
        heading(tr("Your skills", "技能管理"),
          button(tr("From GitHub", "从 GitHub 导入"), () => { showRemote = !showRemote; showTemplates = false; drawList(); }),
          button(tr("Templates", "模板库"), () => { showTemplates = !showTemplates; showRemote = false; drawList(); }),
          button(tr("Import…", "导入…"), () => upload.click()),
          button(tr("New skill", "新建技能"), () => edit(null), "ink")),
        filterBar, remoteHost, templatesHost, listHost, upload, sheet,
      );
    },
    async commands(body, sid) {
      const loc = sid ? { session: sid } : view.cwd ? { folder: view.cwd } : {};
      let data = await request("commands-ui", loc);
      if (!active(body)) return;
      let scope = "all", query = "", showTemplates = false, editing = null;
      const draw = () => {
        if (!active(body)) return;
        const nodes = [];
        const filterBar = el("div", "usage-billing-bar");
        const scopeSeg = seg([
          ["all", tr("All", "全部")],
          ["user", tr("User", "用户")],
          ["project", tr("Project", "项目")],
          ["builtin", tr("Built-in", "内置")],
        ], scope, (v) => { scope = v; draw(); });
        const searchBox = textBox(query, "search", tr("Filter slash commands…", "搜索快捷指令…"));
        searchBox.addEventListener("input", () => { query = searchBox.value.trim().toLowerCase(); draw(); });
        filterBar.append(scopeSeg, searchBox);

        nodes.push(heading(tr("Slash commands", "快捷指令管理"),
          button(tr("Templates", "中文模板库"), () => { showTemplates = !showTemplates; editing = null; draw(); }),
          button(tr("New command", "新建指令"), () => {
            showTemplates = false;
            editing = { name: "", scope: "user", description: "", body: "", sample: "" };
            draw();
          }, "ink")), filterBar);

        if (showTemplates) {
          const grid = el("div", "preset-grid");
          for (const tpl of data.templates || []) {
            const c = el("div", "card preset-card");
            const w = el("div", "what");
            w.append(el("b", "", `/${tpl.name} · ${tr(tpl.label, tpl.label_zh)}`),
              el("span", "", tr(tpl.description, tpl.description_zh)));
            c.append(w, button(tr("Use template", "套用模板"), () => {
              showTemplates = false;
              editing = { name: tpl.name, scope: "user", description: tr(tpl.description, tpl.description_zh),
                body: tpl.body, sample: "" };
              draw();
            }));
            grid.append(c);
          }
          const box = el("div", "settings-block transfer-sheet");
          box.append(heading(tr("Starter templates", "中文开发指令模板库"),
            button(tr("Close", "关闭"), () => { showTemplates = false; draw(); }, "quiet-btn")), grid);
          nodes.push(box);
        }

        if (editing) {
          const form = el("div", "settings-block transfer-sheet");
          const nameIn = textBox(editing.name, "text", "commit");
          const descIn = textBox(editing.description, "text",
            tr("Short description shown in / menu", "显示在 / 菜单中的简短说明"));
          const scopeOpts = [["user", tr("User (~/.freehand/commands)", "用户级（所有项目可用）")]];
          if (data.can_save_project) {
            scopeOpts.push(["project", tr("Project (.freehand/commands)", "项目级（仅当前项目）")]);
          }
          const scopeSel = select(scopeOpts, data.can_save_project ? editing.scope : "user",
            (v) => { editing.scope = v; });
          const bodyField = field(tr("Prompt body (supports $ARGUMENTS)", "指令正文（支持 $ARGUMENTS 占位符）"),
            editing.body, "textarea");
          bodyField.input.rows = 7;
          const insertArg = button(tr("Insert $ARGUMENTS", "插入 $ARGUMENTS"), () => {
            const inp = bodyField.input;
            const s = inp.selectionStart ?? inp.value.length, e = inp.selectionEnd ?? inp.value.length;
            inp.value = inp.value.slice(0, s) + "$ARGUMENTS" + inp.value.slice(e);
            inp.focus();
            updatePreview();
          });
          const sampleIn = textBox(editing.sample || "", "text",
            tr("Sample arguments for preview…", "输入示例参数预览展开效果…"));
          const previewPre = el("pre", "mcp-call-out");
          const updatePreview = () => {
            const raw = bodyField.input.value;
            const args = sampleIn.value.trim();
            const out = raw.includes("$ARGUMENTS") ? raw.replaceAll("$ARGUMENTS", args).trim()
              : (args ? `${raw.trimEnd()}\n\n${args}` : raw.trim());
            previewPre.textContent = out || tr("(empty)", "（空）");
          };
          bodyField.input.addEventListener("input", updatePreview);
          sampleIn.addEventListener("input", updatePreview);
          updatePreview();
          form.append(
            heading(editing.name ? `/${editing.name}` : tr("New slash command", "新建斜杠指令"),
              insertArg,
              button(tr("Close", "关闭"), () => { editing = null; draw(); }, "quiet-btn")),
            card(tr("Command name", "指令名（不含 /）"),
              tr("Letters, digits, _ and - (e.g. commit, fix-test).", "仅支持小写字母、数字、_ 和 -。"), nameIn),
            card(tr("Scope", "作用域"), "", scopeSel),
            card(tr("Description", "说明"), "", descIn),
            bodyField.wrap,
            card(tr("Expansion preview", "参数展开预览"), "", sampleIn),
            previewPre,
            actions("", button(tr("Cancel", "取消"), () => { editing = null; draw(); }),
              button(tr("Save command", "保存指令"), async () => {
                data = await post("command-ui", {
                  ...loc, operation: "save", scope: scopeSel.value, name: nameIn.value,
                  description: descIn.value, body: bodyField.input.value,
                });
                editing = null;
                if (typeof loadCommands === "function") void loadCommands();
                draw();
                toast(tr("Slash command saved", "快捷指令已保存"));
              }, "ink")),
          );
          nodes.push(form);
        }

        const filtered = (data.items || []).filter((c) => {
          if (scope !== "all" && c.scope !== scope) return false;
          const localDesc = window.freehandTranslate ? window.freehandTranslate(c.description || "") : "";
          if (query && !(`${c.name} ${c.description || ""} ${localDesc}`.toLowerCase().includes(query))) return false;
          return true;
        });
        if (!filtered.length) {
          nodes.push(el("div", "card empty", tr("No commands match. Pick a template or create one.",
            "暂无匹配的快捷指令。可套用模板或新建一条。")));
        } else {
          for (const cmd of filtered) {
            const scopeTag = el("span", `mcp-badge ${cmd.scope === "project" ? "http" : ""}`,
              cmd.scope === "project" ? tr("Project", "项目")
                : cmd.scope === "builtin" ? tr("Built-in", "内置") : tr("User", "用户"));
            const useBtn = button(tr("Use in input", "填入输入框"), () => {
              if (dialog.open) dialog.close();
              setInput(`/${cmd.name} `);
              grow();
              input.focus();
            });
            const controls = [scopeTag, useBtn];
            if (cmd.editable) {
              controls.push(button(tr("Edit", "编辑"), () => {
                showTemplates = false;
                editing = { name: cmd.name, scope: cmd.scope, description: cmd.description || "",
                  body: cmd.body || "", sample: "" };
                draw();
              }));
              controls.push(button(tr("Remove…", "移除…"), async () => {
                if (await danger("Remove slash command?", `/${cmd.name}`, "Remove")) {
                  data = await post("command-ui", { ...loc, operation: "delete", scope: cmd.scope, name: cmd.name });
                  if (typeof loadCommands === "function") void loadCommands();
                  draw();
                  toast(tr(`/${cmd.name} removed`, `已移除 /${cmd.name}`));
                }
              }, "danger"));
            } else {
              controls.push(button(tr("Copy to user", "复制为自定义"), () => {
                showTemplates = false;
                editing = { name: `${cmd.name}-custom`, scope: "user", description: cmd.description || "",
                  body: cmd.body || "", sample: "" };
                draw();
              }));
            }
            nodes.push(card(`/${cmd.name}`, cmd.description || short(cmd.path || ""), ...controls));
          }
        }
        body.replaceChildren(...nodes);
      };
      draw();
    },
    async hooks(body) {
      let data = await request("safety-hooks");
      if (!active(body)) return;
      let editingRule = null, editingWebhook = null, editingHookEvent = "";
      const draw = () => {
        if (!active(body)) return;
        const nodes = [];

        // 1. Live command dry-run tester
        const testCmd = textBox("", "text", tr("Try a command, e.g. git push --force origin main",
          "输入命令试测，如 git push --force origin main"));
        testCmd.className = "guardrail-test-input";
        const verdict = el("div", "guardrail-verdict");
        const runTest = async () => {
          const cmd = testCmd.value.trim();
          if (!cmd) { testCmd.focus(); return; }
          const res = await post("safety-dry-run", { command: cmd });
          if (!active(body)) return;
          verdict.className = `guardrail-verdict ${res.blocked ? "blocked" : "allowed"}`;
          const hookNote = res.pre_bash_shell_hooks
            ? tr(` (${res.pre_bash_shell_hooks} custom pre_bash hook(s) also configured)`,
              `（另外配置了 ${res.pre_bash_shell_hooks} 个自定义 pre_bash 脚本）`) : "";
          verdict.textContent = res.blocked
            ? `${tr("BLOCKED", "已拦截")} · ${tr(res.rule_name, res.rule_name_zh)}: ${res.reason}`
            : `${tr("ALLOWED", "允许执行")}${hookNote}`;
        };
        const testBtn = button(tr("Test command", "测试命令"), runTest, "ink");
        testCmd.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); testBtn.click(); } });
        const testRow = el("div", "guardrail-test-row");
        testRow.append(testCmd, testBtn);
        const testBox = el("div", "settings-block transfer-sheet");
        testBox.append(heading(tr("Command dry-run tester", "命令试测（不执行）")),
          text(tr("Check whether a shell or PowerShell command would be blocked by your guardrails.",
            "检验一条 Shell / PowerShell 命令是否会被当前护栏拦截，不会实际运行命令。")),
          testRow, verdict);
        nodes.push(testBox);

        // 2. Built-in safety guardrails
        nodes.push(heading(tr("Built-in safety guardrails", "内置安全护栏"),
          button(tr("Enable recommended", "一键开启推荐"), async () => {
            data = await post("safety-guardrails", { operation: "enable-recommended" });
            draw();
            toast(tr("Recommended guardrails enabled", "已开启推荐安全护栏"));
          }, "ink"),
          button(tr("Disable all", "全部关闭"), async () => {
            data = await post("safety-guardrails", { operation: "disable-all" });
            draw();
            toast(tr("All built-in guardrails disabled", "已关闭全部内置护栏"));
          })));
        for (const p of data.presets || []) {
          const badge = p.recommended ? el("span", "mcp-badge http", tr("Recommended", "推荐")) : null;
          const sw = toggle(Boolean(p.enabled), async (on) => {
            data = await post("safety-guardrails", { operation: "toggle-preset", id: p.id, enabled: on });
            draw();
            toast(on ? tr(`${p.name} enabled`, `已开启：${p.name_zh}`)
              : tr(`${p.name} disabled`, `已关闭：${p.name_zh}`));
          }, tr(p.name, p.name_zh));
          const c = card(tr(p.name, p.name_zh), tr(p.description, p.description_zh),
            ...(badge ? [badge, sw] : [sw]));
          if (!p.enabled) c.classList.add("is-disabled");
          nodes.push(c);
        }

        // 3. Custom guardrail rules
        nodes.push(heading(tr("Custom command block rules", "自定义拦截规则"),
          button(tr("Add rule", "新增规则"), () => {
            editingRule = { id: "", name: "", pattern: "", is_regex: false, message: "", enabled: true };
            draw();
          }, "ink")));
        if (editingRule) {
          const form = el("div", "settings-block transfer-sheet");
          const nameIn = textBox(editingRule.name, "text", tr("e.g. Block prod deploy", "如：禁止部署生产环境"));
          const patIn = textBox(editingRule.pattern, "text", tr("Substring or regex pattern", "关键字或正则表达式"));
          const msgIn = textBox(editingRule.message, "text",
            tr("Optional refusal reason shown to the model", "可选：拦截后返回给模型的说明"));
          let isRegex = Boolean(editingRule.is_regex);
          const rxToggle = toggle(isRegex, (on) => { isRegex = on; }, tr("Regular expression", "正则表达式"));
          form.append(
            heading(editingRule.id ? tr("Edit custom rule", "编辑自定义规则") : tr("New custom rule", "新增自定义规则"),
              button(tr("Close", "关闭"), () => { editingRule = null; draw(); }, "quiet-btn")),
            card(tr("Rule name", "规则名称"), "", nameIn),
            card(tr("Match pattern", "匹配模式"), tr("Case-insensitive substring or regex.", "不区分大小写匹配。"), patIn),
            card(tr("Use regex", "启用正则匹配"), "", rxToggle),
            card(tr("Refusal message", "拦截说明"), "", msgIn),
            actions("", button(tr("Cancel", "取消"), () => { editingRule = null; draw(); }),
              button(tr("Save rule", "保存规则"), async () => {
                data = await post("safety-guardrails", {
                  operation: "save-custom", id: editingRule.id, name: nameIn.value,
                  pattern: patIn.value, is_regex: isRegex, message: msgIn.value, enabled: editingRule.enabled,
                });
                editingRule = null;
                draw();
                toast(tr("Custom rule saved", "自定义规则已保存"));
              }, "ink")),
          );
          nodes.push(form);
        }
        const customRules = data.custom_rules || [];
        if (!customRules.length) {
          nodes.push(el("div", "card empty", tr("No custom rules yet.", "暂无自定义拦截规则。")));
        } else {
          for (const rule of customRules) {
            const tag = el("span", "mcp-badge", rule.is_regex ? "Regex" : tr("Text", "文本"));
            const sw = toggle(rule.enabled !== false, async (on) => {
              data = await post("safety-guardrails", { operation: "toggle-custom", id: rule.id, enabled: on });
              draw();
            }, rule.name);
            const c = card(rule.name, `${rule.pattern}${rule.message ? ` · ${rule.message}` : ""}`,
              tag, sw,
              button(tr("Edit", "编辑"), () => { editingRule = { ...rule }; draw(); }),
              button(tr("Remove…", "移除…"), async () => {
                data = await post("safety-guardrails", { operation: "delete-custom", id: rule.id });
                draw();
                toast(tr("Rule removed", "已移除规则"));
              }, "danger"));
            if (rule.enabled === false) c.classList.add("is-disabled");
            nodes.push(c);
          }
        }

        // 4. Post-turn webhooks (Feishu / WeCom / DingTalk / Generic)
        const KIND_LABELS = { feishu: tr("Feishu", "飞书"), wecom: tr("WeCom", "企业微信"),
          dingtalk: tr("DingTalk", "钉钉"), generic: tr("Generic JSON", "通用 JSON") };
        nodes.push(heading(tr("Task completion webhooks", "任务完成 Webhook 通知"),
          button(tr("Add webhook", "添加通知"), () => {
            editingWebhook = { id: "", name: "", kind: "feishu", url: "", min_duration_s: 30, enabled: true };
            draw();
          }, "ink")));
        if (editingWebhook) {
          const wf = el("div", "settings-block transfer-sheet");
          const wName = textBox(editingWebhook.name, "text", tr("e.g. Feishu Dev Bot", "如：飞书开发通知群"));
          const wKind = select([["feishu", KIND_LABELS.feishu], ["wecom", KIND_LABELS.wecom],
            ["dingtalk", KIND_LABELS.dingtalk], ["generic", KIND_LABELS.generic]], editingWebhook.kind || "feishu");
          const wUrl = textBox("", "url", editingWebhook.id
            ? tr("Leave blank to keep saved URL", "留空则保留已保存的 Webhook 地址")
            : "https://open.feishu.cn/open-apis/bot/v2/hook/...");
          const wMin = textBox(String(editingWebhook.min_duration_s ?? 30), "number", "30");
          wf.append(
            heading(editingWebhook.id ? tr("Edit webhook", "编辑 Webhook") : tr("New webhook", "添加 Webhook"),
              button(tr("Close", "关闭"), () => { editingWebhook = null; draw(); }, "quiet-btn")),
            card(tr("Name", "名称"), "", wName),
            card(tr("Provider", "通知渠道"), "", wKind),
            card(tr("Webhook URL", "回调地址"), tr("HTTPS only (or localhost). Stored locally and masked in UI.",
              "仅支持 HTTPS（或本机回环地址），本地保存且界面脱敏显示。"), wUrl),
            card(tr("Minimum turn duration", "最短耗时阈值"),
              tr("Only notify when a turn lasts at least N seconds (0 = always).",
                "仅当单轮任务耗时达到该秒数才推送（0 表示每次都通知）。"), unit(wMin, "s")),
            actions("", button(tr("Cancel", "取消"), () => { editingWebhook = null; draw(); }),
              button(tr("Save webhook", "保存通知"), async () => {
                data = await post("safety-webhook", {
                  operation: "save", id: editingWebhook.id, name: wName.value, kind: wKind.value,
                  url: wUrl.value, min_duration_s: Number(wMin.value || 0), enabled: editingWebhook.enabled,
                });
                editingWebhook = null;
                draw();
                toast(tr("Webhook saved", "Webhook 已保存"));
              }, "ink")),
          );
          nodes.push(wf);
        }
        const hooksList = data.webhooks || [];
        if (!hooksList.length) {
          nodes.push(el("div", "card empty", tr("No webhooks configured. Add Feishu, WeCom, DingTalk or JSON webhooks.",
            "暂无通知配置。可接入飞书、企业微信、钉钉或通用 JSON Webhook，长任务完成后自动提醒。")));
        } else {
          for (const wh of hooksList) {
            const badge = el("span", "mcp-badge http", KIND_LABELS[wh.kind] || wh.kind);
            const sw = toggle(wh.enabled !== false, async (on) => {
              data = await post("safety-webhook", { operation: "toggle", id: wh.id, enabled: on });
              draw();
            }, wh.name);
            const detail = `${wh.url_masked} · ≥ ${wh.min_duration_s}s`;
            const c = card(wh.name, detail, badge, sw,
              button(tr("Test", "测试发送"), async () => {
                const res = await post("safety-webhook-test", { id: wh.id });
                toast(res.ok ? tr(`Test sent (${res.detail})`, `测试通知已发送（${res.detail}）`)
                  : tr(`Test failed: ${res.detail}`, `测试发送失败：${res.detail}`));
              }),
              button(tr("Edit", "编辑"), () => { editingWebhook = { ...wh, url: "" }; draw(); }),
              button(tr("Remove…", "移除…"), async () => {
                data = await post("safety-webhook", { operation: "delete", id: wh.id });
                draw();
                toast(tr("Webhook removed", "已移除通知"));
              }, "danger"));
            if (wh.enabled === false) c.classList.add("is-disabled");
            nodes.push(c);
          }
        }

        // 5. Raw lifecycle shell hooks (advanced, compatible with ~/.freehand/config.json hooks)
        const hookNodes = [text(tr("Advanced shell commands from ~/.freehand/config.json. "
          + "Each receives a JSON event on stdin; a non-zero pre_bash exit blocks the command.",
          "高级自定义脚本（保存在 ~/.freehand/config.json）。"
          + "每次触发会通过 stdin 传入 JSON 事件；pre_bash 返回非零退出码即可拦截命令。"))];
        const EVENT_LABELS = {
          on_session_start: tr("Session start (on_session_start)", "会话启动（on_session_start）"),
          pre_bash: tr("Before bash command (pre_bash)", "命令执行前（pre_bash · 可拦截）"),
          post_bash: tr("After bash command (post_bash)", "命令执行后（post_bash）"),
          post_turn: tr("After turn finishes (post_turn)", "任务轮结束后（post_turn）"),
        };
        for (const ev of data.events || []) {
          const entries = (data.hooks || {})[ev] || [];
          hookNodes.push(heading(EVENT_LABELS[ev] || ev, button(tr("Add script", "添加脚本"), () => {
            editingHookEvent = editingHookEvent === ev ? "" : ev;
            draw();
          })));
          if (editingHookEvent === ev) {
            const cmdIn = textBox("", "text", tr("e.g. python C:\\hooks\\audit.py", "如：python C:\\hooks\\audit.py"));
            const tIn = textBox("15", "number", "15");
            const box = el("div", "transfer-sheet");
            box.append(card(tr("Command", "脚本命令"), "", cmdIn),
              card(tr("Timeout", "超时时间"), "", unit(tIn, "s")),
              actions("", button(tr("Cancel", "取消"), () => { editingHookEvent = ""; draw(); }),
                button(tr("Add", "添加"), async () => {
                  data = await post("safety-hook", {
                    operation: "save", event: ev, command: cmdIn.value, timeout_s: Number(tIn.value || 15),
                  });
                  editingHookEvent = "";
                  draw();
                  toast(tr("Hook added", "Hook 脚本已添加"));
                }, "ink")));
            hookNodes.push(box);
          }
          if (!entries.length) {
            hookNodes.push(el("div", "card empty", tr("None configured.", "未配置脚本。")));
          } else {
            entries.forEach((entry, index) => {
              hookNodes.push(card(entry.command, `${tr("Timeout", "超时")}: ${entry.timeout_s}s`,
                button(tr("Remove", "移除"), async () => {
                  data = await post("safety-hook", { operation: "delete", event: ev, index });
                  draw();
                  toast(tr("Hook removed", "已移除 Hook"));
                }, "danger")));
            });
          }
        }
        nodes.push(disclosure(tr("Lifecycle shell hooks (advanced)", "生命周期脚本 Hooks（高级）"), ...hookNodes));
        body.replaceChildren(...nodes);
      };
      draw();
    },
    async appearance(body) {
      body.replaceChildren();
      // the theme is kept by the server (every page and window shares it); the rest below is this browser's
      const themeNow = ["light", "dark"].includes(document.documentElement.dataset.theme)
        ? document.documentElement.dataset.theme : "system";
      const change = (key, v) => { prefs[key] = v; keep("freehand.appearance", prefs); applyAppearance(); };
      const font = select([["system", tr("System", "系统")], ["serif", tr("Serif", "衬线")],
        ["mono", tr("Monospace", "等宽")]], prefs.font, (v) => change("font", v));
      // a size to pick from a list, as in the system's own settings, not a number to type and check
      const px = Math.min(22, Math.max(12, Number(prefs.size) || 14));
      const sizes = [...new Set([12, 13, 14, 15, 16, 17, 18, 20, 22, px])].sort((a, b) => a - b);
      const fontSize = select(sizes.map((n) => [String(n), `${n} px`]), String(px), (v) => change("size", Number(v)));
      const language = select([["en", "English"], ["zh", "简体中文"]], prefs.language, (v) => {
        change("language", v);
        open("appearance");
      });
      font.setAttribute("aria-label", "Font"); fontSize.setAttribute("aria-label", "Font size");
      language.setAttribute("aria-label", "Language");
      body.append(el("h3", "", tr("Appearance", "外观")),
        card(tr("Theme", "主题"), tr("System follows your computer's light or dark setting",
          "“系统”跟随电脑的浅色或深色设置"), seg([["system", tr("System", "系统"), "monitor"],
          ["light", tr("Light", "浅色"), "sun"], ["dark", tr("Dark", "深色"), "moon"]], themeNow, async (choice) => {
          applyTheme(choice);                           // at once, before the server has it
          try { await api("/api/settings", { key: "web_theme", value: choice, ...locationBody() }); }
          catch (err) { toast(err.message); }
          if (active(body)) open("appearance");
        })),
        card(tr("Density", "密度"), tr("Room between lines of lists and messages", "列表与消息的间距"),
          seg([["comfortable", tr("Comfortable", "舒适")], ["compact", tr("Compact", "紧凑")]], prefs.density,
            (v) => { change("density", v); open("appearance"); })),
        el("h3", "", tr("Text", "文字")),
        card(tr("Font", "字体"), tr("Of conversations and the message box", "用于对话与输入框"), font),
        card(tr("Font size", "字号"), "", fontSize),
        el("h3", "", tr("Language", "语言")),
        card(tr("Language", "语言"), tr("Of Freehand's own words; the model answers in yours", "界面语言；模型会用你的语言回答"),
          language));
    },
    async shortcuts(body) {
      body.replaceChildren();
      const bindings = recall("freehand.keybindings", {});
      for (const [id, fallback] of Object.entries(defaultKeys)) {
        const title = { new: tr("New conversation", "新建会话"), switcher: tr("Go anywhere", "快速跳转"),
          settings: tr("Settings", "设置"), sidebar: tr("Show or hide the sidebar", "显示或隐藏侧边栏"),
          terminal: tr("Terminal", "终端"), panel: tr("Side panel", "侧边面板"), files: tr("Files", "文件"),
          git: "Git", tasks: tr("Activity", "活动"), health: tr("About", "关于") }[id] || label(id);
        const bind = button(pretty(bindings[id] || fallback), () => {
          bind.textContent = tr("Press keys…", "请按键…");
          bind.classList.add("recording");
          recordingKey = true;
          const capture = (e) => {
            e.preventDefault(); e.stopImmediatePropagation();
            if (["Meta", "Control", "Alt", "Shift"].includes(e.key)) return;
            document.removeEventListener("keydown", capture, true);
            recordingKey = false;
            bind.classList.remove("recording");
            if (!active(body)) return;
            if (e.key === "Escape") { bind.textContent = pretty(bindings[id] || fallback); return; }
            const combo = chord(e);
            if (!(e.altKey || e.ctrlKey || e.metaKey) || e.key.length !== 1
              || ["Mod+Q", "Mod+W", "Mod+R", "Mod+L", "Mod+T", "Mod+C", "Mod+V", "Mod+X", "Mod+Z", "Mod+A"]
                .includes(combo)
              || Object.entries({ ...defaultKeys, ...bindings }).some(([k, v]) => k !== id && v === combo)) {
              toast("Choose a unique modified shortcut. Editing and system shortcuts are reserved.");
              bind.textContent = pretty(bindings[id] || fallback); return;
            }
            bindings[id] = combo; keep("freehand.keybindings", bindings); bind.textContent = pretty(combo); syncKeys();
          };
          document.addEventListener("keydown", capture, true);
        }, "keys-button");
        bind.dataset.combo = bindings[id] || fallback;
        bind.title = tr("Choose, then press the new keys. Esc keeps this one.", "点击后按下新的组合键，Esc 保持不变。");
        body.append(card(title, "", bind));
      }
      body.append(actions("", button(tr("Restore defaults", "恢复默认"), () => { keep("freehand.keybindings", {});
        syncKeys(); open("shortcuts"); }, "quiet-btn")));
    },
    async health(body) {
      const data = await request("health");
      if (!active(body)) return;
      const draftError = window.freehandStorage?.error;
      const help = [];
      help.push(card(tr("Diagnostics", "诊断信息"), tr("The service's state for a bug report, without your files or "
        + "keys", "用于反馈问题的服务状态，不含文件与密钥"), button(tr("Copy diagnostics", "复制诊断信息"),
        () => copy(JSON.stringify({ ...data, home: "[local user directory]", origin: location.origin,
          draft_error: window.freehandStorage?.error || null }, null, 2)))));
      help.push(card(tr("The message box", "输入框"), tr("What you are writing is saved as you type",
        "输入的内容会随时保存"), button(tr("Flush drafts", "立即保存草稿"), async () => {
        keepDraft(); saveDrafts(); await window.freehandStorage.flush(); toast(tr("Drafts saved", "草稿已保存"));
      }), button(tr("Export current draft", "导出当前草稿"), () => {
        const blob = new Blob([JSON.stringify({ text: input.value, files: view.files, images: view.images },
          null, 2)], { type: "application/json" });
        const link = el("a"); link.href = URL.createObjectURL(blob); link.download = "freehand-draft.json";
        link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 5000);
      })));
      if (desktop?.restartService) help.push(card(tr("Restart the service", "重启服务"), tr("Running turns stop a "
        + "restart. Terminals close; conversations and drafts are kept.", "运行中的任务会阻止重启。终端会关闭，会话与草稿"
        + "会保留。"), button(tr("Restart service…", "重启服务…"), async () => {
        if (await danger("Restart local service?", "Running agent tasks block restart. Local terminals will be "
          + "closed. Conversations and saved drafts are kept.", "Restart")) {
          keepDraft(); saveDrafts(); await window.freehandStorage.flush(); await desktop.restartService();
        }
      })));
      const gitTools = await window.freehandGitTools?.status().catch(() => null);
      if (!active(body)) return;
      const gitCard = gitTools?.supported ? card(tr("Git for undo", "Git（撤销功能所需）"),
        window.freehandGitTools.describe(gitTools), button(tr("Manage Git", "管理 Git"), async () => {
          await window.freehandGitTools.manage();
          if (active(body)) await open("health");
        }, "manage-git")) : card("Git", "", value(data.git ? tr("Available", "可用") : tr("Not found", "未找到")));
      if (desktop?.getDesktopPrefs) {
        if (window.freehandVoice) help.push(card(tr("Offline dictation", "离线语音输入"),
          tr("Chinese and English · sherpa-onnx · Audio stays on this device.",
            "中英文双语 · sherpa-onnx · 音频仅在本机处理。"),
          button(tr("Manage voice pack", "管理语音包"), window.freehandVoice.manage)));
        const dp = await desktop.getDesktopPrefs().catch(() => null);
        if (dp && active(body)) {
          help.push(card(tr("System tray", "系统托盘"),
            tr("Minimize to system tray instead of quitting when closing the window.",
              "关闭窗口时最小化到系统托盘，保持后台运行。"),
            toggle(Boolean(dp.minimizeToTray), async (on) => {
              await desktop.setDesktopPrefs({ minimizeToTray: on });
              toast(on ? tr("Close minimizes to tray", "已开启关闭时最小化到托盘")
                : tr("Close quits Freehand", "已设为关闭窗口时退出"));
            }, tr("Minimize to tray on close", "关闭窗口时最小化到托盘"))));
          const globalKey = select([
            ["", tr("Off", "关闭")],
            ["Alt+Space", "Alt+Space"],
            ["Ctrl+Alt+F", "Ctrl+Alt+F"],
            ["Ctrl+Shift+Space", "Ctrl+Shift+Space"],
          ], dp.globalToggleShortcut || "", async (value) => {
            const updated = await desktop.setDesktopPrefs({ globalToggleShortcut: value });
            if (!value) toast(tr("Global shortcut disabled", "已关闭全局唤起快捷键"));
            else if (updated.globalShortcutActive) toast(tr(`Global shortcut set: ${value}`, `全局唤起快捷键已启用：${value}`));
            else toast(tr(`Could not register ${value} (already in use by another app)`,
              `${value} 已被其他应用占用，请换用其他组合键`));
          });
          globalKey.setAttribute("aria-label", tr("Global show/hide shortcut", "全局唤起快捷键"));
          const keyNote = dp.globalToggleShortcut
            ? (dp.globalShortcutActive ? tr("Press anywhere to show or hide Freehand.", "在任意界面按下即可唤出或隐藏窗口（已生效）。")
              : tr("Selected shortcut is busy in another app.", "当前快捷键可能已被其他软件占用，可换用其他组合。"))
            : tr("Summon or hide Freehand from any app.", "在任意应用中一键唤出或隐藏 Freehand 窗口。");
          help.push(card(tr("Global shortcut", "全局唤起快捷键"), keyNote, globalKey));
          if (dp.captureShortcut !== undefined) {
            const capKey = select([
              ["", tr("Off", "关闭")],
              ["Alt+Shift+S", "Alt+Shift+S"],
              ["Ctrl+Shift+A", "Ctrl+Shift+A"],
              ["Ctrl+Alt+S", "Ctrl+Alt+S"],
            ], dp.captureShortcut || "", async (value) => {
              const updated = await desktop.setDesktopPrefs({ captureShortcut: value });
              if (!value) toast(tr("Global snip shortcut disabled", "已关闭全局截屏快捷键"));
              else if (updated.captureShortcutActive) toast(tr(`Global snip shortcut set: ${value}`,
                `全局截屏快捷键已启用：${value}`));
              else toast(tr(`Could not register ${value} (already in use by another app)`,
                `${value} 已被其他应用占用，请换用其他组合键`));
            });
            capKey.setAttribute("aria-label", tr("Global snip shortcut", "全局截屏快捷键"));
            const capNote = dp.captureShortcut
              ? (dp.captureShortcutActive
                ? tr("Snip, annotate/mosaic, and attach directly to draft.",
                  "随时框选截屏、红框/箭头标注或马赛克打码并直传草稿（已生效）。")
                : tr("Selected snip shortcut is busy in another app.",
                  "当前截屏快捷键已被其他软件占用，可换用其他组合。"))
              : tr("Trigger region screenshot and annotation from any app.", "在任意界面一键区域截屏并标注入稿。");
            help.push(card(tr("Global snip shortcut", "全局截屏快捷键"), capNote, capKey));
          }
          const channel = select([["preview", tr("Preview", "预览版")], ["stable", tr("Stable", "稳定版")]],
            dp.updateChannel || "preview", async (value) => {
              await desktop.setDesktopPrefs({ updateChannel: value });
              toast(tr("Update channel saved", "更新通道已保存"));
            });
          channel.setAttribute("aria-label", tr("Update channel", "更新通道"));
          help.push(card(tr("Automatic updates", "自动检查更新"),
            tr("Check for new versions at startup and periodically in the background.",
              "启动时及后台定期检查新版本更新。"),
            channel,
            toggle(dp.autoCheckUpdates !== false, async (on) => {
              await desktop.setDesktopPrefs({ autoCheckUpdates: on });
              toast(on ? tr("Automatic update checks enabled", "已开启自动检查更新")
                : tr("Automatic update checks disabled", "已关闭自动检查更新"));
            }, tr("Automatic updates", "自动检查更新"))));
        }
      }
      if (desktop?.checkUpdates) help.push(card(tr("Updates", "更新"), "", button(tr("Check for updates", "检查更新"),
        async () => { const result = await desktop.checkUpdates(); toast(result.message); })));
      const config = card(tr("Configuration", "配置"), data.config_ok ? "" : data.config_error,
        value(data.config_ok ? tr("Valid", "有效") : tr("Invalid", "无效")));
      if (!data.config_ok) config.append(button(tr("Back up and reset…", "备份并重置…"), async () => {
        if (await danger("Reset invalid configuration?", "The original file is backed up, never discarded.",
          "Back up & reset")) {
          const done = await post("repair-config", { confirm: true }); toast(`Backup: ${done.backup}`); open("health");
        }
      }, "danger"));
      body.replaceChildren(el("h3", "", tr("Local service", "本机服务")),
        card(tr("Status", "状态"), tr(`Started ${new Date(data.started * 1000).toLocaleString()}`,
          `启动于 ${new Date(data.started * 1000).toLocaleString()}`), value(data.busy ? tr("Working", "运行中")
          : tr("Healthy · idle", "正常 · 空闲"))),
        card(tr("Process", "进程"), "", value(`PID ${data.pid}`)),
        gitCard,
        ...(data.shells ? [card(tr("Windows Shell", "Windows 命令行"),
          `PowerShell: ${data.shells.powershell ? tr("Available", "可用") : tr("Not found", "未找到")} · `
          + `Git Bash: ${data.shells.bash ? tr("Available", "可用") : tr("Not found", "未找到")}`,
          value(data.shells.active === "powershell" ? "PowerShell"
            : data.shells.active === "bash" ? "Git Bash" : tr("Not found", "未找到")))] : []),
        card(tr("Storage", "存储"), tr(`${size(data.ui_bytes)} of interface data · ${data.terminals} terminals`,
          `界面数据 ${size(data.ui_bytes)} · ${data.terminals} 个终端`), value(tr(`${size(data.disk_free)} free`,
          `剩余 ${size(data.disk_free)}`))),
        config,
        ...(draftError ? [text(draftError, "lede warn")] : []),
        el("h3", "", tr("Help", "帮助")), ...help);
    },
  };

  function chord(e) {
    const key = /^Key[A-Z]$/.test(e.code || "") ? e.code.slice(3)
      : /^Digit[0-9]$/.test(e.code || "") ? e.code.slice(5) : e.key.toUpperCase();
    return [(e.ctrlKey || e.metaKey) ? "Mod" : "", e.altKey ? "Alt" : "", e.shiftKey ? "Shift" : "", key]
      .filter(Boolean).join("+");
  }
  document.addEventListener("keydown", (event) => {
    if (recordingKey || event.isComposing || dialog.open) return;
    const bindings = { ...defaultKeys, ...recall("freehand.keybindings", {}) };
    const combo = chord(event), found = Object.entries(bindings).find(([, key]) => key === combo);
    // in the terminal every key is the shell's, but the ones that hide it or the panel
    if (event.target.closest?.(".termdock") && !(found && ["terminal", "panel"].includes(found[0]))) return;
    if (found) {
      event.preventDefault(); event.stopImmediatePropagation();
      const actions = { new: clearSession, switcher: commandPalette, settings: openSettings, sidebar: toggleSide,
        terminal: () => window.freehandPanels?.terminal.toggle(), panel: () => window.freehandPanels?.togglePanel() };
      if (actions[found[0]]) actions[found[0]](); else open(found[0]);
    } else if (Object.values(defaultKeys).includes(combo)) {
      event.preventDefault(); event.stopImmediatePropagation();
    }
  }, true);
  function applyAppearance() {
    document.documentElement.lang = prefs.language === "zh" ? "zh-CN" : "en";
    document.documentElement.dataset.density = prefs.density;
    document.documentElement.dataset.font = prefs.font;
    document.documentElement.style.setProperty("--user-font-size", `${prefs.size || 14}px`);
    const translations = { "#new span": ["New conversation", "新建会话"], "#settings span": ["Settings", "设置"],
      "#conversations-heading": ["Conversations", "会话"], "#projects-heading": ["Projects", "项目"] };
    for (const [selector, labels] of Object.entries(translations)) {
      const node = document.querySelector(selector); if (node) node.textContent = tr(...labels);
    }
    input.placeholder = tr("Ask anything, or describe a task", "问个问题，或描述你想完成的任务");
    if (!view.state?.title && !$("title").isContentEditable) $("title").textContent = tr("New conversation", "新建会话");
    window.freehandLanguage?.(prefs.language);
    drawUsageMeter();
    desktop?.setLanguage?.(prefs.language).catch(() => {});
  }
  const inbox = $("inbox");
  inbox.prepend(activityGlyph());
  inbox.addEventListener("click", () => open("tasks"));
  const storageStatus = el("button", "draft-storage-status");
  storageStatus.textContent = window.freehandStorage?.error || "";
  storageStatus.hidden = !storageStatus.textContent;
  storageStatus.setAttribute("role", "status");
  storageStatus.addEventListener("click", async () => {
    if (await window.freehandStorage.flush()) return;
    open("health");
  });
  $("dock").prepend(storageStatus);
  addEventListener("freehand-storage", (event) => {
    storageStatus.textContent = event.detail; storageStatus.hidden = !event.detail;
  });
  // Settings opening anew: Models starts from its overview, or from adding *adding* when a page asked for that
  const resetModels = (adding = null) => {
    for (const key of Object.keys(modelsView)) delete modelsView[key];
    if (adding === "advanced") modelsView.advanced = "active";     // the default connection's full editor
    else if (adding) modelsView.adding = adding;
  };
  async function openRecap(sid) {
    if (!sid) { toast(tr("Open a conversation first.", "请先打开一个会话。")); return; }
    let mode = "recap", redact = true, redactPaths = true, current = null;
    await openDialog((box, done) => {
      const tabs = seg([
        ["recap", tr("Technical Recap", "技术复盘")],
        ["pr", tr("PR Summary", "PR 摘要")],
        ["agents", tr("AGENTS.md Draft", "沉淀到 AGENTS.md")],
        ["skill", tr("Skill Draft", "转为 Skill")],
      ], mode, (v) => { mode = v; void refresh(); });
      const redactSw = toggle(redact, (on) => { redact = on; void refresh(); },
        tr("Redact secrets & tokens", "脱敏密钥与 Token"));
      const pathsSw = toggle(redactPaths, (on) => { redactPaths = on; void refresh(); },
        tr("Redact local paths", "脱敏本机路径"));
      const meta = el("p", "lede");
      const editorBox = el("textarea", "ma-task-input");
      editorBox.rows = 15;
      editorBox.spellcheck = false;
      const skillRow = el("div", "guardrail-test-row");
      const skillName = textBox("", "text", tr("Skill name (e.g. deploy-check)", "技能名称（如 deploy-check）"));
      skillName.className = "guardrail-test-input";
      const extraRow = el("div", "row");
      const refresh = async () => {
        meta.textContent = tr("Generating…", "正在整理会话复盘…");
        const lang = document.documentElement.lang === "zh-CN" ? "zh" : "en";
        current = await request("session-recap", {
          mode, redact: redact ? "1" : "0", redact_paths: redactPaths ? "1" : "0", lang,
        }, sid);
        editorBox.value = current.markdown || "";
        skillName.value = current.suggested_skill_name || "session-workflow";
        skillRow.hidden = mode !== "skill";
        meta.textContent = tr(
          `${current.stats.files} file(s) · ${current.stats.commands} command(s) · `
            + `${current.redactions} item(s) redacted · Review and edit before exporting or saving.`,
          `涉及 ${current.stats.files} 个文件 · ${current.stats.commands} 条命令 · `
            + `已脱敏 ${current.redactions} 处敏感信息/路径 · 导出或写入前可直接编辑。`);
        extraRow.replaceChildren(
          button(tr("Copy Markdown", "复制 Markdown"), () => copy(editorBox.value, tr("Copied", "已复制"))),
          button(tr("Download .md", "下载 .md"), () => {
            const blob = new Blob([editorBox.value], { type: "text/markdown;charset=utf-8" });
            const url = URL.createObjectURL(blob);
            const a = el("a"); a.href = url; a.download = current.filename || "freehand-recap.md";
            a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
          }),
          ...(mode === "agents" && current.can_append_agents ? [button(tr("Append to AGENTS.md", "追加到 AGENTS.md"),
            async () => {
              const res = await post("session-distill", { operation: "append-agents", content: editorBox.value }, sid);
              toast(res.created ? tr("Created AGENTS.md", "已创建 AGENTS.md")
                : tr("Appended to AGENTS.md", "已追加到项目 AGENTS.md"));
              done(true);
            }, "ink")] : []),
          ...(mode === "skill" ? [button(tr("Save as User Skill", "保存为用户技能"), async () => {
            await post("session-distill", {
              operation: "save-skill", name: skillName.value, content: editorBox.value,
            }, sid);
            if (typeof loadCommands === "function") void loadCommands();
            toast(tr("Saved as user skill", "已保存为用户技能"));
            done(true);
          }, "ink")] : []),
          button(tr("Close", "关闭"), () => done(null), "quiet-btn"),
        );
      };
      skillRow.append(el("span", "usage-bar-label", tr("Skill slug:", "技能名：")), skillName);
      skillRow.hidden = true;
      const optBar = el("div", "usage-billing-bar");
      optBar.append(
        el("span", "usage-bar-label", tr("Redact keys", "脱敏密钥")), redactSw,
        el("span", "usage-bar-label", tr("Redact paths", "脱敏路径")), pathsSw,
      );
      box.append(el("h2", "", tr("Session recap & knowledge distill", "会话脱敏复盘与知识沉淀")),
        tabs, optBar, meta, skillRow, editorBox, extraRow);
      void refresh();
    }, "wide");
  }
  window.freehandWorkbench = { open, render, feedback, editor, resetModels, recap: openRecap, selected: () => selected,
    actions: () => sections.map((s) => ({
      label: label(s[0]), detail: settingsTab[s[0]] ? tr("Settings", "设置") : tr("Side panel", "侧边面板"),
      run: () => open(s[0]),
    })) };
  applyAppearance();
  syncKeys();
})();
