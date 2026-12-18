"""Build a Windows x64 portable app with the system WebView2 and one private CPython."""
import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

DESKTOP = Path(__file__).resolve().parents[1]
HOST = DESKTOP / "webview2"
DIST = DESKTOP / "dist"
SDK_VERSION = "1.0.3537.50"
SDK_SHA256 = "5ea526bbd728adda0da4d31219267e96460494a427e4894c4e09d9f320f4b9aa"
APP = "FreeHand Plus"
EXE = APP + ".exe"


def sdk_files(target):
    cache = DESKTOP / ".pyinstaller/webview2/sdk.zip"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists() or hashlib.sha256(cache.read_bytes()).hexdigest() != SDK_SHA256:
        url = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{SDK_VERSION}/"
        with urlopen(url + f"microsoft.web.webview2.{SDK_VERSION}.nupkg", timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SDK_SHA256:
            raise ValueError("Unexpected Microsoft.Web.WebView2 SDK checksum")
        cache.write_bytes(data)
    with ZipFile(cache) as sdk:
        for member in ("lib/net462/Microsoft.Web.WebView2.Core.dll", "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
                       "runtimes/win-x64/native/WebView2Loader.dll", "LICENSE.txt", "NOTICE.txt"):
            name = "WebView2-" + member if member.endswith(".txt") else Path(member).name
            (target / name).write_bytes(sdk.read(member))


def bundle_python(target):
    base = Path(sys.base_prefix)
    packages = Path(sys.prefix) / "Lib/site-packages"
    installed = {d.name.lower().replace("_", "-") for d in metadata.distributions(path=[str(packages)])}
    if (sys.prefix == sys.base_prefix or not {"freehand-ai", "pywinpty", "anthropic"} <= installed
            or installed.intersection({"pytest", "pyflakes", "pip"})):
        raise RuntimeError("Use npm run dist:webview2 for a clean locked build environment")
    source = DESKTOP.parent / "src/freehand"
    for file in source.rglob("*"):
        if file.is_file() and file.suffix in {".py", ".js", ".css", ".svg", ".html", ".md", ".json", ".sh"}:
            bundled = packages / "freehand" / file.relative_to(source)
            if not bundled.is_file() or file.read_bytes() != bundled.read_bytes():
                raise ValueError(f"Missing or outdated package file: {file.relative_to(source)}")
    target.mkdir()
    for file in base.iterdir():
        if file.name in ("python.exe", "LICENSE.txt") or file.suffix == ".dll":
            shutil.copyfile(file, target / file.name)
    for directory in ("DLLs", "Lib"):
        ignore = shutil.ignore_patterns("site-packages", "__pycache__", "ensurepip", "test", "tests", "*.pyc")
        shutil.copytree(base / directory, target / directory, ignore=ignore)
    # Only the locked, isolated environment goes into the app. No editable paths or local install records.
    shutil.copytree(packages, target / "Lib/site-packages", ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", "*.pth", "direct_url.json", "uv_*.json", "_virtualenv.py", "RECORD",
        "tests", "_tests"))
    for name in ("python3.exe", "agent.exe"):
        shutil.copyfile(target / "python.exe", target / name)
    # Child processes inherit the agent's isolated module lookup even in a project named freehand.
    (target / "agent._pth").write_text("DLLs\nLib\nLib/site-packages\n", encoding="ascii")
    subprocess.run([target / "agent.exe", "-B", "-c",
                    "import freehand, freehand.server, winpty, anthropic, sqlite3, ssl, rich, prompt_toolkit, sys; "
                    "assert sys.flags.isolated"],
                   cwd=target.parent, check=True)


