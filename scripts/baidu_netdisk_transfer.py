"""Stable CLI/import entry; implementation: scripts.resources.baidu_netdisk_transfer."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if __name__ == "__main__":
    import runpy
    runpy.run_module("scripts.resources.baidu_netdisk_transfer", run_name="__main__")
else:
    import importlib
    sys.modules[__name__] = importlib.import_module("scripts.resources.baidu_netdisk_transfer")
