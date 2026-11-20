from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_ilink


@pytest.fixture()
def isolated_wechat_store(monkeypatch, tmp_path):
    monkeypatch.setattr(
        wechat_ilink,
        "get_settings",
        lambda: SimpleNamespace(data_dir=tmp_path, secret_key="wechat-test-secret"),
    )
    wechat_ilink._get_fernet.cache_clear()
    wechat_ilink._login_sessions.clear()
    yield tmp_path
    wechat_ilink._get_fernet.cache_clear()
    wechat_ilink._login_sessions.clear()


class FakeResponse:
    def __init__(self, payload, *, ok=True, status_code=200, content=b"", headers=None):
        self._payload = payload
        self.ok = ok
        self.status_code = status_code
        self.text = "{}" if payload is None else str(payload)
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._payload


def test_wechat_ilink_saves_token_encrypted(isolated_wechat_store):
    summary = wechat_ilink.save_account(
        account_id="bot@example",
        token="plain-token",
        user_id="user-1",
        base_url="https://ilink.example.com",
    )

    assert summary["account_id"] == "bot@example"
    assert summary["token_masked"] == "plain...token"

    store_text = (isolated_wechat_store / "wechat-ilink" / "accounts.json").read_text(encoding="utf-8")
    assert "plain-token" not in store_text
    assert wechat_ilink.list_accounts()[0]["user_id"] == "user-1"


def test_wechat_ilink_updates_cursor_and_send_uses_context_token(monkeypatch, isolated_wechat_store):
    wechat_ilink.save_account(
        account_id="bot@example",
        token="plain-token",
        user_id="bot-user",
        base_url="https://ilink.example.com",
    )
    posted_payloads = []

    def fake_post(url, headers=None, data=None, timeout=None):
        posted_payloads.append((url, headers, data, timeout))
        if url.endswith("/ilink/bot/getupdates"):
            return FakeResponse(
                {
                    "ret": 0,
                    "get_updates_buf": "cursor-2",
                    "msgs": [
                        {
                            "seq": 12,
                            "from_user_id": "friend-1",
                            "to_user_id": "bot-user",
                            "create_time_ms": 1710000000000,
                            "message_type": 1,
                            "message_state": 2,
                            "context_token": "context-abc",
                            "item_list": [
                                {
                                    "type": 1,
                                    "text_item": {"text": "你好"},
                                }
                            ],
                        }
                    ],
                }
            )
        return FakeResponse({})

    monkeypatch.setattr(wechat_ilink.requests, "post", fake_post)

    updates = wechat_ilink.get_updates("bot@example", timeout_seconds=1)
    assert updates["messages"][0]["text"] == "你好"

    sent = wechat_ilink.send_text_message("bot@example", to_user_id="friend-1", text="收到")
    assert sent["used_context_token"] is True
    assert posted_payloads[0][0] == "https://ilink.example.com/ilink/bot/getupdates"
    assert posted_payloads[1][0] == "https://ilink.example.com/ilink/bot/sendmessage"
    assert b"context-abc" in posted_payloads[1][2]


def test_wechat_ilink_downloads_inbound_image(monkeypatch, isolated_wechat_store):
    wechat_ilink.save_account(
        account_id="bot@example",
        token="plain-token",
        user_id="bot-user",
        base_url="https://ilink.example.com",
    )
    image_bytes = b"\x89PNG\r\n\x1a\nfake-png"
    aes_key = b"0123456789abcdef"
    encrypted = wechat_ilink._aes_ecb_encrypt(image_bytes, aes_key)

    def fake_post(url, headers=None, data=None, timeout=None):
        return FakeResponse(
            {
                "ret": 0,
                "get_updates_buf": "cursor-2",
                "msgs": [
                    {
                        "seq": 12,
                        "from_user_id": "friend-1",
                        "message_type": 1,
                        "context_token": "context-abc",
                        "item_list": [
                            {
                                "type": 2,
                                "image_item": {
                                    "media": {
                                        "full_url": "https://cdn.example.com/image",
                                        "aes_key": base64.b64encode(aes_key).decode("ascii"),
                                    }
                                },
                            }
                        ],
                    }
                ],
            }
        )

    def fake_get(url, timeout=None):
        assert url == "https://cdn.example.com/image"
        return FakeResponse(None, content=encrypted)

    monkeypatch.setattr(wechat_ilink.requests, "post", fake_post)
    monkeypatch.setattr(wechat_ilink.requests, "get", fake_get)

    updates = wechat_ilink.get_updates("bot@example", timeout_seconds=1)

    image = updates["messages"][0]["images"][0]
    assert image["mime_type"] == "image/png"
    assert image["size"] == len(image_bytes)
    assert image["data_url"].startswith("data:image/png;base64,")
    assert Path(image["path"]).read_bytes() == image_bytes


