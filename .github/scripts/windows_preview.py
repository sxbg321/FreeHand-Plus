"""Resolve an official Preview and assemble an offline-tested Windows WebView2 portable ZIP."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile


UPSTREAM = "microsoft/FreeHand"
TAG = re.compile(r"v\d+\.\d+\.\d+(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?", re.ASCII)
SHA = re.compile(r"[0-9a-f]{40}")
APP = "FreeHand Plus"
EXE = APP + ".exe"


def github_api(route, **params):
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.getenv("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    url = f"https://api.github.com/{route}?{urlencode(params)}"
    with urlopen(Request(url, headers=headers), timeout=30) as reply:
        return json.load(reply)


def latest_preview(releases):
    eligible = [
        release for release in releases
        if release["prerelease"] and not release["draft"] and release.get("published_at")
    ]
    if not eligible:
        raise ValueError("No published Microsoft FreeHand Preview found.")
    tag = max(eligible, key=lambda release: release["published_at"])["tag_name"]
    if not TAG.fullmatch(tag):
        raise ValueError("The latest Preview uses an unexpected tag format.")
    return tag


def tag_commit(tag, refs):
    ref = f"refs/tags/{tag}"
    hashes = {name: sha for sha, name in (line.split() for line in refs.splitlines())}
    sha = hashes.get(ref + "^{}", hashes.get(ref, ""))
    if not SHA.fullmatch(sha):
        raise ValueError(f"Could not resolve Microsoft FreeHand {tag}.")
    return sha


def git(*args):
    return subprocess.check_output(["git", *args])


def detect():
    tag = latest_preview(github_api(f"repos/{UPSTREAM}/releases", per_page=100))
    ref = f"refs/tags/{tag}"
    refs = git("ls-remote", f"https://github.com/{UPSTREAM}.git", ref, ref + "^{}")
    sha = tag_commit(tag, refs.decode("ascii"))
    artifact = f"FreeHand-Plus-{tag}-{sha[:12]}-win-x64"
    exists = False
    if os.environ["GITHUB_EVENT_NAME"] == "schedule":
        repo = os.environ["GITHUB_REPOSITORY"]
        artifacts = github_api(f"repos/{repo}/actions/artifacts", name=artifact)["artifacts"]
        exists = any(item["name"] == artifact and not item["expired"] for item in artifacts)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"tag={tag}\nsha={sha}\nartifact={artifact}\nbuild={str(not exists).lower()}\n")
    status = "Already has a downloadable build." if exists else "Queued for Windows WebView2 tests and packaging."
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write(f"Microsoft FreeHand **{tag}** at **{sha[:12]}**. {status}\n")


def smoke_test(folder, scratch):
    """Run the extracted WebView2 portable build in an isolated smoke profile."""
    home = scratch / "service-profile"
    report = scratch / "smoke.json"
    env = {
        **os.environ,
        "FREEHAND_HOME": str(home),
        "FREEHAND_DESKTOP_PROFILE": str(scratch / "desktop-profile"),
        "FREEHAND_WEBVIEW2_SMOKE": str(report),
        "FREEHAND_WEB_IDLE_S": "15",
        "TEMP": str(scratch),
        "TMP": str(scratch),
    }
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "COPILOT_GITHUB_TOKEN"):
        env.pop(key, None)
    result = subprocess.run([str(folder / EXE)], env=env, cwd=scratch, timeout=100)
    outcome = json.loads(report.read_text(encoding="utf-8-sig")) if report.exists() else {}
    print("WebView2 preview smoke:", outcome, flush=True)
    checks = ("ready", "bridge", "signedIn", "prefs", "files", "recovery", "voice")
    if result.returncode or not all(outcome.get(k) for k in checks):
        raise RuntimeError("The extracted WebView2 preview app did not pass startup and bridge checks.")


def _find_webview2_zip(dist: Path) -> Path:
    candidates = sorted(dist.glob("FreeHand-Plus-*-win-x64.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise FileNotFoundError("No built WebView2 archive found under desktop/dist/.")
    return candidates[0]


def package():
    tag, sha = os.environ["UPSTREAM_TAG"], os.environ["UPSTREAM_SHA"]
    if not TAG.fullmatch(tag) or not SHA.fullmatch(sha):
        raise ValueError("Invalid upstream build provenance.")
    subprocess.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], check=True)
    source_zip = _find_webview2_zip(Path("desktop/dist"))
    output = Path("preview-output")
    output.mkdir(exist_ok=True)
    portable = output / f"FreeHand-Plus-{tag}-preview-win-x64.zip"
    provenance = {
        "upstream_release": f"https://github.com/{UPSTREAM}/releases/tag/{tag}",
        "upstream_commit": sha,
        "plus_commit": os.environ["GITHUB_SHA"],
        "source_tree": git("rev-parse", "HEAD^{tree}").decode("ascii").strip(),
        "run": f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}",
        "shell": "webview2",
    }
    required = {f"{APP}/{EXE}", f"{APP}/python/agent.exe", f"{APP}/WebView2Loader.dll"}
    with ZipFile(source_zip, "r") as src, ZipFile(portable, "w", ZIP_DEFLATED, compresslevel=6) as dst:
        names = set(src.namelist())
        missing = required - names
        if missing:
            raise FileNotFoundError(f"WebView2 archive missing required files: {sorted(missing)}")
        for info in src.infolist():
            dst.writestr(info, src.read(info.filename))
        dst.writestr(f"{APP}/windows-source.patch", git("diff", "--binary", sha, "HEAD"))
        dst.writestr(f"{APP}/build-info.json", json.dumps(provenance, indent=2) + "\n")
    with TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], ignore_cleanup_errors=True) as folder:
        scratch = Path(folder)
        with ZipFile(portable) as archive:
            archive.extractall(scratch)
        smoke_test(scratch / APP, scratch)
    with portable.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    (output / "SHA256SUMS.txt").write_text(f"{checksum}  {portable.name}\n", encoding="ascii")
    print(f"{portable.name} ({portable.stat().st_size:,} bytes), SHA-256 {checksum}")


if __name__ == "__main__":
    commands = {"detect": detect, "package": package}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit("Usage: windows_preview.py {detect|package}")
    commands[sys.argv[1]]()
