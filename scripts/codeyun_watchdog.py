"""Stable entry for existing Windows watchdog processes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if __name__ == "__main__":
    import runpy
    runpy.run_module("scripts.runtime.codeyun_watchdog", run_name="__main__")
else:
    import importlib
    sys.modules[__name__] = importlib.import_module("scripts.runtime.codeyun_watchdog")
