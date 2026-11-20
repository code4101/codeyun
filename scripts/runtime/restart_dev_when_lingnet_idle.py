"""Restart the CodeYun dev runner (dev.py supervisor + backend + frontend) once lingnet is idle.

The supervisor never reloads its own code, so changes to dev.py (e.g. its lingnet-aware
reload deferral) only take effect after the supervisor itself restarts. Restarting it
kills the embedded lingnet together with the backend, so this waits until lingnet has
had no active turn or transfer for ``--quiet`` consecutive checks, then reuses the
watchdog's stop/start functions. Run it detached; it gives up after ``--max-wait``.

    uv run python scripts/runtime/restart_dev_when_lingnet_idle.py [--interval 15] [--quiet 3] [--max-wait 7200]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from scripts.runtime import codeyun_watchdog as watchdog  # noqa: E402


def lingnet_busy() -> int:
    # Reuse the supervisor's restart boundary: the standalone lingnet core
    # survives a host restart, so its active turns do not block this operation.
    from dev import lingnet_busy_count

    return lingnet_busy_count()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--interval", type=float, default=15.0, help="seconds between lingnet checks")
    parser.add_argument("--quiet", type=int, default=3, help="consecutive idle checks required")
    parser.add_argument("--max-wait", type=float, default=7200.0, help="give up (no restart) after this many seconds")
    parser.add_argument("--stop-timeout", type=float, default=10.0)
    args = parser.parse_args()
    log_path = watchdog._default_log_path()
    deadline = time.time() + args.max_wait
    idle = 0
    watchdog._log(log_path, "Dev runner restart queued until lingnet is idle.")
    while time.time() < deadline:
        try:
            busy = lingnet_busy()
        except Exception as exc:  # Unknown state counts as busy: never cut a turn short.
            watchdog._log(log_path, f"Lingnet busy check failed: {exc!r}")
            busy = 1
        idle = idle + 1 if busy <= 0 else 0
        if idle >= args.quiet:
            stopped = watchdog.terminate_dev_processes(args.stop_timeout, log_path)
            started = watchdog.start_detached_dev(log_path, watchdog._default_dev_stdout_path(), watchdog._default_dev_stderr_path())
            watchdog._log(log_path, f"Dev runner restarted while lingnet idle: stopped {stopped}, started {started}.")
            return 0
        time.sleep(args.interval)
    watchdog._log(log_path, "Dev runner restart abandoned: lingnet never became idle.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
