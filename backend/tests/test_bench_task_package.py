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
