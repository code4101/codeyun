from __future__ import annotations

import subprocess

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
