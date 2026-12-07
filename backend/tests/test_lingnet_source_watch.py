from __future__ import annotations

from pathlib import Path

from backend.core.runtime.lingnet_source_watch import (
    LingnetSourceWatcher,
    changed_paths,
    server_affecting,
    server_import_closure,
    source_snapshot,
)


def write(root: Path, name: str, text: str = "export {}\n") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def watcher(root: Path, **overrides) -> LingnetSourceWatcher:
    defaults = dict(log=lambda _message: None, build=lambda: (True, ""), publish=lambda: {"staged": True})
    return LingnetSourceWatcher(root, **{**defaults, **overrides})


def test_snapshot_tracks_sources_but_not_build_output(tmp_path: Path):
    write(tmp_path, "src/App.tsx")
    write(tmp_path, "server/main.ts")
    write(tmp_path, "index.html", "<html></html>")
    write(tmp_path, "dist/assets/index.js")
    write(tmp_path, "tests/catalog.test.ts")
    write(tmp_path, "node_modules/pkg/index.js")
    write(tmp_path, "src/notes.md")

    assert set(source_snapshot(tmp_path)) == {"src/App.tsx", "server/main.ts", "index.html"}


def test_changed_paths_reports_edits_additions_and_deletions():
    assert changed_paths({"a": (1, 1), "b": (1, 1)}, {"a": (2, 1), "c": (1, 1)}) == {"a", "b", "c"}


def test_server_closure_follows_local_imports_into_shared_sources(tmp_path: Path):
    write(tmp_path, "server/main.ts", "import { keyOf } from '../src/domain.ts'\nimport 'node:http'\n")
    write(tmp_path, "src/domain.ts", "import { helper } from './helper.ts'\nexport const keyOf = helper\n")
    write(tmp_path, "src/helper.ts", "export const helper = 1\n")
    write(tmp_path, "src/App.tsx")

    shared = server_import_closure(tmp_path)

    assert {"src/domain.ts", "src/helper.ts"} <= shared
    assert server_affecting("src/domain.ts", shared)
    assert server_affecting("server/main.ts", shared)
    assert server_affecting("package.json", shared)
    assert not server_affecting("src/App.tsx", shared)


def test_a_burst_of_edits_builds_once_after_the_quiet_period(tmp_path: Path):
    write(tmp_path, "src/App.tsx")
    builds: list[int] = []
    watcher_ = watcher(tmp_path, min_build_interval_seconds=1,
                       build=lambda: (builds.append(1) or True, ""))

    write(tmp_path, "src/App.tsx", "export const a = 1\n")
    assert "changed" in watcher_.poll_once(100)
    write(tmp_path, "src/App.tsx", "export const a = 2\n")
    assert "changed" in watcher_.poll_once(103)
    assert watcher_.poll_once(107) == {"waiting": True}
    assert "built" in watcher_.poll_once(112)
    assert builds == [1]
    assert watcher_.poll_once(120) == {}


def test_build_failure_keeps_the_previous_bundle(tmp_path: Path):
    write(tmp_path, "src/App.tsx")
    published: list[int] = []
    watcher_ = watcher(tmp_path, build=lambda: (False, "type error"),
                       publish=lambda: (published.append(1) or {"staged": True}))

    write(tmp_path, "src/App.tsx", "export const a = 1\n")
    watcher_.poll_once(100)
    result = watcher_.poll_once(109)

    assert result == {"built": False}
    assert published == []


def test_failed_build_cancels_pending_restart_until_sources_pass(tmp_path: Path):
    write(tmp_path, 'server/main.ts')
    builds = iter([(True, ''), (False, 'missing Node import'), (True, '')])
    restarts = []
    w = watcher(tmp_path, min_build_interval_seconds=1, build=lambda: next(builds),
                service_status=lambda: ('local', {'pid': 7, 'activeWork': 1}),
                request_restart=lambda _, pid: (restarts.append(pid) or True, False))
    write(tmp_path, 'server/main.ts', 'export const n = 1')
    w.poll_once(100)
    assert w.poll_once(109)['restart'] == 'waiting-idle'
    write(tmp_path, 'server/main.ts', 'import "missing"')
    w.poll_once(112)
    assert w.poll_once(121) == {'built': False}
    assert w.poll_once(300) == {} and not restarts
    write(tmp_path, 'src/dep.ts')
    w.poll_once(302)
    assert w.poll_once(312)['restart'] == 'waiting-idle'
    assert w.poll_once(450)['restart'] == 'accepted' and restarts == [7]


def test_server_change_restarts_only_when_the_service_is_idle(tmp_path: Path):
    write(tmp_path, "server/main.ts")
    restarts: list[int] = []
    statuses = [2, 2, 0]
    watcher_ = watcher(
        tmp_path,
        service_status=lambda: ("http://127.0.0.1:8793", {"pid": 41, "activeWork": statuses.pop(0)}),
        request_restart=lambda origin, pid: (restarts.append(pid) or True, False),
    )

    write(tmp_path, "server/main.ts", "export const main = 2\n")
    watcher_.poll_once(100)
    assert watcher_.poll_once(109)["restart"] == "waiting-idle"
    assert restarts == []
    assert watcher_.poll_once(115)["restart"] == "waiting-idle"
    assert restarts == []
    assert watcher_.poll_once(121)["restart"] == "accepted"
    assert restarts == [41]


def test_frontend_change_never_restarts_the_node_service(tmp_path: Path):
    write(tmp_path, "src/App.tsx")
    restarts: list[int] = []
    watcher_ = watcher(
        tmp_path,
        service_status=lambda: ("http://127.0.0.1:8793", {"pid": 41, "activeWork": 0}),
        request_restart=lambda origin, pid: (restarts.append(pid) or True, False),
    )

    write(tmp_path, "src/App.tsx", "export const a = 1\n")
    watcher_.poll_once(100)
    assert watcher_.poll_once(109)["built"] is True
    assert restarts == []
