"""Offline tests for the graphical Slash Commands manager and Chinese dev template library."""
from __future__ import annotations

import pytest

from freehand import commands_ui, session, usercommands
from freehand.workbench import WorkbenchError
import test_workbench as wb

client = wb.client


def test_commands_ui_user_and_project_crud_and_expansion(isolated_home, tmp_path):
    project = tmp_path / "repo"
    project.mkdir()

    initial = commands_ui.list_commands(project, include_project=False)
    assert any(c["name"] == "goal" and c["scope"] == "builtin" for c in initial["items"])
    assert any(c["name"] == "review" and c["scope"] == "builtin" for c in initial["items"])
    assert len(initial["templates"]) >= 7
    assert not initial["can_save_project"]

    # Untrusted project cannot save project-scoped commands
    with pytest.raises(WorkbenchError):
        commands_ui.mutate_command(
            {"operation": "save", "scope": "project", "name": "deploy", "body": "Run deploy"},
            project, include_project=False,
        )

    # Reserved page commands cannot be shadowed
    with pytest.raises(WorkbenchError):
        commands_ui.mutate_command(
            {"operation": "save", "scope": "user", "name": "settings", "body": "bad"},
            project, include_project=False,
        )

    # Save user command & verify usercommands.expand sees it immediately
    saved = commands_ui.mutate_command({
        "operation": "save",
        "scope": "user",
        "name": "commit",
        "description": "Generate commit message",
        "body": "Inspect git diff carefully.\n\n$ARGUMENTS",
    }, project, include_project=False)
    assert any(c["name"] == "commit" and c["scope"] == "user" for c in saved["items"])
    expanded = usercommands.expand(project, "/commit focus on tests", project=False)
    assert expanded == "Inspect git diff carefully.\n\nfocus on tests"

    # Save project command when trusted
    session.set_trust(project, True)
    proj_saved = commands_ui.mutate_command({
        "operation": "save",
        "scope": "project",
        "name": "smoke",
        "description": "Run local smoke",
        "body": "Run pytest -q tests/test_smoke.py",
    }, project, include_project=True)
    assert proj_saved["can_save_project"]
    assert any(c["name"] == "smoke" and c["scope"] == "project" for c in proj_saved["items"])

    # Preview expansion helper
    prev = commands_ui.preview_command("Hello $ARGUMENTS!", "world", "Greeting")
    assert prev["expanded"] == "Hello world!"
    assert prev["description"] == "Greeting"

    # Delete user command
    after = commands_ui.mutate_command({"operation": "delete", "scope": "user", "name": "commit"}, project)
    assert not any(c["name"] == "commit" and c["scope"] == "user" for c in after["items"])


def test_workbench_commands_ui_api_endpoints(client):
    sid = wb.create(client)
    status, data = wb.get(client, "commands-ui", sid)
    assert status == 200 and data["can_save_project"]
    assert len(data["templates"]) >= 7

    status, saved = wb.post(client, "command-ui", sid, operation="save", scope="user",
                            name="fix-test", description="Fix failing test", body="Fix $ARGUMENTS")
    assert status == 200
    assert any(c["name"] == "fix-test" and c["scope"] == "user" for c in saved["items"])

    # /api/commands returns the newly saved command right away
    c_status, c_data = client.request(f"/api/commands?session={sid}")
    assert c_status == 200
    assert any(c["name"] == "fix-test" for c in c_data["commands"])

    p_status, prev = wb.post(client, "command-preview", body="Audit $ARGUMENTS", arguments="server.py")
    assert p_status == 200 and prev["expanded"] == "Audit server.py"

    d_status, deleted = wb.post(client, "command-ui", sid, operation="delete", scope="user", name="fix-test")
    assert d_status == 200
    assert not any(c["name"] == "fix-test" and c["scope"] == "user" for c in deleted["items"])