def compile_host(target, scratch):
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    icon = scratch / "app.ico"
    # Wrap a scaled PNG in an ICO directory, without depending on Electron's icon cache.
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    "Add-Type -AssemblyName System.Drawing; "
                    "$image = [Drawing.Image]::FromFile($env:APP_ICON); "
                    "$bmp = New-Object Drawing.Bitmap($image, 256, 256); "
                    "$bmp.Save($env:ICON_PNG, [Drawing.Imaging.ImageFormat]::Png)"],
                   env={**os.environ, "APP_ICON": str(DESKTOP / "build/icon.png"),
                        "ICON_PNG": str(scratch / "app.png")},
                   check=True)
    png = (scratch / "app.png").read_bytes()
    icon.write_bytes(struct.pack("<HHHBBBBHHII", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(png), 22) + png)
    version = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))["freehandPlusVersion"]
    (scratch / "Version.cs").write_text(
        f'[assembly:System.Reflection.AssemblyVersion("{version.split("-")[0]}")]\n'
        f'[assembly:System.Reflection.AssemblyInformationalVersion("{version}")]\n', encoding="utf-8")
    subprocess.run([csc, "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                    "/warnaserror+", "/out:" + str(target / EXE), "/win32icon:" + str(icon),
                    "/win32manifest:" + str(HOST / "app.manifest"), "/resource:" + str(HOST / "bridge.js") + ",bridge",
                    "/r:System.Web.Extensions.dll", "/r:System.Web.dll", "/r:System.Net.Http.dll",
                    "/r:Microsoft.CSharp.dll",
                    "/r:" + str(target / "Microsoft.Web.WebView2.Core.dll"),
                    "/r:" + str(target / "Microsoft.Web.WebView2.WinForms.dll"),
                    scratch / "Version.cs", *sorted(HOST.glob("*.cs"))], check=True)
    return version


def smoke_test(folder, scratch):
    # Neither test profile nor the local service can reach the developer's saved connections.
    home = scratch / "service"
    report = scratch / "smoke.json"
    env = {**os.environ, "FREEHAND_HOME": str(home), "FREEHAND_DESKTOP_PROFILE": str(scratch / "profile"),
           "FREEHAND_WEBVIEW2_SMOKE": str(report), "FREEHAND_WEB_IDLE_S": "15"}
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "COPILOT_GITHUB_TOKEN"):
        env.pop(key, None)
    start = time.monotonic()
    result = subprocess.run([folder / EXE], env=env, cwd=scratch, timeout=100)
    outcome = json.loads(report.read_text(encoding="utf-8-sig")) if report.exists() else {}
    print(f"WebView2 smoke ({time.monotonic() - start:.2f}s including shutdown):", outcome, flush=True)
    checks = ("ready", "bridge", "signedIn", "prefs", "files", "recovery", "voice")
    if result.returncode or not all(outcome.get(k) for k in checks):
        raise RuntimeError("The extracted WebView2 app did not pass startup and bridge checks")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="Launch the extracted build in an isolated profile")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise RuntimeError("Requires x64 Windows and CPython 3.12")
    DIST.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=DIST, prefix="wv2-", ignore_cleanup_errors=True) as work:
        scratch = Path(work)
        folder = scratch / APP
        folder.mkdir()
        sdk_files(folder)
        version = compile_host(folder, scratch)
        bundle_python(folder / "python")
        shutil.copyfile(HOST / "voice.py", folder / "python/voice.py")
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            shutil.copyfile(DESKTOP.parent / name, folder / name)
        shutil.copyfile(HOST / "README.md", folder / "Start Here.md")
        archive = scratch / f"FreeHand-Plus-{version}-win-x64.zip"
        size = 0
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=6) as package:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    size += path.stat().st_size
                    package.write(path, path.relative_to(scratch))
        if args.smoke:
            with ZipFile(archive) as package:
                package.extractall(scratch / "解压 smoke")
            smoke_test(scratch / "解压 smoke" / APP, scratch)
        print(f"{size / 2**20:.2f} MiB extracted, {archive.stat().st_size / 2**20:.2f} MiB ZIP")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        output = archive.replace(DIST / archive.name)
        (DIST / "SHA256SUMS.txt").write_text(f"{digest}  {output.name}\n", encoding="ascii")
        print(output)


if __name__ == "__main__":
    main()
