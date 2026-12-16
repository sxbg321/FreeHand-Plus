// System tray controller for Freehand desktop, decoupled from Electron globals for offline testing.
function createTray({
  Tray,
  Menu,
  nativeImage,
  iconPath,
  platform = process.platform,
  getLanguage = () => "en",
  getPrefs = () => ({ minimizeToTray: false, autoCheckUpdates: true }),
  isVisible = () => true,
  onToggleWindow = () => {},
  onNewSession = () => {},
  onCheckUpdates = () => {},
  onRestartService = () => {},
  onTogglePref = () => {},
  onQuit = () => {},
}) {
  let tray = null;
  let unseen = 0;
  let balloonShown = false;

  const zh = () => getLanguage() === "zh";
  const t = (en, cn) => (zh() ? cn : en);

  function tooltipText() {
    const base = platform === "win32" ? "Freehand Windows" : "Freehand";
    if (unseen > 0) {
      return zh() ? `${base} · ${unseen} 条新回复` : `${base} · ${unseen} unseen`;
    }
    return base;
  }

  function buildTemplate() {
    const prefs = getPrefs() || {};
    const visible = Boolean(isVisible());
    return [
      {
        label: visible ? t("Hide Window", "隐藏主窗口") : t("Show Freehand", "显示主窗口"),
        click: () => onToggleWindow(),
      },
      { label: t("New Session", "新建会话"), click: () => onNewSession() },
      { type: "separator" },
      {
        label: t("Minimize to tray on close", "关闭窗口时最小化到托盘"),
        type: "checkbox",
        checked: Boolean(prefs.minimizeToTray),
        click: (item) => onTogglePref("minimizeToTray", Boolean(item.checked)),
      },
      {
        label: t("Check for updates automatically", "自动检查更新"),
        type: "checkbox",
        checked: prefs.autoCheckUpdates !== false,
        click: (item) => onTogglePref("autoCheckUpdates", Boolean(item.checked)),
      },
      { type: "separator" },
      { label: t("Check for Updates…", "检查更新…"), click: () => onCheckUpdates() },
      { label: t("Restart Local Service", "重启本地服务"), click: () => onRestartService() },
      { type: "separator" },
      { label: t("Quit Freehand", "退出 Freehand"), click: () => onQuit() },
    ];
  }

  function refresh() {
    if (!tray) return;
    tray.setToolTip(tooltipText());
    tray.setContextMenu(Menu.buildFromTemplate(buildTemplate()));
  }

  function init() {
    if (tray || typeof Tray !== "function") return tray;
    let image = iconPath;
    if (nativeImage && typeof nativeImage.createFromPath === "function") {
      const loaded = nativeImage.createFromPath(iconPath);
      if (loaded && typeof loaded.isEmpty === "function" && !loaded.isEmpty()) {
        image = typeof loaded.resize === "function"
          ? loaded.resize({ width: platform === "darwin" ? 18 : 16, height: platform === "darwin" ? 18 : 16 })
          : loaded;
      }
    }
    tray = new Tray(image);
    tray.on("click", () => {
      if (platform !== "darwin") onToggleWindow();
    });
    tray.on("double-click", () => onToggleWindow());
    refresh();
    return tray;
  }

  function setUnseen(count) {
    unseen = Math.max(0, Number(count) || 0);
    refresh();
  }

  function notifyMinimized() {
    if (!tray || balloonShown || platform !== "win32" || typeof tray.displayBalloon !== "function") return;
    balloonShown = true;
    tray.displayBalloon({
      title: "Freehand",
      content: t(
        "Freehand is still running in the system tray. Click the tray icon to restore.",
        "Freehand 已最小化到系统托盘继续运行，点击托盘图标可随时恢复窗口。"
      ),
    });
  }

  function destroy() {
    if (!tray) return;
    try { tray.destroy(); } catch { /* ignore */ }
    tray = null;
  }

  return {
    init,
    refresh,
    setUnseen,
    notifyMinimized,
    destroy,
    get instance() { return tray; },
    get template() { return buildTemplate(); },
  };
}

const GLOBAL_TOGGLE_PRESETS = ["", "Alt+Space", "Ctrl+Alt+F", "Ctrl+Shift+Space"];

function createGlobalToggle({ globalShortcut, onTrigger = () => {} }) {
  let current = "";
  let active = false;

  function clear() {
    if (current && globalShortcut && typeof globalShortcut.unregister === "function") {
      try { globalShortcut.unregister(current); } catch { /* ignore */ }
    }
    current = "";
    active = false;
  }

  function apply(accelerator) {
    const next = typeof accelerator === "string" ? accelerator.trim() : "";
    if (!GLOBAL_TOGGLE_PRESETS.includes(next)) {
      throw new Error("Unsupported global shortcut preset.");
    }
    clear();
    if (!next || !globalShortcut || typeof globalShortcut.register !== "function") {
      return { accelerator: next, active: false };
    }
    try {
      active = Boolean(globalShortcut.register(next, () => onTrigger()));
      if (active) current = next;
    } catch {
      active = false;
      current = "";
    }
    return { accelerator: next, active };
  }

  return {
    apply,
    clear,
    get accelerator() { return current; },
    get active() { return active; },
  };
}

module.exports = { createTray, createGlobalToggle, GLOBAL_TOGGLE_PRESETS };
