"""Preview selection, deduplication and portable build regression tests."""

import hashlib
from pathlib import Path
import runpy
from zipfile import ZipFile

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/windows_preview.py"
CI = runpy.run_path(str(SCRIPT))


def release(tag, published_at, *, prerelease=True, draft=False):
    return dict(tag_name=tag, published_at=published_at, prerelease=prerelease, draft=draft)


def test_select_latest_published_preview():
    assert CI["latest_preview"]([
        release("v0.1.4", "2026-12-10T14:00:00Z"),
        release("v0.2.0", "2026-12-14T14:00:00Z", prerelease=False),
        release("v0.1.6", "2026-12-14T14:00:00Z", draft=True),
        release("v0.1.5", "2026-12-11T14:00:00Z"),
    ]) == "v0.1.5"
    with pytest.raises(ValueError):
        CI["latest_preview"]([release("v0.1.5\nbuild=false", "2026-12-11T14:00:00Z")])


def test_resolve_git_tag_to_lightweight_or_annotated_commit():
    ref = "refs/tags/v0.1.5"
    tag, commit = "a" * 40, "b" * 40
    assert CI["tag_commit"]("v0.1.5", f"{commit}\t{ref}\n") == commit
    assert CI["tag_commit"]("v0.1.5", f"{tag}\t{ref}\n{commit}\t{ref}^{{}}\n") == commit
    with pytest.raises(ValueError):
        CI["tag_commit"]("v0.1.5", "")


@pytest.mark.parametrize(("event", "expired", "build"), [
    ("schedule", False, False), ("schedule", True, True), ("workflow_dispatch", False, True),
])
def test_detect_skips_existing_artifact_only_on_schedule(monkeypatch, tmp_path, event, expired, build):
    detect = CI["detect"]
    sha = "a" * 40
    api_calls = []

    def api(route, **params):
        api_calls.append(route)
        if route.endswith("/releases"):
            return [release("v0.1.5", "2026-12-11T14:00:00Z")]
        assert params == {"name": f"FreeHand-Plus-v0.1.5-{sha[:12]}-win-x64"}
        return {"artifacts": [{"name": params["name"], "expired": expired}]}

    monkeypatch.setitem(detect.__globals__, "github_api", api)
    monkeypatch.setitem(detect.__globals__, "git", lambda *args: f"{sha}\trefs/tags/v0.1.5\n".encode())
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_REPOSITORY", "sxbg321/FreeHand-Plus")
    detect()
    assert len(api_calls) == (2 if event == "schedule" else 1)
    assert f"build={str(build).lower()}" in (tmp_path / "output").read_text()


def test_package_checks_extracted_files_and_hashes_archive(monkeypatch, tmp_path):
    package = CI["package"]
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "RUNNER_TEMP": str(tmp_path), "UPSTREAM_TAG": "v0.1.6", "UPSTREAM_SHA": "a" * 40,
        "GITHUB_SHA": "b" * 40, "GITHUB_REPOSITORY": "sxbg321/FreeHand-Plus", "GITHUB_RUN_ID": "42",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(package.__globals__["subprocess"], "run", lambda *args, **kwargs: None)
    monkeypatch.setitem(package.__globals__, "git", lambda *args: b"test source\n")
    dist = Path("desktop/dist")
    dist.mkdir(parents=True, exist_ok=True)
    built = dist / "FreeHand-Plus-0.1.6-plus.1-win-x64.zip"
    with ZipFile(built, "w") as src:
        for member in ("FreeHand Plus/FreeHand Plus.exe", "FreeHand Plus/python/agent.exe",
                       "FreeHand Plus/WebView2Loader.dll", "FreeHand Plus/LICENSE"):
            src.writestr(member, "test")

    checked = []

    def smoke_test(folder, scratch):
        assert folder.is_relative_to(scratch) and (folder / "FreeHand Plus.exe").read_text() == "test"
        assert (folder / "python/agent.exe").is_file()
        checked.append(folder)

    monkeypatch.setitem(package.__globals__, "smoke_test", smoke_test)
    package()
    assert len(checked) == 1
    archive = Path("preview-output/FreeHand-Plus-v0.1.6-preview-win-x64.zip")
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert Path("preview-output/SHA256SUMS.txt").read_text() == f"{checksum}  {archive.name}\n"
    with ZipFile(archive) as zip_file:
        assert zip_file.read("FreeHand Plus/windows-source.patch") == b"test source\n"
        info = zip_file.read("FreeHand Plus/build-info.json")
        assert b"/actions/runs/42" in info and b'"webview2"' in info


def test_preview_workflow_publish_job_targets_repository_explicitly():
    workflow = (SCRIPT.parents[1] / "workflows/windows-preview.yml").read_text(encoding="utf-8")
    assert "GH_REPO: ${{ github.repository }}" in workflow
    assert 'gh release create "$TAG" "${assets[@]}"' in workflow
    assert '-R "$GH_REPO"' in workflow
    assert "--prerelease" in workflow
