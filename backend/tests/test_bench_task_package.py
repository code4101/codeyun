from __future__ import annotations

import json
import subprocess

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.standard.bench import tasks


def test_package_files_keep_harbor_layout() -> None:
    rows = tasks.package_files("interface-patterns-reader")
    by_path = {row["path"]: row for row in rows}

    assert by_path["environment"]["kind"] == "dir"
    assert by_path["tests/check_output.py"]["kind"] == "text"
    assert by_path["instruction.md"]["kind"] == "text"
    assert by_path["environment/materials/book.json"]["size"] > 0


def test_package_file_rejects_traversal_and_absolute_paths() -> None:
    for path in ("../task.yaml", "environment/../../task.yaml", "/etc/passwd"):
        with pytest.raises(ValueError):
            tasks.package_file("interface-patterns-reader", path)


def test_read_package_file_returns_text_metadata() -> None:
    content = tasks.read_package_file("interface-patterns-reader", "task.yaml")

    assert content["kind"] == "text"
    assert content["truncated"] is False
    assert "Harbor-compatible task metadata" in content["text"]


def test_reconcile_moves_opencode_go1_agent_to_go2(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "agents_file", lambda: tmp_path / "agents.json")
    store.save_agents([{
        "id": "agent-test", "taskId": "task", "name": "Claude Code",
        "harness": "claude-code", "resource": "custom-opencode-go",
        "model": "deepseek-v4.1-flash", "effort": "",
    }])
    catalog = {"harnesses": [{
        "id": "claude-code",
        "resources": [{"id": "custom-opencode-go-go2", "models": ["deepseek-v4.1-flash"]}],
    }]}

    rows = store.reconcile_agents(catalog)

    assert rows[0]["resource"] == "custom-opencode-go-go2"


def test_create_run_uses_transient_configuration(monkeypatch) -> None:
    from backend.standard.bench import router

    catalog = {"harnesses": [{
        "id": "claude-code", "installed": True, "efforts": {},
        "resources": [{"id": "supply", "models": ["model-a"]}],
    }]}
    captured: list[dict] = []
    monkeypatch.setattr(router, "build_catalog", lambda: catalog)
    monkeypatch.setattr(router, "launch_run", lambda agent, _catalog: captured.append(agent) or {"id": "run-1"})
    monkeypatch.setattr(router.tasks, "require_clean_task", lambda _task: {"commit": "abc"})

    result = router.create_run({
        "taskId": "interface-patterns-reader", "harness": "claude-code",
        "resource": "supply", "model": "model-a", "effort": "",
        "maxTurns": 80, "maxBudgetUsd": 12.5, "maxTotalTokens": 20000000,
    })

    assert result == {"id": "run-1"}
    assert captured[0]["id"] == ""
    assert captured[0]["taskId"] == "interface-patterns-reader"
    assert captured[0]["model"] == "model-a"
    assert captured[0]["maxTurns"] == 80
    assert captured[0]["maxBudgetUsd"] == 12.5
    assert captured[0]["maxTotalTokens"] == 20000000


def _git(repo_dir, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True, capture_output=True, text=True, encoding="utf-8",
    )
    return result.stdout


