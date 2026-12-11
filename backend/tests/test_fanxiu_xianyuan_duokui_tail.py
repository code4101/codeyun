from types import SimpleNamespace

from backend.core.fanxiu.data_annotation.tasks.xianyuan_duokui_tail import (
    _stable_panel_wallet,
    _store_shop_wallet,
    read_xianyuan_shop_wallet_from_ocr,
    read_xianyuan_shop_wallet,
)


def test_exact_shop_header_reads_activity_local_wallet() -> None:
    class Runtime:
        def full_frame_ocr_tokens(self, **_kwargs):
            return [
                {"parent_line_id": "a", "text": "当前拥有夺魁灵玉", "x": 10, "y": 100, "w": 120, "h": 20},
                {"parent_line_id": "a", "text": "12080", "x": 140, "y": 100, "w": 50, "h": 20},
                {"parent_line_id": "b", "text": "活动期间累计夺魁灵玉", "x": 10, "y": 130, "w": 160, "h": 20},
                {"parent_line_id": "b", "text": "136080", "x": 180, "y": 130, "w": 60, "h": 20},
            ]

    assert read_xianyuan_shop_wallet_from_ocr(Runtime()) == (12_080, 136_080)


def test_split_shop_header_reads_activity_local_wallet() -> None:
    class Runtime:
        def full_frame_ocr_tokens(self, **_kwargs):
            return [
                {"parent_line_id": "a", "text": "当前拥有夺魁灵玉", "x": 10, "y": 100, "w": 120, "h": 20},
                {"parent_line_id": "a2", "text": "12080", "x": 140, "y": 100, "w": 50, "h": 20},
                {"parent_line_id": "b", "text": "活动期间累计夺魁灵玉", "x": 10, "y": 130, "w": 160, "h": 20},
                {"parent_line_id": "b2", "text": "136080", "x": 180, "y": 130, "w": 60, "h": 20},
            ]

    assert read_xianyuan_shop_wallet_from_ocr(Runtime()) == (12_080, 136_080)


def test_panel_wallet_requires_two_consistent_valid_frames() -> None:
    class Runtime:
        samples = iter(((212_080, 136_080), (12_080, 136_080), (12_080, 136_080)))

        def full_frame_ocr_tokens(self, **_kwargs):
            current, cumulative = next(self.samples)
            return [
                {"parent_line_id": "a", "text": "当前拥有夺魁灵玉", "x": 10, "y": 100, "w": 120, "h": 20},
                {"parent_line_id": "a2", "text": str(current), "x": 140, "y": 100, "w": 60, "h": 20},
                {"parent_line_id": "b", "text": "活动期间累计夺魁灵玉", "x": 10, "y": 130, "w": 160, "h": 20},
                {"parent_line_id": "b2", "text": str(cumulative), "x": 180, "y": 130, "w": 60, "h": 20},
            ]

        def wait_action_settle(self, _seconds):
            yield None

    operation = _stable_panel_wallet(Runtime(), attempts=3)
    while True:
        try:
            next(operation)
        except StopIteration as done:
            assert done.value == (12_080, 136_080)
            break


def test_wallet_invalidates_the_preceding_derived_budget() -> None:
    activity = SimpleNamespace(
        current_currency=0,
        cumulative_currency=0,
        captured_at="",
        evidence={
            "refresh_status": {"shop": "updated", "currency": "retained"},
            "exchange_plan": {"schema": 9, "budget_ready": False},
        },
    )

    class Session:
        def add(self, value):
            assert value is activity

    wallet_evidence = {"source": "runtime_memory", "wallet_type": 23002}
    _store_shop_wallet(
        Session(), activity=activity, current=12_080, cumulative=136_080,
        wallet_evidence=wallet_evidence,
    )

    assert activity.current_currency == 12_080
    assert activity.cumulative_currency == 136_080
    assert activity.evidence["refresh_status"]["currency"] == "updated"
    assert activity.evidence["exchange_plan"]["schema"] == 0
    assert activity.evidence["currency_runtime"]["source"] == "runtime_memory"


def test_debit_uses_native_zero_when_the_icon_is_read_as_twenty(monkeypatch) -> None:
    import backend.core.fanxiu.data_annotation.tasks.xianyuan_duokui_tail as tail

    reads = iter((60, 0))
    monkeypatch.setattr(tail, "read_wallet_currency_snapshot", lambda _currency: {
        "exchange_currency": next(reads), "cumulative_currency": 184560,
        "source": "runtime_memory", "evidence": {"pid": 42},
    })
    wait = SimpleNamespace(wait_action_settle=lambda _seconds: iter(()))
    operation = read_xianyuan_shop_wallet(wait, expected_balance=0)
    try:
        next(operation)
    except StopIteration as result:
        assert result.value == (0, 184560, {"pid": 42, "source": "runtime_memory", "wallet_type": 23002})
    else:
        raise AssertionError("The native debit should settle after two reads")
