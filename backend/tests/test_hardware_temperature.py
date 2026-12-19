from __future__ import annotations

from backend.core.hardware_temperature import service
from backend.core.hardware_temperature.local_collector import LocalCollectorUnavailable


def test_temperature_snapshot_reports_unavailable_local_collector(monkeypatch) -> None:
    def unavailable_collector():
        raise LocalCollectorUnavailable("采集器不可用")

    monkeypatch.setattr(service, "read_local_temperature_devices", unavailable_collector)

    payload = service.get_temperature_snapshot()

    assert payload["status"] == "unavailable"
    assert payload["source"] == "CodeYun"
    assert payload["devices"] == []
    assert payload["message"] == "采集器不可用"


def test_temperature_snapshot_reports_parse_error(monkeypatch) -> None:
    def broken_collector():
        raise ValueError("broken snapshot")

    monkeypatch.setattr(service, "read_local_temperature_devices", broken_collector)

    payload = service.get_temperature_snapshot()

    assert payload["status"] == "error"
    assert payload["devices"] == []
    assert payload["message"] == "本机温度数据暂时无法解析"


def test_temperature_snapshot_returns_local_devices(monkeypatch) -> None:
    monkeypatch.setattr(
        service,
        "read_local_temperature_devices",
        lambda: {
            "status": "ok",
            "observed_at": "2026-08-20T12:00:00+08:00",
            "elevated": True,
            "devices": [
                {
                    "id": "storage:0",
                    "kind": "storage",
                    "name": "NVMe",
                    "drive_letters": ["C:"],
                    "temperature": 60.0,
                    "sensors": [
                        {"id": "a", "name": "综合", "value": 48.0, "source": "windows-storage"},
                        {"id": "b", "name": "传感器 2", "value": 60.0, "source": "windows-storage"},
                    ],
                }
            ],
        },
    )

    payload = service.get_temperature_snapshot()

    assert payload["status"] == "ok"
    assert payload["source"] == "CodeYun"
    assert payload["elevated"] is True
    assert payload["devices"][0]["temperature"] == 60.0
    assert [sensor["value"] for sensor in payload["devices"][0]["sensors"]] == [48.0, 60.0]


def test_temperature_snapshot_partial_without_elevation(monkeypatch) -> None:
    monkeypatch.setattr(
        service,
        "read_local_temperature_devices",
        lambda: {
            "status": "partial",
            "observed_at": "2026-08-20T12:00:00+08:00",
            "elevated": False,
            "devices": [
                {
                    "id": "/amdcpu/0",
                    "kind": "cpu",
                    "name": "CPU",
                    "drive_letters": [],
                    "temperature": None,
                    "sensors": [],
                }
            ],
        },
    )

    payload = service.get_temperature_snapshot()

    assert payload["status"] == "partial"
    assert payload["elevated"] is False
    assert payload["message"] == "部分传感器需要管理员权限"