def _make_task_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    task_root = repo / "benchmarks" / "task-a"
    (task_root / "task" / "tests").mkdir(parents=True)
    (task_root / "task" / "environment" / "source").mkdir(parents=True)
    (task_root / "materials").mkdir()
    (task_root / "task" / "instruction.md").write_text("prompt\n", encoding="utf-8")
    (task_root / "task" / "task.yaml").write_text(
        "timeout_seconds: 10\ntests:\n  - tests/check_output.py\n", encoding="utf-8")
    (task_root / "task" / "tests" / "check_output.py").write_text("print('ok')\n", encoding="utf-8")
    (task_root / "materials" / "book.json").write_text("{}\n", encoding="utf-8")
    (task_root / "task" / "environment" / "source" / "book.pdf").write_bytes(b"pdf")
    (repo / ".gitignore").write_text(
        "/benchmarks/task-a/task/environment/source/\n", encoding="utf-8")
    _git(repo, "init")
    _git(repo, "config", "user.email", "bench@example.com")
    _git(repo, "config", "user.name", "Bench Test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "task")
    monkeypatch.setattr(tasks, "ROOT", repo)
    monkeypatch.setattr(tasks, "TASKS_ROOT", repo / "benchmarks")
    return task_root


def test_task_version_tracks_task_git_state_and_blocks_dirty(tmp_path, monkeypatch) -> None:
    task_root = _make_task_repo(tmp_path, monkeypatch)

    clean = tasks.require_clean_task("task-a")
    assert clean["dirty"] is False
    assert len(clean["commitShort"]) == 12
    assert len(clean["treeShort"]) == 12
    assert clean["versionNumber"] == 1
    assert clean["versionLabel"] == "v1"
    assert clean["nextVersionLabel"] == "v2"

    repo = task_root.parents[1]
    (task_root / "task" / "instruction.md").write_text("second\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "task v2")
    second = tasks.task_version("task-a")
    assert second["versionNumber"] == 2
    assert second["versionLabel"] == "v2"
    assert second["nextVersionLabel"] == "v3"

    (repo / "unrelated.txt").write_text("x\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "unrelated")
    assert tasks.task_version("task-a")["versionLabel"] == "v2"

    (task_root / "task" / "instruction.md").write_text("changed\n", encoding="utf-8")
    dirty = tasks.task_version("task-a")
    assert dirty["dirty"] is True
    assert "task/instruction.md" in dirty["dirtyFiles"]
    with pytest.raises(ValueError, match="未提交"):
        tasks.require_clean_task("task-a")


def test_list_task_versions_keeps_versions_per_task(tmp_path, monkeypatch) -> None:
    _make_task_repo(tmp_path, monkeypatch)

    rows = tasks.list_task_versions()

    assert [(row["id"], row["version"]["versionLabel"]) for row in rows] == [("task-a", "v1")]
    assert rows[0]["title"] == "task-a"


def test_task_version_history_and_diff_compare_committed_versions(tmp_path, monkeypatch) -> None:
    task_root = _make_task_repo(tmp_path, monkeypatch)
    repo = task_root.parents[1]

    (task_root / "task" / "instruction.md").write_text("prompt v2\nsecond line\n", encoding="utf-8")
    (task_root / "materials" / "book.json").write_text('{"items": [1, 2, 3]}\n', encoding="utf-8")
    (task_root / "materials" / "notes.md").write_text("notes\n", encoding="utf-8")
    (task_root / "materials" / "picture.webp").write_bytes(b"RIFF\x00\x01\x02WEBP")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "task v2")

    history = tasks.task_version_history("task-a")
    assert [row["versionLabel"] for row in history["versions"]] == ["v1", "v2"]
    assert history["current"]["versionLabel"] == "v2"
    assert history["current"]["dirty"] is False
    assert all("commit" not in row and "tree" not in row for row in history["versions"])

    diff = tasks.task_diff("task-a", "v1", "v2")
    assert diff["summary"] == {"files": 4, "additions": 4, "deletions": 2, "binary": 1}
    by_path = {row["path"]: row for row in diff["files"]}
    instruction = by_path["task/instruction.md"]
    assert instruction["status"] == "modified"
    assert instruction["additions"] == 2
    assert instruction["deletions"] == 1
    assert "-prompt\n+prompt v2\n+second line" in instruction["patch"]
    assert "index " not in instruction["patch"]
    assert by_path["materials/notes.md"]["status"] == "added"
    assert by_path["materials/notes.md"]["oldPath"] == ""
    assert by_path["materials/picture.webp"]["binary"] is True
    assert by_path["materials/picture.webp"]["patch"] == ""

    commit = tasks.task_version("task-a")["commit"]
    assert commit not in json.dumps(diff, ensure_ascii=False)
    reverse = tasks.task_diff("task-a", "v2", "v1")
    reverse_instruction = {row["path"]: row for row in reverse["files"]}["task/instruction.md"]
    assert "-prompt v2\n-second line\n+prompt" in reverse_instruction["patch"]
    assert tasks.task_diff("task-a", "v2", "v2")["files"] == []
    with pytest.raises(ValueError, match="不存在"):
        tasks.task_diff("task-a", "v1", "v9")

    (task_root / "task" / "instruction.md").write_text("dirty\n", encoding="utf-8")
    dirty_history = tasks.task_version_history("task-a")
    assert dirty_history["current"]["dirty"] is True
    assert len(dirty_history["versions"]) == 2


def test_task_diff_reports_renamed_and_deleted_files(tmp_path, monkeypatch) -> None:
    task_root = _make_task_repo(tmp_path, monkeypatch)
    repo = task_root.parents[1]
    guide = task_root / "materials" / "guide.txt"
    obsolete = task_root / "materials" / "obsolete.txt"
    guide.write_text("".join(f"line {index}\n" for index in range(1, 21)), encoding="utf-8")
    obsolete.write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "task v2")

    guide.rename(task_root / "materials" / "book-guide.txt")
    obsolete.unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "task v3")

    diff = tasks.task_diff("task-a", "v2", "v3")
    by_path = {row["path"]: row for row in diff["files"]}
    renamed = by_path["materials/book-guide.txt"]
    assert renamed["status"] == "renamed"
    assert renamed["oldPath"] == "materials/guide.txt"
    assert renamed["patch"] == ""
    deleted = by_path["materials/obsolete.txt"]
    assert deleted["status"] == "deleted"
    assert deleted["oldPath"] == ""
    assert deleted["deletions"] == 1
    assert "-old" in deleted["patch"]


