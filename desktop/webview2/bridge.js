// The native host also checks the sender and the current document for every request.
(() => {
  "use strict";
  if (window.top !== window || location.origin !== __SERVICE_ORIGIN__ || location.pathname !== "/") return;
  const channel = window.chrome.webview;
  const pending = new Map(), commands = new Set();
  let sequence = 0;
  channel.addEventListener("message", ({ data }) => {
    if (data.command) {
      for (const listener of commands) listener(data.command, data.value);
      return;
    }
    const request = pending.get(data.id);
    if (!request) return;
    pending.delete(data.id);
    if (data.error) request.reject(new Error(data.error));
    else request.resolve(data.value);
  });
  function call(method, value = null, file = null) {
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { resolve, reject });
      try {
        if (file) channel.postMessageWithAdditionalObjects({ id, method }, [file]);
        else channel.postMessage({ id, method, value });
      } catch (error) {
        pending.delete(id);
        reject(error);
      }
    });
  }
  const send = (name, value) => { call(name, value).catch(() => {}); };
  window.freehandDesktop = Object.freeze({
    platform: "win32",
    voice: action => action === "record" && !navigator.userActivation.isActive
      ? Promise.resolve({ cancelled: true }) : call("voice", action),
    captureScreen: () => !navigator.userActivation.isActive
      ? Promise.resolve({ cancelled: true }) : call("captureScreen"),
    pickFolder: () => call("pickFolder"),
    focusFolder: folder => call("focusFolder", folder),
    lastFolder: () => call("lastFolder"),
    rememberFolder: folder => send("rememberFolder", folder),
    saveAs: name => call("saveAs", String(name)),
    getDesktopPrefs: () => call("getDesktopPrefs"),
    setDesktopPrefs: patch => call("setDesktopPrefs", patch),
    checkUpdates: () => call("checkUpdates"),
    quitFreehand: () => call("quitFreehand"),
    restartService: async () => {
      if (window.freehandStorage && !await window.freehandStorage.flush()) throw new Error("Save drafts first");
      return call("restartService");
    },
    saveUIState: changes => call("saveUIState", changes),
    ackUIState: changes => call("ackUIState", changes),
    setLanguage: language => call("setLanguage", language),
    attention: () => send("attention"),
    focus: () => send("focus"),
    notify: (title, body, id) => send("notify", { title, body, id }),
    resolvePath: file => call("filePath", null, file),
    onCommand: listener => commands.add(listener),
  });
})();
