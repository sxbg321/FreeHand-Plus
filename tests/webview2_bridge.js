"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../desktop/webview2/bridge.js"), "utf8");
const origin = "http://127.0.0.1:33401";
const calls = [];
const userActivation = { isActive: false };
let deliver;
const channel = {
  addEventListener(kind, handler) { assert.equal(kind, "message"); deliver = data => handler({ data }); },
  postMessage(message) { calls.push(message); },
  postMessageWithAdditionalObjects(message, files) { calls.push({ ...message, files }); },
};
function documentBridge(site, pathname, frame = false) {
  const window = { chrome: { webview: channel } };
  window.top = frame ? {} : window;
  vm.runInNewContext(source, { window, navigator: { userActivation },
    location: { origin: site, pathname }, __SERVICE_ORIGIN__: origin });
  return window.freehandDesktop;
}

async function check() {
  assert.equal(documentBridge("http://127.0.0.1:33402", "/"), undefined);
  assert.equal(documentBridge(origin, "/preview"), undefined);
  assert.equal(documentBridge(origin, "/", true), undefined);
  const bridge = documentBridge(origin, "/");
  assert.ok(Object.isFrozen(bridge));
  assert.equal((await bridge.voice("record")).cancelled, true);
  assert.equal((await bridge.captureScreen()).cancelled, true);
  assert.equal(calls.length, 0);
  const file = { name: "报告.pdf" };
  const folder = bridge.pickFolder(), attachment = bridge.resolvePath(file);
  const [pick, resolve] = calls;
  assert.equal(resolve.files[0], file);
  assert.equal(pick.method, "pickFolder");
  deliver({ id: resolve.id, value: "D:/工作/报告.pdf" });
  deliver({ id: pick.id, value: null });
  assert.equal(await attachment, "D:/工作/报告.pdf");
  assert.equal(await folder, null);
  userActivation.isActive = true;
  const voice = bridge.voice("record");
  assert.equal(calls.at(-1).method, "voice");
  assert.equal(calls.at(-1).value, "record");
  deliver({ id: calls.at(-1).id, value: { text: "中文" } });
  assert.equal((await voice).text, "中文");
  const snip = bridge.captureScreen();
  assert.equal(calls.at(-1).method, "captureScreen");
  deliver({ id: calls.at(-1).id, value: { name: "snip.png", data: "iVBORw==" } });
  assert.equal((await snip).name, "snip.png");
  const focused = bridge.focusFolder("D:/工作");
  assert.equal(calls.at(-1).method, "focusFolder");
  assert.equal(calls.at(-1).value, "D:/工作");
  deliver({ id: calls.at(-1).id, value: null });
  await focused;
  const restart = bridge.restartService();
  deliver({ id: calls.at(-1).id, error: "Service is busy" });
  await assert.rejects(restart, /Service is busy/);
  const quit = bridge.quitFreehand();
  assert.equal(calls.at(-1).method, "quitFreehand");
  deliver({ id: calls.at(-1).id, value: null });
  await quit;
  const received = [];
  bridge.onCommand((cmd, arg) => received.push([cmd, arg]));
  deliver({ command: "session", value: "example" });
  assert.deepEqual(received, [["session", "example"]]);
}
check().then(() => console.log("ok")).catch(error => { console.error(error); process.exitCode = 1; });