def test_task_version_routes_return_history_and_diff(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import router

    task_root = _make_task_repo(tmp_path, monkeypatch)
    (task_root / "task" / "instruction.md").write_text("route v2\n", encoding="utf-8")
    _git(task_root.parents[1], "add", "-A")
    _git(task_root.parents[1], "commit", "-m", "task v2")
    app = FastAPI()
    app.include_router(router.router, prefix="/api/bench")
    client = TestClient(app)

    history = client.get("/api/bench/task/versions", params={"task": "task-a"})
    assert history.status_code == 200
    assert [row["versionLabel"] for row in history.json()["versions"]] == ["v1", "v2"]

    diff = client.get("/api/bench/task/diff", params={"task": "task-a", "from": "v1", "to": "v2"})
    assert diff.status_code == 200
    assert diff.json()["summary"]["files"] == 1
    assert diff.json()["files"][0]["path"] == "task/instruction.md"

    missing_version = client.get("/api/bench/task/diff", params={"task": "task-a", "from": "v1", "to": "v9"})
    assert missing_version.status_code == 400
    missing_task = client.get("/api/bench/task/versions", params={"task": "missing-task"})
    assert missing_task.status_code == 404


def test_task_snapshot_uses_committed_content(tmp_path, monkeypatch) -> None:
    task_root = _make_task_repo(tmp_path, monkeypatch)
    version = tasks.require_clean_task("task-a")
    (task_root / "task" / "instruction.md").write_text("uncommitted\n", encoding="utf-8")

    root = tasks.export_task_snapshot("task-a", version, tmp_path / "snapshot")

    assert (root / "task" / "instruction.md").read_text(encoding="utf-8").strip() == "prompt"
    assert not (root / "task" / "environment" / "source").exists()


def test_write_instruction_dirty_the_task_package(tmp_path, monkeypatch) -> None:
    task_root = _make_task_repo(tmp_path, monkeypatch)

    assert tasks.write_instruction("task-a", "new prompt") == "new prompt"
    assert (task_root / "task" / "instruction.md").read_text(encoding="utf-8").strip() == "new prompt"
    assert tasks.task_version("task-a")["dirty"] is True
