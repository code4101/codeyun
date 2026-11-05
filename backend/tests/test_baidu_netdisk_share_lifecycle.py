"""Submission state and close ownership survive independent cleanup failures."""

import pytest
import json
from pathlib import Path

from backend.core.baidu_netdisk.asset_client import AssetNetdiskClient
from backend.core.baidu_netdisk.client import NetdiskClient, StepFailed, TransferResult
from backend.core.baidu_netdisk.client import Screen, screen_path, selection_evidence
from backend.core.baidu_netdisk.ledger import TransferLedger


def lifecycle(tmp_path):
    client = object.__new__(AssetNetdiskClient)
    client.ledger = TransferLedger(tmp_path / "ledger.json")
    client._owned_share = "process-generation-window"
    client._share_cleanup = {"status": "pending"}
    return client


@pytest.mark.parametrize("state", ["submitted", "submitting", "verified"])
def test_cleanup_failure_preserves_submission(tmp_path, state):
    client = lifecycle(tmp_path)
    record, _ = client.ledger.begin("save_share", target="acceptance")
    client.ledger.update(record["key"], state)
    result = TransferResult("state_unknown", "do_not_resubmit", record["key"])

    def close():
        client._share_cleanup = {"status": "close_outcome_unknown", "capture_id": "proof"}
        raise StepFailed("readback_failed")

    client.close_share = close
    assert client._run_share(lambda: result) is result
    assert client.ledger.get(result.key)["state"] == state
    assert result.facts["cleanup"]["status"] == "close_outcome_unknown"
    assert result.facts["cleanup"]["capture_id"] == "proof"


def test_unknown_close_never_replayed_on_next_call(tmp_path):
    client = lifecycle(tmp_path)
    client._share_cleanup = {"status": "close_outcome_unknown", "capture_id": "proof"}
    # close_share must return before any GUI driver access. This instance has none.
    result = client._run_share(lambda: TransferResult("already_recorded", "do_not_resubmit"))
    assert result.facts["cleanup"] == {"status": "close_outcome_unknown", "capture_id": "proof"}


def compact_root():
    sample = json.loads((Path(__file__).parent / "fixtures/baidu_netdisk_compact_root_ocr.json").read_text(encoding="utf-8"))
    return Screen({"width": sample["width"], "height": sample["height"]}, sample["lines"])


def test_observed_compact_root_without_recent_strip_or_toolbar():
    screen = compact_root()
    assert screen_path(screen) == []
    assert selection_evidence(screen) == []


def test_compact_root_requires_navigation_and_root_header_band():
    screen = compact_root()
    screen.lines = [line for line in screen.lines if line["text"] != "我的分享"]
    assert screen_path(screen) is None
    screen = compact_root()
    for line in screen.lines:
        if line["y"] > 200:
            line["y"] += 40
    assert screen_path(screen) is None


def test_save_verification_uses_fresh_provider_instead_of_native_cache(tmp_path):
    client = object.__new__(NetdiskClient)
    client.ledger = TransferLedger(tmp_path / "ledger.json")
    record, _ = client.ledger.begin("save_share", target_dir="/acceptance")
    client.ledger.update(record["key"], "submitted", target_dir="/acceptance", names=["a.txt"])
    listing = {"status": "listed", "path": "/acceptance", "complete": True, "count": 1,
               "entries": [{"name": "a.txt", "is_dir": False, "size": 8}]}
    client.canonical_listing = lambda path: listing
    client.open_remote_dir = lambda *a, **kw: pytest.fail("verification must not read the native cache")
    result = client.verify_save_share(record["key"])
    assert result.status == "remote_present"
    assert client.ledger.get(record["key"])["state"] == "verified"
    listing.update(count=0, entries=[])
    assert client.verify_save_share(record["key"]).status == "missing_after_verified"
    listing["complete"] = False
    assert client.verify_save_share(record["key"]).status == "state_unknown"
