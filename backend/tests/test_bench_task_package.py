from __future__ import annotations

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

    result = router.create_run({
        "taskId": "interface-patterns-reader", "harness": "claude-code",
        "resource": "supply", "model": "model-a", "effort": "",
    })

    assert result == {"id": "run-1"}
    assert captured[0]["id"] == ""
    assert captured[0]["taskId"] == "interface-patterns-reader"
    assert captured[0]["model"] == "model-a"