def test_wechat_ilink_login_confirmation_stores_account(monkeypatch, isolated_wechat_store):
    responses = [
        FakeResponse({"qrcode": "qr-1", "qrcode_img_content": "https://qr.example.com/1.png"}),
        FakeResponse(
            {
                "status": "confirmed",
                "ilink_bot_id": "bot@example",
                "ilink_user_id": "user-1",
                "bot_token": "login-token",
                "baseurl": "https://ilink.example.com",
            }
        ),
    ]

    def fake_get(url, headers=None, timeout=None):
        return responses.pop(0)

    monkeypatch.setattr(wechat_ilink.requests, "get", fake_get)

    login = wechat_ilink.start_login()
    result = wechat_ilink.wait_login(session_key=login["session_key"], timeout_seconds=1)

    assert login["qrcode_url"].startswith("data:image/png;base64,")
    assert result["connected"] is True
    assert result["account"]["account_id"] == "bot@example"
    assert wechat_ilink.list_accounts()[0]["base_url"] == "https://ilink.example.com"


def test_wechat_ilink_send_image_uploads_cdn_and_sends_image(monkeypatch, isolated_wechat_store):
    wechat_ilink.save_account(
        account_id="bot@example",
        token="plain-token",
        user_id="bot-user",
        base_url="https://ilink.example.com",
    )
    posts = []

    def fake_post(url, headers=None, data=None, timeout=None):
        posts.append((url, headers, data))
        if url.endswith("/ilink/bot/getuploadurl"):
            return FakeResponse(
                {
                    "upload_full_url": "https://cdn.example.com/upload",
                }
            )
        if url == "https://cdn.example.com/upload":
            assert len(data) == 16
            return FakeResponse(None, headers={"x-encrypted-param": "download-param"})
        if url.endswith("/ilink/bot/sendmessage"):
            return FakeResponse({})
        raise AssertionError(url)

    monkeypatch.setattr(wechat_ilink.requests, "post", fake_post)

    result = wechat_ilink.send_image_message(
        "bot@example",
        to_user_id="friend-1",
        image_bytes=b"\x89PNG\r\n\x1a\nx",
        filename="x.png",
        context_token="ctx-1",
        timeout_seconds=1,
    )

    assert result["to_user_id"] == "friend-1"
    assert result["image"]["mime_type"] == "image/png"
    assert len(posts) == 3
    assert b'"type":2' in posts[2][2]
    assert b"download-param" in posts[2][2]


def test_wechat_ilink_send_text_fails_closed_on_business_error(monkeypatch, isolated_wechat_store):
    """微信机器人接口 HTTP 200 但 ret != 0 时必须失败关闭。

    真实案例：回复会话窗口失效时 sendmessage 返回
    ``{"ret": -2, "errmsg": "prepare failed"}``；只校验 HTTP 状态会把未送达上报成成功。
    """
    wechat_ilink.save_account(
        account_id="bot@example",
        token="plain-token",
        user_id="bot-user",
        base_url="https://ilink.example.com",
    )

    def fake_post(url, headers=None, data=None, timeout=None):
        if url.endswith("/ilink/bot/sendmessage"):
            return FakeResponse({"ret": -2, "errmsg": "prepare failed"})
        raise AssertionError(url)

    monkeypatch.setattr(wechat_ilink.requests, "post", fake_post)

    with pytest.raises(wechat_ilink.WechatIlinkError) as excinfo:
        wechat_ilink.send_text_message("bot@example", to_user_id="friend-1", text="你好")

    message = str(excinfo.value)
    assert "sendmessage" in message
    assert "ret=-2" in message
    assert "prepare failed" in message


def test_wechat_ilink_send_image_fails_closed_on_upload_business_error(monkeypatch, isolated_wechat_store):
    """取上传地址阶段业务失败时不能继续上传，更不能上报发送成功。"""
    wechat_ilink.save_account(
        account_id="bot@example",
        token="plain-token",
        user_id="bot-user",
        base_url="https://ilink.example.com",
    )
    posts = []

    def fake_post(url, headers=None, data=None, timeout=None):
        posts.append(url)
        if url.endswith("/ilink/bot/getuploadurl"):
            return FakeResponse({"ret": -2, "errmsg": "prepare failed"})
        raise AssertionError(url)

    monkeypatch.setattr(wechat_ilink.requests, "post", fake_post)

    with pytest.raises(wechat_ilink.WechatIlinkError) as excinfo:
        wechat_ilink.send_image_message(
            "bot@example",
            to_user_id="friend-1",
            image_bytes=b"\x89PNG\r\n\x1a\nx",
            filename="x.png",
            timeout_seconds=1,
        )

    assert "getuploadurl" in str(excinfo.value)
    assert posts == ["https://ilink.example.com/ilink/bot/getuploadurl"]
