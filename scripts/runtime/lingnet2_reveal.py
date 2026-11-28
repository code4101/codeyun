"""Dispatch one authorized LingNet2 file-manager action on the CodeYun desktop."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / 'xlproject' / 'src'))
import xlproject.loadenv  # noqa: F401

from backend.core.resources.filesystem_desktop import reveal_local_path
from backend.core.runtime.resource_leases import LeaseError


def main() -> int:
    try:
        payload = sys.stdin.buffer.read(16385)
        if len(payload) > 16384 or b'\0' in payload:
            return 4
        path = Path(payload.decode('utf-8'))
        if not path.is_absolute():
            return 4
        return 0 if reveal_local_path(path) else 3
    except (OSError, ValueError):
        return 4
    except LeaseError:
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
