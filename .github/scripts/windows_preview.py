"""Resolve an official Preview and assemble an offline-tested Windows portable ZIP."""

import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile


UPSTREAM = "microsoft/FreeHand"
TAG = re.compile(r"v\d+\.\d+\.\d+(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?", re.ASCII)
SHA = re.compile(r"[0-9a-f]{40}")
APP = "Freehand Windows"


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
    status = "Already has a downloadable build." if exists else "Queued for Windows tests and packaging."
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write(f"Microsoft FreeHand **{tag}** at **{sha[:12]}**. {status}\n")


def stop_smoke_service(state_file):
    if not state_file.exists():
        return
    state = json.loads(state_file.read_text(encoding="utf-8"))
    port = urlsplit(state["url"]).port
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = {"Authorization": f"Bearer {state['token']}", "Content-Type": "application/json"}
        connection.request("POST", "/api/shutdown", body=b"{}", headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Smoke test service shutdown returned HTTP {response.status}.")
    finally:
        connection.close()
    deadline = time.monotonic() + 10
    while state_file.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    if state_file.exists():
        raise RuntimeError("Smoke test service did not stop within 10 seconds.")


def smoke_test(app, scratch):
    service = scratch / "service-profile"
    config = {
        **os.environ,
        "FREEHAND_DESKTOP_SMOKE": "1",
        "FREEHAND_DESKTOP_PROFILE": str(scratch / "desktop-profile"),
        "FREEHAND_HOME": str(service),
        "TEMP": str(scratch),
        "TMP": str(scratch),
    }
    try:
        process = subprocess.run([str(app)], cwd=app.parent, env=config, capture_output=True, timeout=90,
                                 encoding="utf-8", errors="replace")
    finally:
        stop_smoke_service(service / "web.json")
    print(process.stdout, end="")
    print(process.stderr, end="", file=sys.stderr)
    process.check_returncode()
    # The app may exit successfully before loading the workbench, so also require its readiness report.
    for line in process.stdout.splitlines():
        if line.startswith("{"):
            report = json.loads(line)
            if report.get("page") and report.get("ready") and report.get("bridge") == "function":
                return
    raise RuntimeError("The extracted app did not report a ready workbench.")


def package():
    tag, sha = os.environ["UPSTREAM_TAG"], os.environ["UPSTREAM_SHA"]
    if not TAG.fullmatch(tag) or not SHA.fullmatch(sha):
        raise ValueError("Invalid upstream build provenance.")
    subprocess.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], check=True)
    bundle = Path("desktop/dist/win-unpacked")
    for path in (f"{APP}.exe", "resources/freehand/freehand.exe", "resources/python/python3.exe"):
        if not (bundle / path).is_file():
            raise FileNotFoundError(bundle / path)
    output = Path("preview-output")
    output.mkdir(exist_ok=True)
    portable = output / f"FreeHand-Plus-{tag}-preview-win-x64.zip"
    provenance = {
        "upstream_release": f"https://github.com/{UPSTREAM}/releases/tag/{tag}",
        "upstream_commit": sha,
        "plus_commit": os.environ["GITHUB_SHA"],
        "source_tree": git("rev-parse", "HEAD^{tree}").decode("ascii").strip(),
        "run": f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}",
    }
    with ZipFile(portable, "w", ZIP_DEFLATED, compresslevel=5) as archive:
        for file in sorted(bundle.rglob("*")):
            if file.is_file() and file.name != "default_app.asar":
                archive.write(file, f"{APP}/{file.relative_to(bundle).as_posix()}")
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            archive.write(name, f"{APP}/{name}")
        archive.write("desktop/WINDOWS.md", f"{APP}/Start Here.md")
        archive.writestr(f"{APP}/windows-source.patch", git("diff", "--binary", sha, "HEAD"))
        archive.writestr(f"{APP}/build-info.json", json.dumps(provenance, indent=2) + "\n")
    # Windows can retain DLL handles briefly after the service removes its state file and exits.
    with TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], ignore_cleanup_errors=True) as folder:
        scratch = Path(folder)
        with ZipFile(portable) as archive:
            archive.extractall(scratch)
        smoke_test(scratch / APP / f"{APP}.exe", scratch)
    with portable.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    (output / "SHA256SUMS.txt").write_text(f"{checksum}  {portable.name}\n", encoding="ascii")
    print(f"{portable.name} ({portable.stat().st_size:,} bytes), SHA-256 {checksum}")


if __name__ == "__main__":
    commands = {"detect": detect, "package": package}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit("Usage: windows_preview.py {detect|package}")
    commands[sys.argv[1]]()
