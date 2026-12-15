// Build the portable Windows workspace from the same Python and Electron entry points as the other platforms.
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

if (process.platform !== "win32" || process.arch !== "x64") {
  throw new Error("Build this package on x64 Windows.");
}
const desktop = path.resolve(__dirname, "..");
const root = path.dirname(desktop);
const pythonOptions = ["--locked", "--python", "3.12", "--extra", "windows"];
const work = path.join(desktop, ".pyinstaller");
fs.mkdirSync(work, { recursive: true });

function run(bin, args, cwd = root, env = process.env) {
  const result = spawnSync(bin, args, { cwd, env, stdio: "inherit", windowsHide: true });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}

if (!process.argv.includes("--reuse-cli")) {
  run("uv.exe", ["run", ...pythonOptions, "--with", "pyinstaller==6.22.3",
    "pyinstaller", "--noconfirm", "--clean", "--onedir", "--name", "freehand",
    "--distpath", "desktop/runtime", "--workpath", "desktop/.pyinstaller", "--specpath", "desktop/.pyinstaller",
    "--collect-all", "freehand", "--collect-all", "anthropic", "--collect-all", "prompt_toolkit",
    "--collect-all", "rich", "--collect-all", "winpty", "--hidden-import", "freehand.terminal_child",
    "--hidden-import", "freehand.__main__", "desktop/bundle_entry.py"], root,
  { ...process.env, PYINSTALLER_CONFIG_DIR: path.join(work, "cache") });
}

const python = spawnSync("uv.exe", ["run", ...pythonOptions, "python", "-c", "import sys; print(sys.base_prefix)"],
  { cwd: root, encoding: "utf8", windowsHide: true });
if (python.status !== 0) throw python.error || new Error(python.stderr);
const pythonBase = python.stdout.trim();
const pythonTarget = path.join(desktop, "runtime", "windows-python");
fs.mkdirSync(pythonTarget, { recursive: true });
for (const name of fs.readdirSync(pythonBase)) {
  if (name === "python.exe" || name === "LICENSE.txt" || name.endsWith(".dll")) {
    fs.copyFileSync(path.join(pythonBase, name), path.join(pythonTarget, name));
  }
}
fs.copyFileSync(path.join(pythonTarget, "python.exe"), path.join(pythonTarget, "python3.exe"));
const excluded = new Set(["site-packages", "__pycache__", "ensurepip", "test", "tests"]);
for (const name of ["DLLs", "Lib"]) {
  fs.cpSync(path.join(pythonBase, name), path.join(pythonTarget, name),
    { recursive: true, filter: source => !excluded.has(path.basename(source)) });
}

const profile = fs.mkdtempSync(path.join(os.tmpdir(), "freehand-bundle-"));
try {
  run(path.join(desktop, "runtime", "freehand", "freehand.exe"), ["--version"], root,
    { ...process.env, FREEHAND_HOME: profile });
} finally {
  fs.rmdirSync(profile);
}

const electron = require("electron");
const upstream = require("../package.json").build;
const config = path.join(work, "windows-builder.json");
fs.writeFileSync(config, JSON.stringify({ ...upstream, appId: "org.freehand.windows.preview",
  productName: "Freehand Windows", electronDist: path.dirname(electron),
  win: { icon: "build/icon.png", signExecutable: false },
  extraResources: [...upstream.extraResources, { from: "runtime/windows-python", to: "python" }] }));
run(process.execPath, [require.resolve("electron-builder/out/cli/cli.js"), "--win", "--x64", "--dir",
  "--publish", "never", "--config", config], desktop, { ...process.env, CSC_IDENTITY_AUTO_DISCOVERY: "false" });
