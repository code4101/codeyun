"""Submission state and close ownership survive independent cleanup failures."""

import pytest

from backend.core.baidu_netdisk.asset_client import AssetNetdiskClient
from backend.core.baidu_netdisk.client import StepFailed, TransferResult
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
