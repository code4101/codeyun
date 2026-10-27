"""Audit/apply copied storage root references, preserving media IDs and ratings."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.db import engine
from backend.maintenance.storage_paths import relocate_storage_references
from backend.core.temp_paths import codeyun_temp_root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--map', action='append', required=True, metavar='SOURCE=TARGET')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--journal', type=Path)
    args = parser.parse_args()
    mappings = dict(value.split('=', 1) for value in args.map)
    journal = args.journal
    if args.apply and journal is None:
        import uuid
        journal = codeyun_temp_root('data-relocation') / f'undo-{uuid.uuid4().hex}.json'
    result = relocate_storage_references(engine, mappings, apply=args.apply, journal_path=journal)
    print(json.dumps({**result, 'journal': str(journal) if journal else None}, ensure_ascii=False))


if __name__ == '__main__':
    main()
