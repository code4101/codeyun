"""Archive selection is shared by HTTP and background consumers."""
import importlib
import subprocess
import sys


def test_archive_compatibility_exports_share_provider_state():
    api = importlib.import_module("backend.api.routes.messaging.wechat_archive")
    provider = importlib.import_module("backend.core.messaging.wechat_archive_storage")
    assert api._open_wechat_db_storage is provider.open_wechat_db_storage
    assert api._wechat_live_process_device_roots is provider._wechat_live_process_device_roots


def test_archive_provider_import_does_not_load_http_routes():
    script = '''
import importlib.abc
import sys
class RejectRoutes(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "backend.api" or fullname.startswith("backend.api."):
            raise AssertionError("core archive provider imported HTTP routes: " + fullname)
sys.meta_path.insert(0, RejectRoutes())
from backend.core.messaging.wechat_archive_storage import open_wechat_db_storage
assert callable(open_wechat_db_storage)
'''
    subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
