const assert = require("node:assert/strict");
const { test } = require("node:test");
const { EventEmitter } = require("node:events");
const { createTray, createGlobalToggle } = require("../desktop/tray");

function makeFixture(overrides = {}) {
  const events = [];
  let visible = true;
  let language = "zh";
  const prefs = { minimizeToTray: true, autoCheckUpdates: true };

  class FakeTray extends EventEmitter {
    constructor(icon) {
      super();
      this.icon = icon;
      this.tooltip = "";
      this.menu = null;
      this.balloons = [];
      this.destroyed = false;
    }
    setToolTip(text) { this.tooltip = text; }
    setContextMenu(menu) { this.menu = menu; }
    displayBalloon(opts) { this.balloons.push(opts); }
    destroy() { this.destroyed = true; }
  }

  const Menu = { buildFromTemplate: (tpl) => tpl };
  const nativeImage = {
    createFromPath: (p) => ({
      path: p,
      isEmpty: () => false,
      resize: (size) => ({ path: p, size }),
    }),
  };

  const controller = createTray({
    Tray: FakeTray,
    Menu,
    nativeImage,
    iconPath: "/fake/icon.png",
    platform: "win32",
    getLanguage: () => language,
    getPrefs: () => prefs,
    isVisible: () => visible,
    onToggleWindow: () => { visible = !visible; events.push(["toggle", visible]); },
    onNewSession: () => events.push(["new"]),
    onCheckUpdates: () => events.push(["updates"]),
    onRestartService: () => events.push(["restart"]),
    onTogglePref: (k, v) => { prefs[k] = v; events.push(["pref", k, v]); },
    onQuit: () => events.push(["quit"]),
    ...overrides,
  });

  return {
    controller,
    events,
    prefs,
    setLang: (l) => { language = l; },
    setVisible: (v) => { visible = v; },
  };
}

test("tray initializes resized icon, localized Chinese menu, and handles clicks", () => {
  const f = makeFixture();
  const tray = f.controller.init();
  assert.ok(tray);
  assert.deepEqual(tray.icon, { path: "/fake/icon.png", size: { width: 16, height: 16 } });
  assert.equal(tray.tooltip, "Freehand Windows");
  assert.equal(tray.menu[0].label, "隐藏主窗口");
  assert.equal(tray.menu[1].label, "新建会话");
  assert.equal(tray.menu[3].checked, true);
  assert.equal(tray.menu[4].checked, true);

  tray.emit("click");
  assert.deepEqual(f.events.at(-1), ["toggle", false]);
  f.controller.refresh();
  assert.equal(tray.menu[0].label, "显示主窗口");

  tray.menu[1].click();
  tray.menu[3].click({ checked: false });
  tray.menu[6].click();
  tray.menu[7].click();
  tray.menu[9].click();
  assert.deepEqual(f.events.slice(1), [
    ["new"], ["pref", "minimizeToTray", false], ["updates"], ["restart"], ["quit"],
  ]);
});

test("tray updates unseen badge tooltip, switches language, shows balloon once, and destroys cleanly", () => {
  const f = makeFixture();
  const tray = f.controller.init();

  f.controller.setUnseen(3);
  assert.equal(tray.tooltip, "Freehand Windows · 3 条新回复");

  f.setLang("en");
  f.controller.refresh();
  assert.equal(tray.tooltip, "Freehand Windows · 3 unseen");
  assert.equal(tray.menu[0].label, "Hide Window");

  f.controller.setUnseen(0);
  assert.equal(tray.tooltip, "Freehand Windows");

  f.controller.notifyMinimized();
  f.controller.notifyMinimized();
  assert.equal(tray.balloons.length, 1);

  f.controller.destroy();
  assert.equal(tray.destroyed, true);
  assert.equal(f.controller.instance, null);
});

test("global shortcut toggle registers, switches, handles conflicts, and cleans up", () => {
  const registered = new Map();
  let triggers = 0;
  let blockCombo = "";
  const fakeGlobalShortcut = {
    register(combo, cb) {
      if (combo === blockCombo) return false;
      registered.set(combo, cb);
      return true;
    },
    unregister(combo) {
      registered.delete(combo);
    },
  };
  const toggle = createGlobalToggle({ globalShortcut: fakeGlobalShortcut, onTrigger: () => { triggers += 1; } });

  const r1 = toggle.apply("Alt+Space");
  assert.deepEqual(r1, { accelerator: "Alt+Space", active: true });
  assert.ok(registered.has("Alt+Space"));
  registered.get("Alt+Space")();
  assert.equal(triggers, 1);

  const r2 = toggle.apply("Ctrl+Alt+F");
  assert.deepEqual(r2, { accelerator: "Ctrl+Alt+F", active: true });
  assert.equal(registered.has("Alt+Space"), false);
  assert.ok(registered.has("Ctrl+Alt+F"));

  blockCombo = "Ctrl+Shift+Space";
  const r3 = toggle.apply("Ctrl+Shift+Space");
  assert.deepEqual(r3, { accelerator: "Ctrl+Shift+Space", active: false });
  assert.equal(registered.size, 0);

  assert.throws(() => toggle.apply("Ctrl+Q"), /Unsupported/);

  toggle.apply("Alt+Space");
  toggle.clear();
  assert.equal(registered.size, 0);
  assert.equal(toggle.active, false);
});
