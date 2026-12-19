// Native Windows snip & annotate integration. Captured PNGs go into the draft, never auto-sent.
(() => {
  "use strict";
  if (!desktop?.captureScreen) return;
  const tr = (en, zh) => (document.documentElement.lang === "zh-CN" ? zh : en);
  let busy = false;

  function attachCaptured(payload) {
    if (!payload || payload.cancelled || !payload.data) return false;
    const raw = atob(String(payload.data));
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    const name = String(payload.name || `snip-${Date.now()}.png`);
    const file = new File([bytes], name, { type: "image/png" });
    attach([file]);
    toast(tr("Screenshot attached to draft", "已将标注截屏附入草稿"));
    if (!dialog.open) input.focus();
    return true;
  }

  async function runCapture() {
    if (busy || view.sending) return;
    busy = true;
    snip.disabled = true;
    try {
      const result = await desktop.captureScreen();
      attachCaptured(result);
    } finally {
      busy = false;
      snip.disabled = false;
    }
  }

  const snip = el("button", "icon");
  snip.type = "button";
  snip.id = "capture";
  snip.append(icon("camera"));
  snip.addEventListener("click", guard(runCapture));
  $("attach").after(snip);

  function label() {
    snip.title = tr("Snip screen & annotate to draft", "区域截屏与标注入稿");
    snip.setAttribute("aria-label", snip.title);
  }
  label();
  new MutationObserver(label).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

  desktop.onCommand?.((name, value) => {
    if (name === "capture") attachCaptured(value);
  });
  window.freehandCapture = { run: runCapture, attachCaptured };
})();
