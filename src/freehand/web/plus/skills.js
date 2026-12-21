export async function render(body, sid, ui) {
  const { tr, request, post, active, button, textBox, actions, select, heading, danger, field } = ui;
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
        if (d) out = /^description:/m.test(out)
          ? out.replace(/^description:.*$/m, `description: ${d}`) : `${out}\ndescription: ${d}`;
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
  sheet.append(heading(tr("Write a skill", "编写技能"), modeSwitch), sourceNote, nameRow, descRow,
    content.wrap, previewPane,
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
          tr("Supports GitHub blob/tree links, owner/repo/path, or HTTPS SKILL.md URLs. "
            + "Nothing is saved until you review it.",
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
        c.append(w, button(tr("Use template", "套用模板"), () =>
          edit({ name: tpl.name, description: tpl.description, text: tpl.text }, false)));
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
}
