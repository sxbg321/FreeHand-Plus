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
  const prefs = recall("freehand.appearance", { font: "system", size: 14, density: "comfortable" });
  prefs.language ??= desktop?.platform === "win32" ? "zh" : window.freehandI18n.browserLanguage();
  const { languages, tr: i18nTr } = window.freehandI18n;
  if (!languages.has(prefs.language)) prefs.language = "en";
  // Upstream uses "$1/$2" templates; FreeHand-Plus panels also pass (en, zhFallback).
  const tr = (en, ...args) => {
    if (args.length === 1 && typeof en === "string" && !en.includes("$1") && typeof args[0] === "string") {
      return document.documentElement.lang === "zh-CN" ? (args[0] || i18nTr(en)) : i18nTr(en);
    }
    return i18nTr(en, ...args);
  };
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

  // Some servers send a shorter message for the same error. Keep the server text in English and diagnostics.
  const discoveryMessage = (error) => {
    if (document.documentElement.lang === "en") return error.message;
    const fallback = {
      probe_empty: tr("No reply text received. Check the model, protocol or output limit.",
        "未收到有效文本，请检查模型、协议或推理输出限制。"),
      discovery_unauthorized: "Authentication failed (HTTP 401). Check the API key or sign in again.",
      discovery_forbidden: "Access denied (HTTP 403). Check this credential's permissions.",
      discovery_unsupported: tr("Model list endpoint not found or unsupported. Check the address; "
        + "a model ID can still be entered manually.", "未找到模型列表接口或接口不受支持，请检查地址；仍可手动填写模型 ID。"),
      discovery_timeout: "Connection check timed out. Try again later.",
      discovery_credentials: "Credentials are unavailable. Check the key variable or sign in again.",
      discovery_signin: "Could not refresh the sign-in. Check the network or sign in again.",
      discovery_network: "Could not reach the service. Check the address, network and TLS certificates.",
      discovery_invalid: tr("The endpoint did not return an OpenAI model list. Check the API address.",
        "地址返回的内容不是 OpenAI 模型列表。请检查 API 地址。"),
      discovery_too_large: tr("The model list returned by the service exceeds the size limit.",
        "服务返回的模型列表超出大小上限。"),
      discovery_unknown: "Could not load models. This service may not support model discovery; "
        + "a model ID can still be entered manually.",
    };
    return tr(fallback[error.code] || error.message);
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
    const retry = button(tr("Check again"), () => checkConnection(id, sid, true));
    const node = card(tr("Connection check"), "", retry);
    node.classList.add("connection-check");
    node.dataset.connectionCheck = id;
    node.querySelector(".what").append(status);
    let rendered = null, pending;
    node.updateCheck = () => {
      node.hidden = !current();
      if (node.hidden) return;
      const check = connectionChecks.get(id);
      retry.disabled = Boolean(check?.pending);
      retry.textContent = check ? tr("Check again") : tr("Check connection");
      status.textContent = !check ? tr("Lists models using the saved address and credentials.")
        : tr("Saved · ") + (check.pending
        ? tr("Checking connection…") : check.error ? discoveryMessage(check.error)
          : check.models?.length ? tr(check.models.length === 1 ? "$1 model found."
            : "$1 models found.", check.models.length)
            : tr("No models listed; a model ID can still be entered manually."));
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
  const explainFolder = (body) => body.append(panelEmpty("folder", tr("No conversation yet"), tr(
    "A conversation's files, Git and preview show here. Starting one does not call a model."),
      button(tr("Start a conversation"),
    async () => { if (await newSession()) open(selected); }, "ink")));
  function feedback(path, lines = "", line = "") {
    guard(async () => {
      const quote = (line || window.getSelection()?.toString() || "").slice(0, 4000);
      const note = await askText(tr("Review feedback"), tr(
        "Describe the change you want. It will be added to your draft, not sent automatically."));
      if (!note) return;
      const reference = `${path}${lines ? ":" + lines : ""}`;
      putInInput(`Review: ${reference}\n${quote ? "```\n" + quote + "\n```\n" : ""}${note}`);
      keepDraft(); saveDrafts(); input.focus();
      toast(tr("Feedback added to draft"));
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
  // A gateway routes different brands of models. Its own mark stays the same when the model changes.
  const connectionService = (p, presets) => p.config?.gateway ? null
    : presets.find((x) => x.id === p.preset)
      // Names are editable, including on unfinished connections that Add connection may reuse.
      || presets.find((x) => x.id !== "custom" && (x.config.api_base || "") === (p.config?.api_base || "")
        && x.config.provider === (p.config?.provider || "openai-responses")
        && (x.config.auth === "chatgpt") === (p.config?.auth === "chatgpt"));
  const connectionMark = (p, presets) => {
    const name = p.name || "";
    if (p.icon || p.config?.gateway) return brandTile([], name, p.icon);
    const service = connectionService(p, presets);
    return service ? serviceTile(service.id, name) : brandTile([p.config?.model || p.default_model], name);
  };

  // where Models is: a connection open, adding one, or one's advanced settings; forgotten when Settings opens
  const modelsView = {};
  let settingsHost = null, settingsKey = "";
  // A page of the settings window, drawn into *host*; open() of the same page later draws it there again.
  async function render(key, host, options = {}) {
    await ready;
    if (!active(host)) return;
    settingsHost = host; settingsKey = key;
    const body = el("div", "workbench");
    body.dataset.section = key;
    host.replaceChildren(body);
    body.append(text(tr("Loading…")));
    try {
      await panels[key](body, view.session, options);
    } catch (error) {
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        button(tr("Try again"), () => render(key, host, options)));
    }
  }
  async function open(key = selected) {
    await ready;
    if (key === "terminal") { window.freehandPanels?.terminal.show(); return; }
    if (settingsTab[key]) {
      if (settingsHost?.isConnected && settingsHost.closest("dialog")?.open && settingsKey === key) {
        return render(key, settingsHost);
      }
      openSettings(settingsTab[key]);                 // not awaited: it settles when the window closes
      return;
    }
    const section = sections.find(([id]) => id === key);
    if (!section) return;
    selected = key;
    const sid = view.session;
    const body = el("div", "workbench");
    body.dataset.section = key;
    openDrawer("workbench", section[1], [iconButton("refresh", "Refresh", () => open(key), "refresh")],
      [body]);
    if (["files", "git", "preview"].includes(key) && !sid) { explainFolder(body); return; }
    body.append(text(tr("Loading…")));
    try {
      await panels[key](body, sid);
    } catch (error) {
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        button(tr("Try again"), () => open(key)));
    }
  }
  // Only the fixed registrations below choose module names. Keep inactive pages off the startup path.
  const plusPanel = name => async (body, sid) => {
    const { render } = await import(`./plus/${name}.js`);
    if (active(body)) await render(body, sid, {
      tr, request, post, active, button, heading, text, textBox, actions, disclosure, field, select, danger,
    });
  };
  const panels = {
    // Leave mounted controls in English for the observer. Rebuilding the drawer to change languages
    // would lose the selected folder, draft commit message or live preview.
    async files(body, sid) {
      // where the list was, per conversation: back from a file, or the tab opened again, it is there still
      let { folder, root, order, mode } = filesAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" };
      const tree = el("div", "file-tree"), bread = el("div", "wb-breadcrumb");
      // the filter says what it is in the field itself, as a search field does
      const search = el("input", "wb-filter");
      search.type = "search";
      search.placeholder = "Filter this folder";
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
          name.replaceChildren(el("span", "", f.name));
          // the same coloured mark a file has where a reply or a tab names it
          if (f.directory) name.prepend(icon("folder")); else name.insertAdjacentHTML("afterbegin", fileIcon(f.name));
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
          tree.append(text(search.value ? "Nothing here matches."
            : "This folder is empty.", "lede empty"));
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
          const paths = new Set(changes.files.map((f) => pathKey(joinPath(data.root, f.path))));
          items = items.filter((f) => f.directory || paths.has(pathKey(f.path)));
        }
        // the folder as the steps from the top one, each a way back up
        const steps = [];
        const relative = pathKey(folder).startsWith(pathKey(data.root)) ? pathKey(folder).slice(data.root.length) : "";
        const inside = relative.split("/").filter(Boolean);
        const top = root === "session" ? "Conversation data" : baseName(data.root) || data.root;
        [top, ...inside].forEach((name, i) => {
          const target = joinPath(data.root, inside.slice(0, i).join("/"));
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
      tools.title = "View options and actions";
      tools.setAttribute("aria-label", "Folder actions");
      tools.setAttribute("aria-haspopup", "menu");
      tools.append(icon("more"));
      const show = (toRoot, toMode) => () => { root = toRoot; mode = toMode; folder = "."; guard(load)(); };
      const sort = (by) => () => { order = by; filesAt.set(sid, { folder, root, order, mode }); render(); };
      tools.addEventListener("click", () => popMenu(tools, [
        "Show",
        ["All files", show("work", "all"), "", "", root === "work" && mode === "all"],
        ["Changed files", show("work", "changed"), "", "", root === "work" && mode === "changed"],
        ["Conversation data", show("session", "all"), "", "", root === "session"],
        "-",
        "Sort by",
        ["Name", sort("name"), "", "", order === "name"],
        ["Recently modified", sort("modified"), "", "", order === "modified"],
        "-",
        ["Open working folder", guard(() => openWorkingFolder({ session: sid }))],
        ["Open in editor", () => editor(".", 1, sid)],
        ["Move to project…", guard(promote)],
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
      if (data.repo === false) {                      // nothing went wrong and nothing would change on a second try
        body.replaceChildren(panelEmpty("gitbranch", "Not a Git repository",
          "This conversation's folder is not inside a Git repository, so there are no changes or history to show."));
        return;
      }
      const content = el("div", "git-content"), tabs = el("div", "wb-tabs git-tabs");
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
      const branch = el("b", "", data.branch || "Detached HEAD");
      // cut with a mark when the panel is narrow: the whole name is in the hint
      branch.title = data.branch || "";
      summary.append(icon("gitbranch"), branch);
      const sync = data.ahead || data.behind ? `↑${data.ahead} ↓${data.behind}`
        : data.upstream ? "Up to date" : "No upstream";
      summary.append(el("span", "git-sync", sync));
      summary.title = [data.root, data.upstream || "No upstream"].join("\n");
      const more = iconButton("more", "Git actions", () => popMenu(more, [
        ...["fetch", "pull", "push"].map((action) => [cap(action), () => guard(remote)(action)]),
        ["Open in editor", () => guard(() => editor(".", 1, sid))()],
        "-",
        ["Stash (including untracked)", () => guard(op)("stash")],
        ["Pop stash", () => guard(op)("stash-pop")],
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
            if (!diff.patch) patch.textContent = "No textual difference.";
            if (diff.cut) patch.append(text("Diff truncated"));
            list.querySelectorAll(".wb-row").forEach((r) => r.classList.toggle("on", r.dataset.path === file.path));
            detail.replaceChildren(row(text(staged ? "Staged" : "Working tree"),
              button("Preview", () => previewFile(sid, data.root + "/" + file.path)),
              button("Feedback", () => feedback(file.path)),
              button("Editor", () => editor(data.root + "/" + file.path, 1, sid))), patch);
          };
          for (const f of data.files) {
            const check = el("input"); check.type = "checkbox"; check.setAttribute("aria-label", `Select ${f.path}`);
            check.addEventListener("change", () => {
              if (check.checked) chosen.add(f); else chosen.delete(f);
              selection.hidden = !chosen.size;
            });
            const name = button("", () => show(f, false), "file-name");
            const code = `${f.index}${f.worktree}`.trim() || "M";
            const fresh = code[0] === "?";           // git's own "??" says nothing to a person; U as editors have it
            const state = el("span", `git-st st-${fresh ? "U" : code[0]}`, fresh ? "U" : code);
            if (fresh) state.title = "Untracked";
            // a long path gives up its folders first: the file's own name is what tells one row from the next
            const cut = f.path.replace(/\/+$/, "").lastIndexOf("/") + 1;
            name.replaceChildren(state, el("span", "file-dir", f.path.slice(0, cut)),
                                 el("span", "file-base", f.path.slice(cut)));
            name.title = f.path;
            const line = row(check, name);
            if (f.unchecked) {
              line.title = "A content filter this repository configures was not run, so this file may not have "
                + "changed";
              line.append(el("span", "git-unchecked", "not checked"));
            }
            line.dataset.path = f.path;
            if (f.index !== " " && f.index !== "?") line.append(button("Staged", () => show(f, true)));
            list.append(line);
          }
          if (!data.files.length) list.append(panelEmpty("checkCircle", "Nothing to commit",
            "Working tree clean"));
          const message = field("Commit message");
          message.wrap.classList.add("git-message");
          message.input.placeholder = "Commit message";
          message.input.value = commitDrafts.get(data.root) || "";
          message.input.addEventListener("input", () => commitDrafts.set(data.root, message.input.value));
          const selectedPaths = (action) => {
            if (!chosen.size) throw new Error("Select files first.");
            const paths = [];
            for (const file of chosen) {
              // Restoring just the destination leaves the old path's deletion staged.
              if (action === "unstage" && file.index === "R") paths.push(file.from);
              paths.push(file.path);
            }
            return paths;
          };
          selection.append(button("Stage selected", () => op("stage", { paths: selectedPaths("stage") })),
            button("Unstage", () => op("unstage", { paths: selectedPaths("unstage") })),
            button("Discard unstaged…", async () => {
              const paths = selectedPaths("discard");
              if (await danger("Discard unstaged changes?", paths.join("\n"), "Discard"))
                await op("discard", { paths, confirm: true });
            }, "danger"));
          content.replaceChildren(list, selection, detail);
          if (data.files.length) {
            const commit = button("Commit staged", async () => {
              if (await confirmDialog("Commit staged files?", "Git hooks and signing run as configured. "
                + "Only the index is committed.", "Commit")) {
                const said = message.input.value;
                commitDrafts.delete(data.root);             // before the panel is drawn again around the commit
                try { await op("commit", { message: said }); }
                catch (err) { commitDrafts.set(data.root, said); throw err; }
              }
            });
            // the panel's one main action, once there is something for it to act on
            commit.classList.toggle("ink", data.files.some((f) => f.index !== " " && f.index !== "?"));
            const line = row(message.wrap, commit);
            line.classList.add("git-commit");
            content.append(line);
          }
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
              if (await danger("Merge branch?", tr("Merge $1 into $2?", branch, data.branch), "Merge"))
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
      address.setAttribute("aria-label", "Development server URL");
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
        problem.textContent = "A blank page? The server may refuse to be framed: open it in your browser.";
      };
      const connect = async () => { try { await load(); } catch (error) { problem.textContent = error.message; } };
      const form = el("form", "preview-bar");
      const wide = tool("monitor", "As wide as the panel", () => { phone = false;
        keep("freehand.previewPhone", false); fit(); }, "toggle");
      const narrow = tool("phone", "As wide as a phone", () => { phone = true;
        keep("freehand.previewPhone", true); fit(); }, "toggle");
      const devices = el("span", "preview-devices");
      devices.append(pickBtn, errBtn, wide, narrow);
      form.append(tool("refresh", "Load again", connect), address, devices,
        tool("external", "Open in your browser", async () => {
          await connect();
          const raw = address.value.trim() || "localhost:3000";
          const target = /^[a-z]+:\/\//i.test(raw) ? raw : `http://${raw}`;
          window.open(target, "_blank", "noopener,noreferrer");
        }));
      form.addEventListener("submit", (event) => { event.preventDefault(); void connect(); });
      const terminal = button("Open a terminal", () => window.freehandPanels?.terminal.show());
      const go = button("Open", connect, "ink");
      stage.append(panelEmpty("globe", "Preview a local site", "Start your dev server in a "
        + "terminal, then type its address above. Only addresses on this computer open here.", terminal, go));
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
      const bar = el("div", "act-bar"), all = el("button", "btn act-all", tr("Mark all reviewed"));
      all.type = "button";
      bar.append(tabs, all);
      body.replaceChildren(bar, list);
      const reviewedAt = (s) => (s.id in seen ? seen[s.id] : s.seen || 0);
      const unread = (s) => !s.busy && s.updated > reviewedAt(s) + 1;
      const failed = (s) => !s.busy && ["error", "failed", "interrupted"].includes(s.status);
      // failed ones wait here until looked at, as the unread do: reviewed, they leave, and All still lists them
      const tests = { answers: (s) => s.question_count > 0, running: (s) => s.busy,
        failed: (s) => failed(s) && unread(s), unread, all: () => true };
      const ago = (ts) => {
        const m = Math.round(Math.max(Date.now() / 1000 - ts, 0) / 60);
        return m < 1 ? tr("just now") : m < 60 ? tr("$1 min ago", m)
          : m < 1440 ? tr("$1 h ago", Math.round(m / 60))
            : tr("$1 d ago", Math.round(m / 1440));
      };
      const clock = (since) => {
        const t = Math.max(0, Math.floor(Date.now() / 1000 - since));
        const pad = (n) => String(n).padStart(2, "0");
        return t < 60 ? `${t}s` : t < 3600 ? `${Math.floor(t / 60)}:${pad(t % 60)}`
          : `${Math.floor(t / 3600)}:${pad(Math.floor(t / 60) % 60)}:${pad(t % 60)}`;
      };
      const doingText = (d) => !d ? tr("Working in another window")
        : { thinking: "Thinking", writing: tr("Writing"),
          retrying: tr("Retrying…"), compacting: tr("Compacting the context…") }[d.kind] || tr("Working");
      const statusText = (s) => ({ replied: tr("Done"), error: tr("Failed"),
        failed: tr("Failed"), interrupted: tr("Interrupted") })[s.status]
        || (s.status ? s.status.replace(/_/g, " ") : tr("Idle"));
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
        toast(ids.length === 1 ? tr("Marked as reviewed")
          : tr("$1 marked as reviewed", ids.length), [tr("Undo"), () => {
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
        const answering = filter === "answers";
        const kind = answering ? "answers" : s.busy ? "working" : failed(s) ? "failed" : unread(s) ? "unread" : "idle";
        if (card.dataset.kind !== kind) {
          card.dataset.kind = kind;
          dot.className = `act-dot ${kind}`;
          if (kind === "working") dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
          actions.replaceChildren();
          dot.replaceChildren();
          if (answering) {
            dot.append(icon("questionCircle"));
          } else if (s.busy) {
            // a small round stop, there while the row is pointed at or reached by keyboard
            const stop = el("button", "icon act-stop");
            stop.type = "button";
            stop.title = tr("Stop");
            stop.setAttribute("aria-label", tr("Stop"));
            stop.append(icon("stop"));
            stop.addEventListener("click", guard(async () => {
              stop.disabled = true;
              stop.title = tr("Stopping…");
              await api(`/api/sessions/${s.id}/interrupt`, {});
            }));
            actions.append(stop);
          } else if (kind !== "idle") {
            const done = el("button", "icon act-review");
            done.type = "button";
            done.title = tr("Mark reviewed");
            done.setAttribute("aria-label", done.title);
            done.append(icon("check"));
            done.addEventListener("click", () => review([s.id]));
            actions.append(done);
          }
        }
        title.textContent = s.title || tr("(no title)");
        // where, with what, and how far it has got: one quiet line
        const project = s.project === "No project" ? tr("Conversation") : s.project;
        const progress = s.busy && !answering ? [s.steps ? tr(s.steps === 1 ? "$1 step"
          : "$1 steps", s.steps) : "",
          s.commands ? tr(s.commands === 1 ? "$1 command" : "$1 commands", s.commands) : ""] : [];
        sub.textContent = [project, s.branch, modelLabel(s.model), ...progress].filter(Boolean).join(" · ");
        if (answering) {
          const count = s.question_count === 1 ? tr("1 question") : tr("$1 questions", s.question_count);
          side.replaceChildren(count, icon("chev"));
        } else if (s.busy) {
          const label = s.doing?.label;
          now.className = "act-now";
          now.replaceChildren(el("span", label ? "shimmer model-status" : "shimmer", label || doingText(s.doing)));
          now.title = label || "";
          card.dataset.since = String(s.since || s.updated);
          side.replaceChildren(el("span", "act-clock", clock(Number(card.dataset.since))));
        } else {
          now.className = "act-now" + (failed(s) ? " bad" : "");
          now.title = s.summary || "";
          now.textContent = failed(s) && s.summary ? `${statusText(s)}: ${s.summary}` : statusText(s);
          side.replaceChildren(el("span", "act-ago", ago(s.updated)));
        }
      };
      const empty = () => panelEmpty("activity", { running: tr("Nothing running"),
        failed: tr("Nothing failed"), unread: tr("All caught up"),
        all: tr("No conversations") }[filter], {
        running: tr("Conversations that are working appear here, with what they are doing."),
        all: "" }[filter] ?? tr("Reviewed ones leave this list; All still has them."));
      const drawEmpty = () => {
        const none = !list.querySelector(".act-card:not(.leaving)"), shown = list.querySelector(".act-empty");
        if (none && !shown) { const e = empty(); e.classList.add("act-empty"); list.append(e); }
        if (!none && shown) shown.remove();
        all.hidden = !(filter === "failed" || filter === "unread") || none;
      };
      const drawTabs = () => {
        for (const tab of tabs.children) {
          const n = tab.dataset.filter === "all" ? 0 : items.filter(tests[tab.dataset.filter]).length;
          tab.hidden = tab.dataset.filter === "answers" && !n;
          tab.classList.toggle("on", tab.dataset.filter === filter);
          tab.querySelector(".count").textContent = n ? String(n) : "";
        }
      };
      const load = async () => {
        const data = await request("tasks");
        if (!active(body)) return;
        items = data.items;
        // Prioritize questions on open, but never interrupt someone browsing another tab on a refresh.
        const answers = items.some(tests.answers);
        if (first || (filter === "answers" && !answers)) {
          filter = answers ? "answers" : !items.some(tests.running) && items.some(unread) ? "unread" : "running";
        }
        first = false;
        draw();
      };
      const draw = () => {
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
      for (const [key, en] of [["answers", "To answer"], ["running", "Running"], ["failed", "Failed"],
        ["unread", "Needs review"], ["all", "All"]]) {
        const tab = el("button", "btn", tr(en));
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
      // A sidebar review changes local state; don't wait for the next server poll to reflect it here.
      addEventListener("freehand-read-change", draw);
      let tick = 0;
      const timer = setInterval(() => {
        if (!active(body)) {
          removeEventListener("freehand-read-change", draw);
          clearInterval(timer);
          return;
        }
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
      body.replaceChildren(card(tr("Space used"), tr("$1 free on this disk",
        size(data.free)), value(size(total))), el("h3", "", tr("Folders")));
      for (const w of data.items) {
        const owners = w.owners.map((o) => o.title || o.id);
        const files = `${w.files}${w.partial ? "+" : ""} ${tr(w.files === 1 ? "file" : "files")}`;
        const row = card(owners.length ? owners.join(", ") : tr("Not used by a conversation"),
          `${short(w.path)} · ${files}`, value(size(w.bytes)));
        row.querySelector(".what span")?.classList.add("mono");
        const live = w.owners.filter((o) => !o.trash);
        if (live.length === 1) row.append(button(tr("Open"), () => openSession(live[0].id)));
        if (!w.owners.length) row.append(button(tr("Clean up…"), async () => {
          const confirm = await askText(tr("Permanently remove workspace"),
            tr("Type $1 to delete these files. This cannot be undone. Export anything important first.", w.id));
          if (confirm) { await post("cleanup", { id: w.id, confirm }); await open("workspaces"); }
        }, "danger"));
        body.append(row);
      }
      if (!data.items.length) body.append(el("div", "card empty", tr("No workspaces yet.")));
      body.append(text(tr("A project folder is yours and is never cleaned up here. A workspace of a conversation in "
        + "the Trash stays until that conversation is deleted for good.")));
    },
    usage: plusPanel("usage"),
    async trash(body) {
      const data = await request("trash");
      if (!active(body)) return;
      body.replaceChildren();
      for (const s of data.items) {
        const forget = button(tr("Delete…"), async () => {
          if (!await danger(tr("Delete for good?"),
            tr("“$1” and its history cannot be brought back. The files it changed stay as they are.",
              s.title || s.id), tr("Delete"))) return;
          await post("purge", { id: s.id, confirm: s.id }); await open("trash");
        }, "danger");
        forget.title = tr("Delete permanently");
        body.append(card(s.title || s.id, s.cwd ? short(s.cwd) : tr("No project"),
          button(tr("Restore"), async () => {
            const done = await post("restore", { id: s.id }); await loadOverview(); await openSession(done.id);
          }), forget));
      }
      if (!data.items.length) body.append(el("div", "card empty", tr("Trash is empty.")));
      body.append(text(tr("Restoring brings back the history, attachments and snapshots. Deleting for good does not "
        + "touch the files a conversation changed.")));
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
        const threshold = textBox(saved.threshold_tokens ?? "", "number", tr("Auto"));
        const reserve = textBox(saved.reserve_tokens ?? 16384, "number");
        const recent = textBox(saved.keep_recent_tokens ?? 20000, "number");
        threshold.min = "1";
        reserve.min = recent.min = "0";
        threshold.setAttribute("aria-label", tr("Start at (tokens)"));
        reserve.setAttribute("aria-label", tr("Headroom (tokens)"));
        recent.setAttribute("aria-label", tr("Keep recent (tokens)"));
        const overrides = field(tr("Per-model overrides (JSON)"),
          saved.model_overrides ? JSON.stringify(saved.model_overrides, null, 2) : "", "textarea");
        overrides.input.placeholder = '{ "model-name": { "threshold_tokens": 150000 } }';
        const tuning = el("div", "settings-block");
        tuning.append(el("h3", "", tr("When to summarize")),
          card(tr("Start at"), tr("Tokens in context. Empty: the window, less the headroom"),
            unit(threshold, "tokens")),
          card(tr("Headroom"), tr("Kept free for the model's reply"),
            unit(reserve, "tokens")),
          card(tr("Keep recent"), tr("The newest messages, kept word for word"),
            unit(recent, "tokens")),
          disclosure(tr("Per-model overrides"), overrides.wrap));
        tuning.hidden = !enabled;
        const target = select([["defaults", tr("New conversations")],
          ...(sid ? [["current", tr("This conversation and new ones")]] : [])], scope,
        (v) => { scope = v; draw(); });
        target.setAttribute("aria-label", tr("Apply to"));
        const save = button(tr("Save"), async () => {
          const next = { enabled, threshold_tokens: threshold.value.trim() ? Number(threshold.value) : null,
            reserve_tokens: Number(reserve.value), keep_recent_tokens: Number(recent.value) };
          if (overrides.input.value.trim()) next.model_overrides = JSON.parse(overrides.input.value);
          if (current) {
            const result = await api(`/api/sessions/${sid}/config`, { key: "compaction", value: next });
            if (view.session === sid) setState(result.state);
            toast(result.state.busy ? tr("Applies after the current turn")
              : tr("Context settings saved"));
          } else {
            await post("advanced", { values: { compaction: next } });
            defaults = next;
            toast(tr("Defaults saved for new conversations"));
          }
        }, "ink");
        body.replaceChildren(
          card(tr("Summarize automatically"), tr("Off: the model manages its own context. On: older "
            + "messages are summarized once the context fills up, and the original is archived."),
              toggle(enabled, (on) => {
            enabled = on; tuning.hidden = !on;
          }, tr("Summarize automatically"))),
          ...(sid ? [card(tr("Apply to"), "", target)] : []),
          tuning,
          actions("", save),
          text(tr("A summary loses detail and costs tokens of its own. A start above the window, less the headroom, "
            + "is capped there.")));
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
        const back = button(tr("Back to Models"), () => {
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
      let signInVersion = 0;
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
      const iconSettings = (p, line, sub) => {
        const icons = el("div", "connection-icons"), label = tr("Connection icon");
        icons.setAttribute("role", "group");
        icons.setAttribute("aria-label", label);
        const defaults = autoMonogram(p.name), letters = el("input"), custom = el("input");
        letters.type = "text";
        letters.placeholder = defaults.text;
        letters.autocomplete = "off";
        letters.title = tr("One or two characters");
        letters.setAttribute("aria-label", letters.title);
        custom.type = "color";
        custom.title = tr("Custom color");
        custom.setAttribute("aria-label", custom.title);
        const auto = button(tr("Auto"), () => update(null));
        auto.setAttribute("aria-label", auto.textContent);
        const titles = [tr("Blue"), tr("Violet"), tr("Pink"), tr("Orange"), tr("Green"), tr("Cyan")];
        const colors = connectionColors.map((color, i) => {
          const swatch = el("button", "icon-swatch");
          swatch.type = "button";
          swatch.style.backgroundColor = color;
          swatch.title = titles[i];
          swatch.setAttribute("aria-label", swatch.title);
          swatch.onclick = () => pick(color);
          return swatch;
        });
        const sync = (choice) => {
          letters.value = choice?.text || "";
          custom.value = choice?.color || defaults.color;
          auto.setAttribute("aria-pressed", String(!choice));
          colors.forEach((node, i) => node.setAttribute("aria-pressed", String(choice?.color === connectionColors[i])));
        };
        // Clicking a color also commits a focused text field. Keep those writes in order.
        let pending = Promise.resolve();
        const update = (choice) => {
          sync(choice);
          pending = pending.then(guard(async () => {
            try {
              await post("connection", { operation: "icon", id: p.id, icon: choice });
              p.icon = choice;
              line.querySelector(".svc-mark").replaceWith(connectionMark(p, data.presets));
            } catch (error) { sync(p.icon); throw error; }
          }));
        };
        const pick = (color) => {
          const text = [...letters.value.trim()].slice(0, 2).join("") || defaults.text;
          update({ text, color });
        };
        letters.onchange = custom.onchange = () => pick(custom.value);
        letters.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) letters.blur(); };
        const palette = el("div", "icon-palette");
        palette.append(...colors, custom);
        icons.append(auto, letters, palette);
        sync(p.icon);
        return sub(label, "", icons);
      };
      const serviceOf = (p) => connectionService(p, data.presets);
      // a model as people say it (Claude Opus 5.5), with the gateway's word for where it comes from (acme);
      // the exact ID stays in the tooltip and in what is saved
      const modelOf = (p) => p.config.model || p.default_model || "";
      const nameOf = (id) => id ? [modelLabel(id), modelSource(id)].filter(Boolean).join(" · ") : "";
      const signs = (p) => p.config.provider === "copilot" || p.config.auth === "chatgpt"
        || (serviceOf(p)?.id === "chatgpt");
      const state = (p) => p.credential?.ready ? ["ok", tr("Ready")]
        : signs(p) || p.config.auth === "google" ? ["warn", tr("Needs you to sign in")]
          : ["warn", tr("Needs an API key")];
      const refreshConnections = async () => {
        await loadOverview();
        if (!view.session) { view.models = null; drawModel(); }
        data = await request("connections");
        if (active(body)) draw();
      };
      const save = async (p, change, key = null) => {
        await post("connection", { id: p.id, name: p.name, config: { ...p.config, ...change }, key });
        await refreshConnections();
      };
      const draw = () => {
        // Cancel and Other services replace the form without closing the Settings panel.
        signInVersion++;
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
          words.append(el("span", "eyebrow", tr("New conversations use")), title,
            el("span", `status ${tone}`, [current.name, modelSource(id), said].filter(Boolean).join(" · ")));
          // the model's brand in the large tile: what new conversations use is a model, not a route
          const tile = brandTile([id], current.name);
          tile.classList.add("large");
          hero.append(tile, words);
        } else {
          hero.append(el("div", "what", tr("No model is set up yet. Pick a service below to start.")));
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
        line.append(connectionMark(p, data.presets), what);
        if (isDefault) {
          const badge = el("span", "svc-default");
          badge.append(icon("check"), el("span", "", tr("Default")));
          badge.title = tr("New conversations use this connection");
          line.append(badge);
        } else {
          const use = button(tr("Make default"), async () => {
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            data = await request("connections");
            if (active(body)) draw();
            toast(tr("New conversations will use $1", p.name));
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
        return [line, ...details(p, isDefault, line)];
      };
      const details = (p, isDefault, line) => {
        const rows = [];
        const sub = (title, detail, ...controls) => { const c = card(title, detail, ...controls);
          c.classList.add("conn-sub"); return c; };
        // the key first when it is missing: nothing else works without it
        const keyRow = () => {
          if (p.config.auth === "none") return sub(tr("Key"), tr("Not needed for this service."));
          if (p.config.provider === "copilot") {
            return sub("GitHub Copilot", p.credential?.ready
              ? tr("Signed in with your Copilot subscription.")
              : tr("Requires the optional official SDK; uses your Copilot subscription."),
            button(tr("Sign in with GitHub"), () => signIn(refreshConnections, "copilot"), "ink"));
          }
          if (signs(p)) {
            if (p.credential?.ready) return sub(tr("ChatGPT"), tr("Signed in with your ChatGPT plan."));
            return sub(tr("ChatGPT"), tr("Sign in with your ChatGPT plan to use it."),
              button(tr("Sign in with ChatGPT"), () => signIn(refreshConnections), "ink"));
          }
          // Vertex AI: Google's own tools keep the sign-in; there is no key to paste here
          if (p.config.auth === "google") return sub(tr("Google Cloud sign-in"),
            p.credential?.ready ? tr("Found on this computer.")
              : tr("Run `gcloud auth application-default login`, and install freehand-ai[vertex]."));
          const box = textBox("", "password", tr("Paste your API key"));
          box.autocomplete = "new-password";
          box.setAttribute("aria-label", "API key");
          const keep = button(tr("Save key"), async () => {
            if (!box.value.trim()) { box.focus(); return; }
            await save(p, {}, box.value.trim());
            toast(tr("Key saved"));
          }, "ink");
          const where = { environment: tr("From your environment."),
            saved: tr("Saved on this computer.") }[p.credential?.source];
          if (where && !modelsView.replacing) {
            const change = button(tr("Replace"), () => { modelsView.replacing = true; draw(); });
            return sub(tr("API key"), where, change);
          }
          const r = sub(tr("API key"), where || tr("Paste the key from your account with this service."), box, keep);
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
        picker.setAttribute("aria-label", tr("Model"));
        const fillPicker = () => {
          const names = [...new Set([currentModel, ...(p.models || listed || [])].filter(Boolean))];
          picker.replaceChildren();
          const option = (value, label) => { const o = el("option", "", label); o.value = value; o.title = value;
            picker.append(o); };
          const fallback = p.default_model ? nameOf(p.default_model) : "";
          option("", fallback ? tr("Service default ($1)", fallback)
            : tr("Service default"));
          names.forEach((n) => option(n, p.config.model_catalog?.[n]?.name || nameOf(n)));
          option("\u0000other", tr("Other model…"));
          picker.value = currentModel;
        };
        fillPicker();
        const custom = textBox(currentModel, "text", tr("Model ID"));
        custom.setAttribute("aria-label", tr("Model ID"));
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
            toast(tr("New conversations will use $1; another can be chosen here",
              modelLabel(model)));
          } else toast(tr("Model saved"));
        };
        picker.addEventListener("change", guard(async () => {
          if (picker.value === "\u0000other") { custom.hidden = false; custom.focus(); return; }
          await choose(picker.value || null);
        }));
        custom.addEventListener("change", guard(async () => {
          if (custom.value.trim() === currentModel) return;
          await choose(custom.value.trim() || null);
        }));
        const modelCard = sub(tr("Model"), "", picker, custom);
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
        // Which models the composer's picker offers for this connection. Two states, said outright: everything the
        // service lists (asked each time the picker opens), or only the ones turned on here (the service is not
        // asked). A change applies as it is made; there is no draft to save.
        const modelStatus = el("span", "model-list-status");
        modelStatus.setAttribute("role", "status");
        const modelMode = seg([["all", tr("All from the service")],
          ["chosen", tr("Only chosen")]], "all", (v) => guard(() => setMode(v))());
        modelMode.classList.add("model-list-mode");
        modelMode.setAttribute("role", "group");
        modelMode.setAttribute("aria-label", tr("Models in the picker"));
        const modelsCard = sub(tr("Models in the picker"), "", modelMode);
        modelsCard.classList.add("model-list-card");
        modelsCard.querySelector(".what").append(modelStatus);
        const modelFilter = textBox("", "search", tr("Search or add a model ID"));
        modelFilter.setAttribute("aria-label", tr("Search or add a model ID"));
        const checklist = el("div", "model-list");
        const modelListDraft = () => {
          let draft = modelListDrafts.get(p.id);
          if (!draft) {
            draft = { mode: "", order: [], last: [] };
            modelListDrafts.set(p.id, draft);
          }
          return draft;
        };
        const modeNow = () => (p.models?.length || modelListDrafts.get(p.id)?.mode === "chosen" ? "chosen" : "all");
        // the rows in their own order (in use, chosen, offered by the service, typed), independent of the search
        const candidateNames = () => {
          // a row keeps the place it first had (chosen, then offered by the service, then typed): turning it on
          // or off must not move it under the pointer, and one turned off stays to be turned on again
          const draft = modelListDraft();
          draft.order = [...new Set([...draft.order, ...(p.models || []), ...(listed || [])])];
          return [...new Set([...(currentModel ? [currentModel] : []), ...draft.order])];
        };
        const limitReason = (names) => (names.length > 1000
          ? tr("At most 1000 models can be chosen.")
          : names.some((name) => name.length > 1000)
            ? tr("Each model ID is at most 1000 characters.")
            : JSON.stringify(names).length > 100000
              ? tr("The list is too large to save.") : "");
        const saveModels = async (names) => {
          const reason = limitReason(names);
          if (reason) { toast(reason); drawModelsList(); return; }
          const before = p.models;
          p.models = names;                // the switch answers the click at once; the save follows
          drawModelsList();
          try {
            const save = post("connection", { operation: "models", id: p.id, models: names });
            await trackModelListSave(p.id, save);
            await loadOverview();
            if (!view.session) drawModel();
            data = await request("connections");
          } catch (error) {
            if (p.models === names) p.models = before;      // not saved: the card shows what the file still holds
            throw error;
          } finally {
            if (active(body)) {              // in place: the search, the focus and the scroll stay
              const selected = picker.value;
              fillPicker();
              if ([...picker.options].some((o) => o.value === selected)) picker.value = selected;
              drawModelsList();
            }
          }
        };
        const setMode = async (mode) => {
          if (mode === modeNow()) return;
          const draft = modelListDraft();
          draft.mode = mode;
          if (mode === "all") {
            draft.last = p.models || [];   // coming back restores what was chosen
            if (p.models?.length) await saveModels([]); else drawModelsList();
            return;
          }
          const start = draft.last.length ? draft.last : currentModel ? [currentModel] : [];
          if (start.length) await saveModels(start); else drawModelsList();
        };
        const setChosen = (name, on) => {
          const chosen = new Set(p.models || []);
          if (on) chosen.add(name); else chosen.delete(name);
          return saveModels(candidateNames().filter((n) => n === currentModel || chosen.has(n)));
        };
        const addTyped = async () => {
          const name = modelFilter.value.trim();
          if (!name) return;
          if (!candidateNames().includes(name)) modelListDraft().order.push(name);
          modelFilter.value = "";
          await setChosen(name, true);
        };
        const drawModelsList = () => {
          const mode = modeNow();
          const chosen = new Set(p.models || []);
          const discovered = new Set(listed || []);
          [...modelMode.children].forEach((b, i) => {
            const on = (i === 0) === (mode === "all");
            b.classList.toggle("on", on);
            b.setAttribute("aria-pressed", String(on));
          });
          modelTools.hidden = checklist.hidden = mode === "all";
          modelStatus.textContent = mode === "all"
            ? (listed?.length
              ? tr("Everything the service offers ($1 right now), asked each time the picker opens.", listed.length)
              : tr("Everything the service offers, asked each time the picker opens."))
            : chosen.size
              ? tr("Only the $1 turned on below. The service is not asked.",
                chosen.size)
              : tr("Turn on the models to list. Until then the picker shows everything the service offers.");
          if (mode === "all") { checklist.replaceChildren(); return; }
          const all = candidateNames();
          const query = modelFilter.value.trim();
          const needle = query.toLowerCase();
          // a check that finishes while the person works down the list must not drop their place
          const focusedName = checklist.contains(document.activeElement)
            ? document.activeElement.closest(".model-row")?.dataset.name : null;
          const scrolled = checklist.scrollTop;
          checklist.replaceChildren();
          for (const name of all.filter((n) => !needle || n.toLowerCase().includes(needle))) {
            const row = el("div", "model-row");
            row.dataset.name = name;
            const inUse = name === currentModel;
            row.append(el("span", "model-row-name", name));
            if (inUse) row.append(el("span", "model-row-mark", tr("in use")));
            // worth a word only against a list the service did give
            if (listed?.length && !discovered.has(name)) {
              row.append(el("span", "model-row-mark", tr("not listed by the service")));
            }
            const sw = toggle(inUse || chosen.has(name), (on) => guard(() => setChosen(name, on))(), name);
            sw.disabled = inUse;             // the composer shows the in-use model only when the list has it
            if (inUse) sw.title = tr("The model in use is always listed");
            row.append(sw);
            checklist.append(row);
          }
          if (query && !all.includes(query)) {
            const add = el("button", "model-row model-row-add");
            add.type = "button";
            add.append(icon("plus"), el("span", "model-row-name", tr("Add “$1”", query)));
            add.addEventListener("click", () => guard(addTyped)());
            checklist.append(add);
          }
          if (focusedName) {
            [...checklist.querySelectorAll(".model-row")].find((r) => r.dataset.name === focusedName)
              ?.querySelector(".switch")?.focus();
            checklist.scrollTop = scrolled;
          }
        };
        modelFilter.addEventListener("input", drawModelsList);
        modelFilter.addEventListener("keydown", (event) => {
          if (event.key === "Enter") { event.preventDefault(); guard(addTyped)(); }
        });
        const modelTools = el("div", "model-list-tools");
        modelTools.append(modelFilter);
        modelsCard.append(modelTools, checklist);
        drawModelsList();
        const updateModels = (check) => {
          listed = check?.models;
          const selected = picker.value;
          fillPicker();
          if ([...picker.options].some((o) => o.value === selected)) picker.value = selected;
          const offered = p.models?.length ? p.models : listed;
          const detail = modelsView.pendingDefault === p.id && !offered?.length
            ? tr("Choose a model to start using this connection.")
            : check?.pending ? tr("Loading the models this service offers…")
              : !offered?.length
                ? tr("Choose Other model to type a model ID.")
                : tr("Pick one, or choose Other model to type one.");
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
        const efforts = [["", tr("Default")], ["low", tr("Low")], ["medium", tr("Medium")],
          ["high", tr("High")]];
        const effortNow = p.config.reasoning_effort || "";
        if (effortNow && !efforts.some(([v]) => v === effortNow)) efforts.push([effortNow, effortNow]);
        rows.push(sub(tr("Thinking"), tr("How hard the model thinks before it answers."),
          seg(efforts, effortNow, guard(async (v) => {
          await save(p, { reasoning_effort: v || null });
          toast(tr("Saved"));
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
        rows.push(iconSettings(p, line, sub));
        const more = el("div", "card conn-sub conn-links");
        const advanced = button(tr("Advanced settings"), () => {
          modelsView.advanced = p.id; panels.models(body, sid, options);
        }, "quiet-btn");
        more.append(advanced);
        if (!isDefault) {
          more.append(button(tr("Delete connection"), async () => {
            if (!await danger(tr("Delete connection?"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept."),
                tr("Delete connection"))) return;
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
        const cancel = data.items.length ? button(tr("Cancel"), () => { modelsView.adding = null; draw(); },
          "quiet-btn") : null;
        if (modelsView.adding === "pick") {
          nodes.push(heading(tr("Add a connection"), ...(cancel ? [cancel] : [])),
            text(tr("Choose the service you have an account with.")));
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
            const hint = preset.id === "copilot" ? tr("Your Copilot subscription, official SDK")
              : preset.id === "chatgpt" ? tr("Your ChatGPT plan, no key")
              : ["ollama", "lmstudio"].includes(preset.id) ? tr("Runs on this computer")
                : preset.id === "custom" ? tr("Any compatible endpoint")
                  : preset.config.auth === "google" ? tr("Google Cloud sign-in, no key")
                    : tr("API key");
            const words = el("span", "words");
            const title = preset.id === "chatgpt" ? "ChatGPT" : serviceName(preset).replace(/ \(local\)$/, "");
            words.append(el("b", "", title),
              el("span", "", hint));
            tile.append(preset.id === "custom" ? brandTile([], preset.name)
              : serviceTile(preset.id, preset.name), words);
            tile.addEventListener("click", () => { modelsView.adding = preset.id; draw(); });
            grid.append(tile);
          }
          nodes.push(grid);
          return nodes;
        }
        const preset = data.presets.find((p) => p.id === modelsView.adding);
        const back = button(tr("Other services"), () => { modelsView.adding = "pick"; draw(); },
          "quiet-btn back-link");
        back.prepend(icon("back"));
        const name = preset.id === "chatgpt" ? "ChatGPT" : preset.id === "custom" ? "" : serviceName(preset);
        nodes.push(back, heading(name ? tr("Connect $1", name)
          : tr("Connect a compatible service"), ...(cancel ? [cancel] : [])));
        const rows = [];
        const config = { ...preset.config };
        const fieldsOf = {};
        const domestic = Object.hasOwn(mainland, preset.id);
        const importing = domestic || ["custom", "ollama", "lmstudio"].includes(preset.id);
        const compatible = () => importing && config.provider !== "anthropic";
        const presetRef = domestic ? { preset: preset.id } : {};
        const named = textBox(name, "text", tr("e.g. Work gateway"));
        named.setAttribute("aria-label", tr("Name"));
        if (preset.id === "custom") {
          rows.push(card(tr("Name"), tr("How it is listed here."), named));
          fieldsOf.api_base = textBox("", "url", "https://…/v1");
          fieldsOf.api_base.setAttribute("aria-label", tr("Address"));
          rows.push(card(tr("Address"), tr("The service's API address, usually ending in /v1."), fieldsOf.api_base));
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
          fieldsOf.api_base.setAttribute("aria-label", tr("Address"));
          rows.push(card(tr("Address"), preset.id === "volcengine"
            ? tr("Use your model or endpoint ID.", "可输入已开通的模型 ID 或推理接入点 ID。")
            : "Chat Completions", fieldsOf.api_base));
        } else if (config.auth === "none") {
          fieldsOf.api_base = textBox(config.api_base || "", "url", "http://localhost…");
          fieldsOf.api_base.setAttribute("aria-label", tr("Address"));
          rows.push(card(tr("Address"), tr("Where it runs on this computer."),
            fieldsOf.api_base));
        }
        // what a service's address leaves open (Amazon Bedrock's region, an Azure resource), and the name Azure
        // calls a model by: asked here and filled in when the connection is added
        const placeNames = { region: [tr("Region"),
          tr("Where your account's models are enabled, like us-east-1.")], resource: [tr("Resource"),
          tr("Your resource's name, as it appears in its endpoint address.")],
          project: [tr("Project"), tr("Your Google Cloud project's ID, as `gcloud config get project` shows it.")] };
        const places = Object.entries(preset.places || {}).map(([place, spec]) => {
          const [title, hint] = placeNames[place] || [place, ""];
          const box = textBox(spec.value || "", "text", { region: "us-east-1", project: "my-project" }[place]
            || "my-resource");
          box.setAttribute("aria-label", title);
          rows.push(card(title, hint, box));
          return { place, spec, box };
        });
        const deployment = preset.deployment ? textBox(config.model || "", "text", config.model || "") : null;
        if (deployment) {
          deployment.setAttribute("aria-label", tr("Deployment"));
          rows.push(card(tr("Deployment"), tr("The name the model was given when it was deployed."), deployment));
        }
        const key = textBox("", "password", tr("Paste your API key"));
        key.autocomplete = "new-password";
        key.setAttribute("aria-label", tr("API key", "API 密钥"));
        if (config.auth === "api_key") {
          const known = data.items.find((p) => p.config.api_key_env && p.config.api_key_env === config.api_key_env
            && p.credential?.ready);
          rows.push(card(tr("API key"), preset.id === "custom"
            ? tr("Leave empty if the service does not require a key.", "服务无需认证时可留空。")
            : known ? tr("Already on this computer; leave empty to use it.")
              : name ? tr("From your $1 account.", name)
                : tr("From your service account."), key));
        }
        // Vertex AI: no key; requests are signed with the Google Cloud sign-in Google's own tools keep
        if (config.auth === "google") rows.push(card(tr("Google Cloud sign-in"),
          preset.signin || tr("Found on this computer; requests are signed with it.")));
        let discovered = null, revision = 0;
        const status = el("span", "connection-check-status");
        status.setAttribute("role", "status");
        const model = textBox(config.model || "", "text", tr("Enter a model ID manually", "也可手动输入模型 ID"));
        model.setAttribute("aria-label", tr("Model ID"));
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
            status.textContent = tr("Enter the service's address.");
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
              ? tr(got.models.length === 1 ? "$1 model found." : "$1 models found.", got.models.length)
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
        rows.push(card(tr("Use for new conversations"), "", toggle(true, (on) => { asDefault = on; },
          tr("Use for new conversations"))));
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
            for (const { place, spec, box } of places) {
              const value = box.value.trim();
              if (!new RegExp(`^(?:${spec.pattern})$`).test(value)) throw new Error(tr(`Enter ${spec.what}.`));
              address = address.replace(`{${place}}`, value);
            }
            config.api_base = address;
          }
          if (deployment) {
            if (!deployment.value.trim()) throw new Error(tr("Enter the deployment's name."));
            config.model = deployment.value.trim();
          }
          if (preset.id === "custom" && !config.api_base) throw new Error(tr("Enter the service's address."));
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
            ? { id: unfinished.id, name: unfinished.name, config: unfinished.config, preset: config,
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
          toast(tr("Connection added"));
        };
        if (preset.id === "copilot") {
          const ready = data.items.some((p) => p.config.provider === "copilot" && p.credential?.ready);
          nodes.push(actions(tr("Authorize with a GitHub device code. Requires freehand-ai[copilot]."),
          button(ready ? tr("Add") : tr("Sign in with GitHub"),
            () => ready ? create() : signIn(create, "copilot"), "ink")));
        } else if (preset.id === "chatgpt") {
          const ready = data.items.some((p) => serviceOf(p)?.id === "chatgpt" && p.credential?.ready);
          nodes.push(actions(tr("Opens ChatGPT in your browser to sign in."),
            button(ready ? tr("Add") : tr("Sign in with ChatGPT"),
              () => ready ? create() : signIn(create), "ink")));
        } else nodes.push(actions("", button(tr("Add connection"), create, "ink")));
        return nodes;
      };
      // SDK startup can take time on first use; keep polling until the device code is ready.
      const signIn = async (then, service = "chatgpt", agreed = false) => {
        // The action may be at the bottom of a scrolled page. Reveal each new message without moving focus.
        const reveal = (node) => { if (active(node)) node.scrollIntoView({ block: "nearest" }); };
        let signin;
        const version = ++signInVersion;
        const current = () => version === signInVersion && active(body);
        body.querySelector(".signin-notice")?.remove();       // one failure shown, however often it is tried
        try {
          ({ signin } = await api("/api/login", agreed ? { service, allow_plaintext: true } : { service }));
        } catch (error) {
          if (!current()) return;
          const notice = el("div", "card signin-notice", "");
          notice.append(text(error.message, "wb-error"));
          notice.setAttribute("role", "alert");
          body.prepend(notice);
          reveal(notice);
          return;
        }
        if (!current()) return;
        if (signin?.consent) {
          // Copilot's runtime runs with its keychain off: the person agrees to a credential file before any device
          // code is issued, instead of authorizing on GitHub and being refused afterwards.
          const ask = el("div", "card signin-consent",
            tr("Freehand runs the official Copilot runtime with its system keychain turned off, so your "
                + "GitHub sign-in is kept in a file under $1 instead of the keychain.", signin.consent));
          ask.setAttribute("role", "group");
          // Keep the original button busy through consent and the device flow. A second poller for the
          // same SDK login would otherwise run the connection callback twice.
          const accepted = await new Promise((resolve) => {
            ask.append(actions("", button(tr("Cancel"), () => resolve(false)),
              button(tr("Continue"), () => resolve(true), "ink")));
            body.querySelector(".signin-consent")?.remove();
            body.prepend(ask);
          });
          ask.remove();
          if (accepted && active(body)) return signIn(then, service, true);
          return;
        }
        let opened = false;
        const notice = el("div", "card signin-notice", tr("Starting sign-in…"));
        notice.setAttribute("role", "status");
        body.prepend(notice);
        reveal(notice);
        try {
          for (let i = 0; i < 400 && current(); i++) {
            if (signin?.error) throw new Error(signin.error);
            if (signin?.url && !opened) {
              opened = true;
              window.open(signin.url, "_blank", "noopener");
              const link = el("a", "", tr("Open sign-in page"));
              link.href = signin.url; link.target = "_blank"; link.rel = "noopener noreferrer";
              notice.replaceChildren(text(signin.code
                ? tr("Enter code $1 on GitHub.", signin.code)
                : tr("Finish signing in in your browser.")), link);
              reveal(notice);
            }
            if (signin?.done) { await then(); notice.remove(); return; }
            await new Promise((r) => setTimeout(r, 1500));
            if (!current()) return;
            const next = await api(withCwd("/api/settings")).catch(() => null);
            // Settings reports the latest sign-in across services. An untagged result belongs to ChatGPT.
            if (next?.signin && (next.signin.service ?? "chatgpt") !== service) {
              notice.remove();
              return;
            }
            if (next?.signin) signin = next.signin;
          }
          if (current()) throw new Error(tr("Sign-in timed out. Try again."));
        } catch (error) {
          if (current()) notice.replaceChildren(text(error.message, "wb-error"));
          notice.setAttribute("role", "alert");
          reveal(notice);
        }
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
      const policy = field(tr("Shell environment policy"), values.shell_environment_policy
        ? JSON.stringify(values.shell_environment_policy, null, 2) : "", "textarea");
      policy.input.setAttribute("aria-label", tr("Shell environment policy"));
      policy.wrap.querySelector("span").append(el("small", "", tr("Which variables commands see (JSON)")));
      const save = button(tr("Save"), async () => {
        const next = { unbounded_connection_retries: network };
        for (const [key, node] of Object.entries(nodes)) next[key] = node.value.trim() ? Number(node.value) : null;
        const typed = policy.input.value.trim();
        try { next.shell_environment_policy = typed ? JSON.parse(typed) : null; }
        catch { throw new Error(tr("The shell environment policy must be JSON.")); }
        await post("advanced", { values: next });
        toast(tr("Saved for new conversations"));
      }, "ink");
      body.replaceChildren(disclosure(tr("Commands and network"),
        number("bash_timeout_s", tr("Command timeout"), tr("How long one shell command may run"), "s"),
        number("request_max_retries", tr("Request retries"), tr("When a request fails")),
        number("stream_max_retries", tr("Reconnects"), tr("When a reply's stream breaks")),
        number("stream_idle_timeout_ms", tr("Silence before reconnecting"), "", "ms"),
        number("retry_budget_s", tr("Retry wait budget"), tr("Optional; excludes request time"), "s"),
        card(tr("Wait for the network"), tr("Keep retrying while the connection is down"),
          toggle(network, (on) => { network = on; }, tr("Wait for the network"))),
        policy.wrap,
        actions(tr("New conversations use these."), save)));
    },
    async connections(body, sid, options = {}) {
      let data = await request("connections");
      if (!active(body)) return;
      let selected = data.items.find((p) => p.id === options.connectionId)
        || data.items.find((p) => p.id === data.active);
      let dirty = false;
      const discard = async () => !dirty || await confirmDialog(tr("Discard unsaved changes?"),
        tr("The saved connection will not change."), tr("Discard changes"));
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
        const said = { environment: tr("Key from environment"), saved: tr("Key saved"),
          "sign-in": tr("Signed in"), none: tr("No key needed") }[source];
        return [p.config.model || p.default_model || tr("Service default"),
          said || (signs ? tr("Sign in below") : tr("Needs a key")), !said];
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
          const tile = connectionMark(p, data.presets);
          const what = el("div", "what");
          // a name the person gave is theirs: "Gateway" stays Gateway in Chinese too
          what.append(el("b", p.name ? "raw" : "", p.name || tr("New connection")));
          if (p.id) {
            const [model, state, missing] = status(p);
            const line = el("span", "svc-line");
            line.append(el("span", "svc-detail mono", model), el("span", missing ? "state warn" : "state", state));
            what.append(line);
          } else what.append(el("span", "", tr("Not saved yet")));
          row.append(tile, what);
          if (isDefault) {
            const badge = el("span", "svc-default");
            badge.append(icon("check"), el("span", "", tr("Default")));
            badge.title = tr("New conversations use this connection");
            row.append(badge);
          } else if (p.id) {
            const makeDefault = button(tr("Make default"), async () => {
              if (dirty) throw new Error(tr("Save or cancel your changes first."));
              await post("connection", { id: p.id, operation: "activate" });
              await loadOverview();
              await reload(p.id);
              toast(tr("New conversations will use $1", p.name));
            });
            makeDefault.classList.add("reveal");
            row.append(makeDefault);
          }
          if (p.id && !editing) {
            row.tabIndex = 0;
            row.title = tr("Edit this connection");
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
        const add = button(tr("Add connection"), async () => {
          if (!await discard()) return;
          const preset = data.presets[0];
          await redraw({ name: "", config: { ...preset.config }, preset: preset.id });
        }, "quiet-btn");
        add.prepend(icon("plus"));
        add.disabled = !profile.id;
        const editor = el("div", "connection-editor");
        const title = profile.id ? tr("Edit $1", profile.name)
          : tr("New connection");
        body.replaceChildren(heading(tr("Connections"), add), list, heading(title), editor);
        const footer = [];
        if (profile.id && profile.id !== data.active) footer.push(button(tr("Delete connection"),
          async () => {
            if (!await danger(tr("Delete connection?"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept."),
                tr("Delete connection"))) return;
            await post("connection", { operation: "delete", id: profile.id, confirm: true });
            await reload(data.active);
          }, "danger quiet-btn delete"));
        footer.push(button(profile.id ? tr("Cancel changes") : tr("Cancel"), async () => {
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
      const profileName = textBox(profile?.name || "", "text", tr("e.g. Work gateway"));
      profileName.setAttribute("aria-label", "Connection name");
      let makeDefault = false, removeKey = false;
      const protocols = { "openai-responses": "OpenAI Responses", "openai-chat": "OpenAI Chat Completions",
        anthropic: "Anthropic Messages", copilot: "GitHub Copilot (official SDK)" };
      const provider = select(data.providers.map((p) => [p, protocols[p] || p]), values.provider || "openai-responses");
      provider.setAttribute("aria-label", "Protocol");
      const authentication = select([["auto", tr("Automatic")], ["api_key", tr("API key")],
        ["chatgpt", tr("ChatGPT sign-in")], ["google", tr("Google Cloud sign-in")],
        ["none", tr("No authentication")]],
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
      const key = textBox("", "password", profile && !ready ? tr("Paste your API key")
        : tr("Leave empty to keep the saved key"));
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
        + "Signing in and choosing a default connection are separate steps."));
      const showSignIn = () => { signInHint.hidden = authentication.value !== "chatgpt"; };
      authentication.addEventListener("change", showSignIn);
      showSignIn();
      const model = entry("model", profile ? tr("Model") : tr("Default model"),
        profile ? tr("Any model ID the service offers; empty uses its default.")
          : tr("Exact model ID. Custom IDs are welcome; empty uses the service default."),
            data.defaults?.models?.[provider.value] || "");
      model.classList.add("model-row");
      fields.model.setAttribute("aria-label", tr("Default model"));
      provider.addEventListener("change", () => {
        fields.model.placeholder = data.defaults?.models?.[provider.value] || "";
      });
      const effort = entry("reasoning_effort", tr("Reasoning effort"),
        tr("A level your model supports, such as low, medium or high."), data.defaults?.reasoning_effort || "high");
      const tierSelect = (value, inherited = false) => {
        const choices = [["", inherited ? tr("Inherit connection")
          : tr("Unspecified (server default)")],
        ["default", tr("Standard (default)")],
        ["priority", tr("Priority (fast mode)")],
        ["auto", tr("Automatic (auto)")], ["flex", "Flex (flex)"],
        ["fast", "Fast (fast)"], ["ultrafast", "Ultrafast (ultrafast)"], ["scale", "Scale (scale)"]];
        // Preserve explicit values from newer APIs or compatible services when editing other settings.
        if (value && !choices.some(([key]) => key === value)) choices.push([value, value]);
        return select(choices, value || "");
      };
      const tier = tierSelect(values.service_tier);
      tier.setAttribute("aria-label", tr("Processing tier"));
      fields.service_tier = tier;
      const tierCard = card(tr("Processing tier"), tr(
        "Unspecified sends no tier. Model and effort stay unchanged. Availability and pricing depend on the service; "
          + "Priority/Fast can cost more. ChatGPT plan support is not confirmed. Applies to new conversations only."),
            tier);
      const tierRows = [tierCard];
      const showTiers = () => {
        for (const row of tierRows) row.hidden = provider.value !== "openai-responses";
      };
      provider.addEventListener("change", showTiers);
      showTiers();
      const connection = [
        card(tr("Protocol"), tr("How Freehand talks to the service"), provider),
        entry("api_base", tr("Endpoint"),
          tr("Empty: the service's own. OpenAI APIs usually include /v1."), "https://…"),
        card(tr("Authentication"), tr("Automatic prefers ChatGPT on OpenAI's own endpoint. "
          + "Use API key for compatible services, or no authentication for a local server."), authentication),
        entry("api_key_env", tr("Key variable"), tr("Environment first, then saved credentials. "
          + "Use a separate variable for a custom service to avoid reusing another service's key."),
        "CUSTOM_API_KEY"),
      ];
      const keyState = { environment: tr("From the environment variable"),
        saved: tr("Saved on this computer. Paste a new one to replace it.") };
      const keyCard = profile
        ? card(tr("API key"), keyState[profile.credential?.source]
          || tr("Needed before this connection can be used."), key)
        : card(tr("Endpoint key"), tr("Optional replacement. Stored in auth.json, not config.json. "
          + "A key from the environment takes priority."), key);
      if (profile && !ready && profile.id) keyCard.classList.add("needs");
      if (!profile) connection.push(keyCard);
      if (profile?.credential?.saved) connection.push(card(tr("Remove saved key"), tr(
        "Applied when saving. Shared key variables affect other connections too; "
          + "environment variables stay unchanged."),
      toggle(false, (on) => { removeKey = on; forgetChoices(); }, tr("Remove saved key"))));
      const budgets = [
        entry("context_window", tr("Context window"), tr(
          "Tokens available for context. Your entry overrides the connection's catalog defaults."), "", "tokens"),
        entry("max_output_tokens", tr("Output token limit"), tr(
          "Maximum tokens per reply. ChatGPT sign-in ignores this setting."), "", "tokens"),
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
          "Model limits filled in · Saved for this model only. Your entries are kept; service limits may differ.")
          : Object.keys(saved).length && !manualLimits.size ? tr(
            "This model inherits connection defaults. Empty output uses the runtime default.")
          : found ? tr("Your manual limits are kept. You can also set limits for individual models below.")
          : failed ? tr("Could not read the local catalog. You can still enter limits manually.")
          : id ? tr("No limits in the local catalog. Enter your service's limits, or leave empty for defaults.")
          : tr("Choose or type a model ID to fill limits from the local catalog. No network lookup is needed.");
      };
      fields.model.addEventListener("input", () => {
        ++limitsRevision;
        clearTimeout(limitsTimer);
        limitsTimer = setTimeout(refreshLimits, 150);
      });
      fields.model.addEventListener("change", () => { void refreshLimits(); });
      const requestFields = [
        jsonField("gateway", tr("Gateway (JSON)"), tr(
          "Uses api_base, api_key_env, accounts and optional anthropic_api_base. Overrides the endpoint; "
            + "routes by model name.")),
        jsonField("request_extra", tr("Extra request parameters (JSON)"), tr(
          "Chat Completions only. For example: {\"temperature\": 0.7}. Not applied to Responses or Anthropic.")),
      ];
      const modelOptions = el("div", "model-overrides");
      modelOptions.append(el("h4", "", tr("Per-model overrides")), text(tr(
        "Settings for one model ID of this connection. Empty fields use the connection's own.")));
      const modelRows = [];
      const addModel = (id = "", values = {}) => {
        const box = el("div", "connection-model-row");
        const idField = field(tr("Model ID"), id);
        idField.input.setAttribute("aria-label", "Override model ID");
        const inputs = {};
        for (const [key, title] of [["reasoning_effort", tr("Reasoning effort")],
          ["context_window", tr("Context window")],
          ["max_output_tokens", tr("Output token limit")]]) {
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
        const tierRow = field(tr("Processing tier"), "");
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
        const extra = field(tr("Extra parameters (Chat only, JSON)"),
          values.request_extra ? JSON.stringify(values.request_extra, null, 2) : "", "textarea");
        extra.input.setAttribute("aria-label", "Override request_extra");
        inputs.request_extra = extra.input;
        box.prepend(idField.wrap);
        box.append(extra.wrap, button(tr("Remove model override"), () => {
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
      addOverride.append(button(tr("Add model override"), () => {
        addModel(); modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
      }));
      modelOptions.append(addOverride);
      for (const [id, config] of Object.entries(values.model_options || {})) addModel(id, config);
      const connectionState = () => JSON.stringify([provider.value, authentication.value, fields.api_base.value,
        fields.api_key_env.value, fields.gateway.value, key.value, removeKey]);
      let savedConnection = connectionState(), saving = false;
      const choices = select([["", tr("Choose a model…")]], "", (picked) => {
        if (picked) {
          fields.model.value = picked;
          fields.model.dispatchEvent(new Event("input", { bubbles: true }));
          void refreshLimits();
        }
      });
      choices.setAttribute("aria-label", "Available models");
      const available = card(tr("Available models"),
        tr("From this saved connection. You can also type a custom ID below."),
        choices);
      const checkCard = profile?.id ? connectionCheckCard(profile.id, view.session,
        () => !saving && connectionState() === savedConnection) : null;
      const forgetChoices = () => { available.remove(); checkCard?.updateCheck(); };
      for (const node of [provider, authentication, fields.api_base, fields.api_key_env, fields.gateway, key]) {
        node.addEventListener("input", forgetChoices);
        node.addEventListener("change", forgetChoices);
      }
      const browse = button(tr("Load models"), async () => {
        if (connectionState() !== savedConnection) {
          toast(tr("Save connection changes before loading models."));
          return;
        }
        const connection = savedConnection;
        if (profile && !profile.id) {
          toast(tr("Save this connection before loading models."));
          return;
        }
        const got = profile ? await checkConnection(profile.id, view.session) : await api(withCwd("/api/models"));
        if (!active(body) || saving || connectionState() !== connection) return;
        if (got.error) throw got.error;
        for (const [id, info] of Object.entries(got.metadata || {})) metadata.set(id, info);
        choices.replaceChildren();
        for (const [id, label] of [["", tr("Choose a model…")],
          ...got.models.map((id) => [id, id])]) {
          const option = el("option", "", label); option.value = id; choices.append(option);
        }
        if (got.models.length) model.before(available);
        else {
          available.remove();
          toast(tr("No models listed. You can still enter a custom ID."));
        }
      });
      // a link under the field it fills, so the box lines up with every other box
      browse.className = "link-btn load-models";
      model.querySelector(".what").append(browse);
      const save = button(profile ? tr("Save") : tr("Save defaults"), async () => {
        const selectedModel = fields.model.value.trim();
        await refreshLimits();
        if (fields.model.value.trim() !== selectedModel) throw new Error(tr(
          "The selected model changed. Review its limits and save again."));
        const next = { provider: provider.value, auth: authentication.value };
        // Preserve advanced image budgets that have no dedicated form field.
        if (values.image_max_bytes) next.image_max_bytes = values.image_max_bytes;
        if (!modelOnly) next.unbounded_connection_retries = network;
        const overrides = Object.create(null);
        for (const entry of modelRows.filter((r) => r.box.isConnected)) {
          const id = entry.id.value.trim();
          if (!id || Object.hasOwn(overrides, id)) throw new Error(tr(
            "Each override needs a unique model ID."));
          overrides[id] = {};
          const bytes = values.model_options?.[id]?.image_max_bytes;
          if (bytes) overrides[id].image_max_bytes = bytes;
          for (const [key, input] of Object.entries(entry.inputs)) {
            const value = input.value.trim();
            if (!value || (key === "service_tier" && provider.value !== "openai-responses")) continue;
            if (key === "request_extra") {
              try { overrides[id][key] = JSON.parse(value); }
              catch { throw new Error(tr("Extra parameters must be valid JSON.")); }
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
            } catch { throw new Error(tr("$1 must be a JSON object.", name)); }
          } else next[name] = !typed ? null : numbers.has(name) ? Number(typed) : typed;
        }
        next.model_options = Object.keys(overrides).length ? overrides : null;
        const name = next.gateway?.api_key_env || next.api_key_env
          || (next.provider === "anthropic" ? "ANTHROPIC_API_KEY" : "OPENAI_API_KEY");
        if (key.value && !/^[A-Z_][A-Z0-9_]{0,100}$/.test(name)) {
          throw new Error(tr("Use an uppercase key variable, such as CUSTOM_API_KEY."));
        }
        if (authentication.value === "chatgpt" && (next.provider !== "openai-responses" || next.gateway
            || next.api_base && next.api_base.replace(/\/+$/, "") !== "https://api.openai.com/v1")) {
          throw new Error(tr("ChatGPT sign-in is only for the official OpenAI Responses endpoint."));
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
            catch (error) { throw new Error(tr("Defaults saved, but the key was not saved: ") + error.message); }
            key.value = "";
          }
          savedConnection = connectionState();
          await loadOverview();
          if (!view.session) { view.models = null; drawModel(); log.replaceChildren(welcome()); }
          if (options.saved) await options.saved(result);
          toast(profile && !options.isDefault && !makeDefault ? tr("Connection saved")
            : tr("Defaults saved for new conversations"));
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
        identity.push(card(tr("Service"), tr("A known service, or any compatible endpoint."), presets));
      }
      if (profile) identity.push(card(tr("Name"), "", profileName));
      const forNew = profile && !profile.id ? [card(tr("Use for new conversations"), "",
        toggle(false, (on) => { makeDefault = on; }, tr("Use for new conversations")))] : [];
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
          disclosure(tr("Endpoint and authentication"), ...connection, ...requestFields),
          disclosure(tr("Per-model overrides"), modelOptions),
          actions("", ...(options.footer || []), save));
      }
      if (profile && !profile.id && profile.preset === "custom") body.querySelector("details").open = true;
      void refreshLimits();
    },
    agents: plusPanel("agents"),
    mcp: plusPanel("mcp"),
    skills: plusPanel("skills"),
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
      const font = select([["system", "System"], ["serif", "Serif"],
        ["mono", "Monospace"]], prefs.font, (v) => change("font", v));
      // a size to pick from a list, as in the system's own settings, not a number to type and check
      const px = Math.min(22, Math.max(12, Number(prefs.size) || 14));
      const sizes = [...new Set([12, 13, 14, 15, 16, 17, 18, 20, 22, px])].sort((a, b) => a - b);
      const fontSize = select(sizes.map((n) => [String(n), `${n} px`]), String(px), (v) => change("size", Number(v)));
      const language = select(languages, prefs.language, (v) => change("language", v));
      font.setAttribute("aria-label", "Font"); fontSize.setAttribute("aria-label", "Font size");
      language.setAttribute("aria-label", "Language");
      body.append(el("h3", "", "Theme and spacing"),    // the page itself is "Appearance"
        card("Theme", "System follows your computer's light or dark setting", seg([["system", "System", "monitor"],
          ["light", "Light", "sun"], ["dark", "Dark", "moon"]], themeNow, async (choice) => {
          applyTheme(choice);                           // at once, before the server has it
          try { await api("/api/settings", { key: "web_theme", value: choice, ...locationBody() }); }
          catch (err) { toast(err.message); }
          if (active(body)) open("appearance");
        })),
        card("Density", "Room between lines of lists and messages",
          seg([["comfortable", "Comfortable"], ["compact", "Compact"]], prefs.density,
            (v) => { change("density", v); open("appearance"); })),
        el("h3", "", "Text"),
        card("Font", "Of conversations and the message box", font),
        card("Font size", "", fontSize),
        el("h3", "", "Language"),
        card("Language", "Of Freehand's own words; the model answers in yours",
          language));
    },
    async shortcuts(body) {
      body.replaceChildren();
      const bindings = recall("freehand.keybindings", {});
      for (const [id, fallback] of Object.entries(defaultKeys)) {
        const title = { new: tr("New conversation"), switcher: tr("Go anywhere"),
          settings: tr("Settings"), sidebar: tr("Show or hide the sidebar"),
          terminal: tr("Terminal"), panel: tr("Side panel"), files: tr("Files"),
          git: "Git", tasks: tr("Activity"), health: tr("About") }[id] || label(id);
        const bind = button(pretty(bindings[id] || fallback), () => {
          bind.textContent = tr("Press keys…");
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
        bind.title = tr("Choose, then press the new keys. Esc keeps this one.");
        body.append(card(title, "", bind));
      }
      body.append(actions("", button(tr("Restore defaults"), () => { keep("freehand.keybindings", {});
        syncKeys(); open("shortcuts"); }, "quiet-btn")));
    },
    async health(body) {
      const data = await request("health");
      if (!active(body)) return;
      const draftError = window.freehandStorage?.error;
      const help = [];
      help.push(card(tr("Diagnostics"), tr("The service's state for a bug report, without your files or "
        + "keys"), button(tr("Copy diagnostics"),
        () => copy(JSON.stringify({ ...data, home: "[local user directory]", origin: location.origin,
          draft_error: window.freehandStorage?.error || null }, null, 2)))));
      help.push(card(tr("The message box"), tr("What you are writing is saved as you type"),
        button(tr("Flush drafts"), async () => {
        keepDraft(); saveDrafts(); await window.freehandStorage.flush(); toast(tr("Drafts saved"));
      }), button(tr("Export current draft"), () => {
        const blob = new Blob([JSON.stringify({ text: input.value, files: view.files, images: view.images },
          null, 2)], { type: "application/json" });
        const link = el("a"); link.href = URL.createObjectURL(blob); link.download = "freehand-draft.json";
        link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 5000);
      })));
      if (desktop?.restartService) help.push(card(tr("Restart the service"), tr("Running turns stop a "
        + "restart. Terminals close; conversations and drafts are kept."), button(tr("Restart service…"), async () => {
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
        }, "manage-git")) : card("Git", "", value(data.git ? tr("Available") : tr("Not found")));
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
            ["", tr("Off")],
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
              ["", tr("Off")],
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
          help.push(card(tr("Automatic updates"),
            tr("Check for new versions at startup and periodically in the background.",
              "启动时及后台定期检查新版本更新。"),
            channel,
            toggle(dp.autoCheckUpdates !== false, async (on) => {
              await desktop.setDesktopPrefs({ autoCheckUpdates: on });
              toast(on ? tr("Automatic update checks enabled", "已开启自动检查更新")
                : tr("Automatic update checks disabled", "已关闭自动检查更新"));
            }, tr("Automatic updates"))));
        }
      } else if (desktop?.automaticUpdates) {
        const enabled = await desktop.automaticUpdates();
        if (!active(body)) return;
        const title = tr("Automatic updates");
        const control = toggle(enabled, async (next) => {
          control.disabled = true;
          try { await desktop.automaticUpdates(next); }
          catch {
            control.setAttribute("aria-checked", String(!next));
            toast(tr("Could not save update preference"));
          } finally { control.disabled = false; }
        }, title);
        const detail = desktop.platform === "darwin"
          ? tr("Download in the background. Install manually from Finder.")
          : tr("Download in the background and install on quit when idle.");
        help.push(card(title, detail, control));
      }
      if (desktop?.checkUpdates) help.push(card(tr("Updates"), "", button(tr("Check for updates"),
        async () => { const result = await desktop.checkUpdates(); toast(result.message); })));
      if (desktop?.platform === "win32" && desktop.quitFreehand) {
        const quit = button(tr("Quit Freehand completely"), () => desktop.quitFreehand());
        quit.title = "Ctrl+Q";
        help.push(card(tr("Application"), tr("Closing the window hides Freehand in the tray. "
          + "Quitting also stops the local service."), quit));
      }
      const config = card(tr("Configuration"), data.config_ok ? "" : data.config_error,
        value(data.config_ok ? tr("Valid") : tr("Invalid")));
      if (!data.config_ok) config.append(button(tr("Back up and reset…"), async () => {
        if (await danger("Reset invalid configuration?", "The original file is backed up, never discarded.",
          "Back up & reset")) {
          const done = await post("repair-config", { confirm: true }); toast(`Backup: ${done.backup}`); open("health");
        }
      }, "danger"));
      const started = new Date(data.started * 1000).toLocaleString(freehandI18n.dateLocale());
      body.replaceChildren(el("h3", "", tr("Local service")),
        card(tr("Status"), tr("Started $1", started),
          value(data.busy ? tr("Working") : tr("Healthy · idle"))),
        card(tr("Process"), "", value(`PID ${data.pid}`)),
        gitCard,
        ...(data.shells ? [card(tr("Windows Shell", "Windows 命令行"),
          `PowerShell: ${data.shells.powershell ? tr("Available") : tr("Not found")} · `
          + `Git Bash: ${data.shells.bash ? tr("Available") : tr("Not found")}`,
          value(data.shells.active === "powershell" ? "PowerShell"
            : data.shells.active === "bash" ? "Git Bash" : tr("Not found")))] : []),
        card(tr("Storage"), tr(data.terminals === 1 ? "$1 of interface data · $2 terminal"
          : "$1 of interface data · $2 terminals",
          size(data.ui_bytes), data.terminals), value(tr("$1 free",
            size(data.disk_free)))),
        config,
        ...(draftError ? [text(draftError, "lede warn")] : []),
        el("h3", "", tr("Help")), ...help);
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
    document.documentElement.dataset.density = prefs.density;
    document.documentElement.dataset.font = prefs.font;
    document.documentElement.style.setProperty("--user-font-size", `${prefs.size || 14}px`);
    const done = window.freehandLanguage(prefs.language);
    drawUsageMeter();
    desktop?.setLanguage?.(prefs.language).catch(() => {});
    return done;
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
      label: label(s[0]), detail: settingsTab[s[0]] ? tr("Settings") : tr("Side panel"),
      run: () => open(s[0]),
    })) };
  const ready = applyAppearance();
  addEventListener("freehand-language", () => {
    // Refresh read-only views that format dates and costs. Don't restart settings editors or a sign-in.
    const readOnly = ["health", "usage", "limits", "workspaces", "trash", "shortcuts"];
    if (settingsHost && active(settingsHost) && readOnly.includes(settingsKey)) {
      void render(settingsKey, settingsHost, settingsHost.firstElementChild?.languageOptions?.());
    }
    updateConnectionChecks();
    if (view.drawer === "workbench" && selected === "tasks") void open(selected);
  });
  syncKeys();
})();
