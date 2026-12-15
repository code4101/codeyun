"""Detached finalizer for one Bench run.

The backend starts this module outside its own process tree and Windows job
object so publishing a backend update does not kill an in-flight benchmark.
The worker owns the harness process, its timeout and the final check.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from .runner import _wait_for_exit, finalize_result
from .store import write_run_meta


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return 2
    run_dir = Path(args[0])
    logs = run_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    spec_path = run_dir / ".launch.json"
    meta_path = run_dir / "meta.json"
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec_path.unlink(missing_ok=True)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        options: dict[str, object] = {
            "cwd": run_dir,
            "env": dict(os.environ),
            "stdout": None,
            "stderr": subprocess.STDOUT,
            "creationflags": flags,
        }
        if os.name != "nt":
            options["start_new_session"] = True
        started = time.monotonic()
        with (logs / "agent.log").open("ab") as log:
            options["stdout"] = log
            proc = subprocess.Popen(spec["command"], **options)  # type: ignore[arg-type]
        meta["pid"] = proc.pid
        meta["workerPid"] = os.getpid()
        write_run_meta(run_dir, meta)
        timeout = int(meta.get("timeoutSeconds") or spec.get("timeoutSeconds") or 3600)
        code, timed_out = _wait_for_exit(proc, timeout)
        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        check_path = Path(str(spec.get("checkPath") or ""))
        finalize_result(
            run_dir, meta, code=code, timed_out=timed_out, duration_ms=duration_ms,
            check_path=check_path if str(spec.get("checkPath") or "") else None,
        )
        return 0
    except Exception as error:  # noqa: BLE001 - the worker must leave a readable failure
        try:
            with (logs / "worker.log").open("a", encoding="utf-8") as handle:
                handle.write(traceback.format_exc() + "\n")
        except OSError:
            pass
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {"id": run_dir.name, "status": "running"}
        meta.update({
            "status": "failed",
            "notes": f"运行启动失败：{str(error)[:300]}",
            "failureKind": "launch",
            "outputUrl": "",
        })
        try:
            write_run_meta(run_dir, meta)
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
