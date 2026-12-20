// The Windows host owns the microphone. Only text, levels and download progress reach the page.
(() => {
  "use strict";
  if (!desktop?.voice) return;
  const tr = (en, zh) => document.documentElement.lang === "zh-CN" ? zh : en;
  const button = (name, cls, run) => {
    const node = el("button", cls, name);
    node.type = "button";
    node.addEventListener("click", guard(run));
    return node;
  };
  let session = null, progress = null;
  const mic = button("", "icon", start);
  mic.id = "voice";
  mic.append(icon("mic"));
  $("send").before(mic);
  function label() {
    mic.title = tr("Offline voice input", "离线语音输入");
    mic.setAttribute("aria-label", mic.title);
  }
  label();
  new MutationObserver(label).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  function errorMessage(code) {
    if (code === "device") return tr("No microphone detected. Connect one and try again.",
      "未检测到麦克风，请连接录音设备后重试。");
    if (code === "repair") return tr("Voice files are missing or damaged. Click the microphone to repair.",
      "语音包文件缺失或损坏，请重新点击麦克风修复。");
    if (code === "microphone") return tr("Check the default microphone and Windows desktop microphone permissions.",
      "无法录音，请检查默认麦克风，并在 Windows 隐私设置中允许桌面应用访问麦克风。");
    if (code === "download") return tr("Download or verification failed. Check your network and disk space.",
      "下载或校验失败，请检查网络和磁盘空间后重试。");
    if (code === "storage") return tr("Check disk space and folder permissions.", "请检查磁盘空间和目录权限。");
    return tr("Could not load the voice pack. Try reinstalling it in Settings → About.",
      "无法加载语音包，请在设置 → 关于中重新安装。");
  }

  async function manage(pack) {
    if (session || progress) return;
    const { ready, partial, upgrade, microphone } = pack || await desktop.voice("status");
    const choice = await openDialog((box, done) => {
      const row = el("div", "row");
      const statusText = ready
        ? tr("Voice pack installed. You can dictate without an internet connection.", "语音包已安装，可断网使用。")
        : upgrade
          ? tr("Voice engine upgraded to SenseVoice + Silero VAD (eliminates duplicate characters, improves "
              + "accuracy and adds punctuation). Download ~240 MB to update; the previous pack is removed "
              + "automatically.",
            "语音引擎已升级为 SenseVoice + Silero VAD（消除重复字、大幅降低错别字并自动加标点），需更新约 240 MB，"
              + "完成后自动清理旧版语音包。")
          : tr("Download the engine and model once (about 260 MB).", "首次使用需下载语音引擎和模型，共约 260 MB。");
      box.append(el("h2", "", tr("Offline voice input", "离线语音输入")),
        el("p", "", tr("Chinese + English · SenseVoice + Silero VAD · Auto-punctuation",
          "中英双语 · SenseVoice + Silero VAD · 自动标点")),
        el("p", "", statusText),
        el("p", "", tr("Audio is processed locally and never saved. Review the draft before sending.",
          "录音只在本机处理，不保存音频。识别结果会填入草稿，由你确认后发送。")));
      if (microphone === false) box.append(el("p", "", errorMessage("device")));
      box.append(row);
      if (partial || upgrade) row.append(button(tr("Remove…", "移除…"), "btn danger", () => done("remove")));
      row.append(button(ready ? tr("Done", "完成") : tr("Cancel", "取消"), "btn", () => done(null)));
      if (!ready) {
        const label = partial ? tr("Resume", "继续下载")
          : upgrade ? tr("Update", "更新语音包") : tr("Download", "下载语音包");
        row.append(button(label, "btn ink", () => done("download")));
      }
    }, "voice-pack");
    if (choice === "remove" && await confirmDialog(tr("Remove voice pack?", "移除本地语音包？"),
      tr("You can download it again at any time.", "移除后可随时重新下载，已保存的会话不受影响。"),
      tr("Remove", "移除"), { danger: true })) {
      const result = await desktop.voice("remove");
      toast(result.done ? tr("Voice pack removed", "语音包已移除") : errorMessage(result.error));
    }
    if (choice === "download") await download();
  }

  async function download() {
    const bar = el("progress"), detail = el("p", "", tr("Connecting…", "正在连接下载源…"));
    bar.setAttribute("aria-label", tr("Download progress", "下载进度"));
    progress = ({ current, total }) => {
      bar.max = total;
      bar.value = current;
      detail.textContent = Math.floor(current / total * 100) + "% · " + (current / 1e6).toFixed(1)
        + " / " + (total / 1e6).toFixed(1) + " MB";
    };
    try {
      const result = await openDialog((box, done) => {
        const row = el("div", "row");
        row.append(button(tr("Pause", "暂停下载"), "btn", () => done(null)));
        box.append(el("h2", "", tr("Downloading voice pack", "正在下载离线语音包")), bar, detail, row);
        desktop.voice("download").then(done, () => done({ error: "download" }));
      }, "voice-pack");
      if (!result) await desktop.voice("cancel");
      else if (result.done) toast(tr("Ready. Click the microphone to start.", "语音包已就绪，点击麦克风开始录音。"));
      else if (result.error) notice(errorMessage(result.error));
    } finally { progress = null; }
  }

  function cancel() {
    if (!session || session.cancelled) return;
    session.cancelled = true;
    desktop.voice("cancel").catch(() => {});
  }

  async function start() {
    if (session || progress || view.sending) return;
    mic.disabled = true;
    const key = draftKey();
    try {
      const pack = await desktop.voice("status");
      if (key !== draftKey() || document.hidden || dialog.open) return;
      if (!pack.ready) return await manage(pack);
      if (pack.microphone === false) { toast(errorMessage("device")); return; }
      const status = el("span", "dictation-status", tr("Loading…", "正在加载…"));
      const preview = el("div", "raw"), panel = el("div", "dictation"), controls = el("div", "dictation-controls");
      const wave = el("div", "dictation-level");
      wave.setAttribute("aria-hidden", "true");
      const levels = Array.from({ length: 28 }, () => el("i"));
      wave.append(...levels);
      const finish = button(tr("Finish", "完成"), "btn ink", async () => {
        finish.disabled = true;
        status.textContent = tr("Finishing…", "正在识别…");
        status.classList.remove("live");
        try { await desktop.voice("finish"); } catch { cancel(); }
      });
      finish.disabled = true;
      controls.append(status, wave, button(tr("Cancel", "取消"), "btn", cancel), finish);
      panel.append(preview, controls);
      $("composer").append(panel);
      $("composer").classList.add("dictating");
      const active = session = { key, status, levels, preview, finish };
      hidePopup();
      try {
        const result = await desktop.voice("record");
        if (active.cancelled || result.cancelled || key !== draftKey()) return;
        if (result.error) { notice(errorMessage(result.error)); return; }
        if (!result.text) { toast(tr("No speech detected", "未识别到语音")); return; }
        const before = input.value.slice(0, input.selectionStart), after = input.value.slice(input.selectionEnd);
        setInput(before + result.text + after, before.length + result.text.length);
        backlog.at = -1;
        grow();
      } finally {
        session = null;
        panel.remove();
        $("composer").classList.remove("dictating");
        if (draftKey() === key && !dialog.open) input.focus();
      }
    } finally { mic.disabled = false; }
  }

  desktop.onCommand((name, event) => {
    if (name !== "voice") return;
    if (event.total) { progress?.(event); return; }
    const current = session;
    if (!current || current.cancelled) return;
    if (current.key !== draftKey()) { cancel(); return; }
    if (event.recording) {
      current.started = Date.now();
      current.finish.disabled = false;
      current.status.classList.add("live");
    }
    if (!current.finish.disabled) {
      const seconds = Math.floor((Date.now() - current.started) / 1000);
      const clock = [Math.floor(seconds / 60), seconds % 60];
      const time = clock.map(n => String(n).padStart(2, "0")).join(":");
      if (current.status.textContent !== time) current.status.textContent = time;
    }
    if (event.level !== undefined) {
      const bar = current.levels.pop();
      bar.style.height = Math.round(3 + event.level * 20) + "px";
      current.levels.unshift(bar);
      bar.parentNode.prepend(bar);
    }
    if (event.text !== undefined) {
      current.preview.textContent = event.text;
      current.preview.scrollTop = current.preview.scrollHeight;
    }
  });
  window.addEventListener("keydown", event => {
    if (!session || event.isComposing) return;
    if (event.key === "Escape" || (event.key === "Enter" && event.target === input && !event.shiftKey)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.key === "Escape") cancel();
      else session.finish.click();
    }
  }, true);
  document.addEventListener("visibilitychange", () => { if (document.hidden) cancel(); });
  window.freehandVoice = { manage, cancel, active: () => Boolean(session) };
})();
