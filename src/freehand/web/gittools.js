// Git for undo on Windows machines without one. The server downloads and verifies it (freehand/plus/gittools.py);
// the page only asks for it and shows the progress.
(() => {
  "use strict";
  const tr = (en, zh) => document.documentElement.lang === "zh-CN" ? zh : en;
  const URL_ = "/api/workbench/git-tools";
  const status = () => api(URL_);
  const send = (operation, offline = false) => api(URL_, { operation, offline });
  const mb = (n) => (n / 1e6).toFixed(1);
  const busy = (s) => ["downloading", "verifying", "extracting"].includes(s.job.state);
  const button = (name, cls, run) => {
    const node = el("button", cls, name);
    node.type = "button";
    node.addEventListener("click", guard(run));
    return node;
  };

  function errorText(code) {
    if (code === "offline") return tr("Offline package missing or invalid. Replace it and retry. No download started.",
      "离线包不存在或校验失败，请更换后重试。未发起网络下载。");
    if (code === "busy") return tr("Another window is installing Git. Try again later.",
      "其他窗口正在安装 Git，请稍后重试。");
    if (code === "download") return tr("Download or verification failed. Check your network and try again.",
      "下载或校验失败，请检查网络后重试。");
    if (code === "extract") return tr("The archive could not be unpacked. Try downloading it again.",
      "安装包解压失败，请重新下载。");
    if (code === "storage") return tr("Check disk space and folder permissions.", "请检查磁盘空间和目录权限。");
    return tr("Could not install Git.", "无法安装 Git。");
  }

  function describe(s) {
    if (s.git && !s.version) return tr("Git was found but could not run. Check your installation.",
      "检测到 Git，但无法运行，请检查安装。");
    if (s.source === "system") return tr(`Using the Git installed on this computer (${s.version}). Undo is available.`,
      `正在使用本机已安装的 Git（${s.version}），撤销功能可用。`);
    if (s.source === "bundled") return tr(`Using the downloaded MinGit (${s.version}). Undo is available.`,
      `正在使用已下载的 MinGit（${s.version}），撤销功能可用。`);
    if (s.offline) return tr("Undo is off. Install MinGit from the local archive without using the network.",
      "撤销功能未启用。可从本地离线包安装 MinGit，无需联网。");
    return tr(`Git was not found, so undo is off. Download MinGit once (about ${mb(s.size)} MB).`,
      `未找到 Git，撤销功能不可用。可一次性下载 MinGit（约 ${mb(s.size)} MB）。`);
  }

  function update(s) {
    if (view.overview) view.overview.offer_mingit = s.supported && !s.git;
    if (s.git) document.querySelectorAll(".git-offer").forEach(node => node.remove());
    else {
      const welcome = document.querySelector(".welcome");
      if (welcome?.querySelector(".where") && !welcome.querySelector(".git-offer")) offer(welcome);
    }
  }

  function offer(box, ready) {
    const row = el("div", "git-offer");
    row.append(button(tr("Enable file undo…", "启用文件撤销…"), "btn", async () => {
      await manage();
      if (view.overview && !view.overview.offer_mingit) ready?.();
    }));
    box.append(row);
  }

  async function forUndo() {
    const s = await status();
    if (!s.supported) return false;
    if (s.git) toast(tr("No snapshot for this turn. Undo starts with your next message.",
      "这一轮没有快照，从下一条消息开始记录。"));
    else await manage(s);
    return true;
  }

  async function manage(s = null) {
    s ??= await status();
    update(s);
    if (busy(s)) return progress(s);
    const choice = await openDialog((box, done) => {
      const row = el("div", "row");
      box.append(el("h2", "", tr("Git for undo", "Git（撤销功能所需）")), el("p", "", describe(s)),
        el("p", "", tr("Before every turn, undo saves a private snapshot of the working folder with Git. Your "
          + "projects' own Git history is never touched.",
        "撤销功能会在每一轮开始前，用 Git 为工作文件夹保存一份私有快照，不会改动项目自己的 Git 历史。")));
      if (!s.git) box.append(el("p", "", tr("Only future turns can be undone. Existing edits have no snapshot.",
        "安装后从下一轮开始记录快照，无法补录之前的改动。")));
      if (s.installed) row.append(button(tr("Remove…", "移除…"), "btn danger", () => done("remove")));
      row.append(button(tr("Close", "关闭"), "btn", () => done(null)));
      if (!s.git) row.append(button(s.offline ? tr("Install offline", "从离线包安装")
        : tr("Download MinGit", "下载 MinGit"), "btn ink", () => done("install")));
      box.append(row);
    }, "git-tools");
    if (choice === "remove" && await confirmDialog(tr("Remove the downloaded Git?", "移除已下载的 Git？"),
      tr("Undo turns off again unless Git is installed some other way. You can download it again at any time.",
        "如果本机没有其他 Git，撤销功能会再次关闭。可随时重新下载。"), tr("Remove", "移除"), { danger: true })) {
      try {
        update(await send("remove"));
        toast(tr("Downloaded Git removed", "已移除下载的 Git"));
      } catch { toast(tr("Could not remove Git. Close active tasks and retry.", "移除失败，请关闭运行中的任务后重试。")); }
    }
    if (choice === "install") {
      await progress(await send("install", s.offline));
    }
  }

  async function progress(initial) {
    const bar = el("progress"), detail = el("p", "", tr("Connecting…", "正在连接下载源…"));
    bar.setAttribute("aria-label", tr("Download progress", "下载进度"));
    let open = true, timer = null;
    const result = await openDialog((box, done) => {
      const row = el("div", "row");
      const pause = button(tr("Pause", "暂停下载"), "btn", () => done(null));
      row.append(pause);
      box.append(el("h2", "", tr("Installing MinGit", "正在安装 MinGit")), bar, detail, row);
      const tick = async () => {
        let s;
        try { s = initial || await status(); } catch { done("lost"); return; }
        initial = null;
        if (!open) return;
        const job = s.job;
        pause.textContent = job.state === "downloading" ? tr("Pause", "暂停下载") : tr("Cancel", "取消安装");
        bar.max = job.total;
        bar.value = job.current;
        detail.textContent = job.state === "verifying" ? tr("Checking package…", "正在校验离线包…")
          : job.state === "extracting" ? tr("Unpacking…", "正在解压…")
          : `${Math.floor(job.current / job.total * 100)}% · ${mb(job.current)} / ${mb(job.total)} MB`;
        if (!busy(s)) done(s);
        else timer = setTimeout(tick, 500);
      };
      queueMicrotask(tick);
    }, "git-tools");
    open = false;
    clearTimeout(timer);
    if (result === "lost") return toast(tr("Connection lost. Check Git in Settings.", "连接中断，请在设置里查看 Git。"));
    const final = result || await send("cancel");
    if (final.job.state === "done") {
      update(final);
      if (!final.version) return toast(tr("Git could not start. Check Settings.", "Git 无法运行，请检查设置。"));
      toast(tr("Git is ready. Turns from now on can be undone.", "Git 已就绪，之后的每一轮都可以撤销。"));
    } else if (final.job.state === "error") toast(errorText(final.job.error));
    else toast(tr("Stopping installation. Downloaded data is kept.", "正在停止安装，已下载的内容将保留。"));
  }

  window.freehandGitTools = { status, describe, manage, offer, forUndo };
})();
