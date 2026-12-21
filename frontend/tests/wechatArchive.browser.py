"""Verify archive permissions, source selection and workflows with intercepted APIs."""

import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
VUE = re.compile(r"/(?:startMainApp|mountLegacyApp|vue-route-registry|vue(?:-router)?|pinia)[-./]")
PREFIX = "/api/wechat-archive/"


async def fixture(page, *, allowed, qq_device=True):
    requests = []
    legacy = []
    started = False
    await page.add_init_script("localStorage.setItem('token','archive-fixture')")
    page.on("request", lambda request: legacy.append(request.url) if VUE.search(request.url) else None)

    async def serve(route):
        nonlocal started
        url = urlsplit(route.request.url)
        if url.path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "archive-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "id": 12, "user_id": 12, "is_authenticated": True},
                "effective_keys": list(allowed),
                "flat_items": {key: {"effective_value": key in allowed, "visible": key in allowed}
                               for key in ("notes.wechat", "notes.qq")},
            })
        if url.path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "archive-fixture", "user_id": 12})
        if url.path == "/api/auth/me":
            return await route.fulfill(json={"id": 12, "username": "archive-fixture", "is_superuser": False})
        if url.path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if not url.path.startswith(PREFIX):
            return await route.fulfill(status=404, json={})
        path = url.path.removeprefix(PREFIX)
        query = {name: values[-1] for name, values in parse_qs(url.query).items()}
        requests.append((path, query))
        assert route.request.headers.get("authorization") == "Bearer archive-fixture"
        if path == "db-devices":
            wechat_device = {"id": "wx", "label": "微信归档", "source_format": "wechat_4",
                             "ready": True, "current": True, "can_sync_live": True}
            tim_device = {"id": "tim", "label": "TIM归档", "source_format": "tim_legacy", "ready": True}
            return await route.fulfill(json={"items": [wechat_device, tim_device] if qq_device else [wechat_device]})
        device = query.get("device_id")
        if path == "db-status":
            return await route.fulfill(json={"device_id": device, "db_storage_path": "归档",
                                            "structured_total": 41, "structured_chats": 1})
        if path == "db-chats":
            folded = query["scope"] == "folded"
            group = {"username": "g", "name": "测试群", "message_count": 41, "chat_type": "chatroom"}
            row = {"username": "qq" if device == "tim" else "wx", "name": "QQ朋友" if device == "tim" else "微信朋友",
                   "message_count": 41, "chat_type": "contact"}
            if not folded and device == "wx":
                row = {"username": "folded", "is_folded_entry": True, "message_count": 1, "unread_count": 3}
            items = [group] if folded else [row]
            return await route.fulfill(json={"items": items, "total": len(items)})
        if path == "db-message-types":
            return await route.fulfill(json={"items": [{"local_type": 1, "count": 41}]})
        if path == "db-message-count":
            return await route.fulfill(json={"total": 1})
        if path == "db-messages":
            has_resources = query["include_resources"] == "true"
            result = {"local_id": 1, "sender_name": "测试发送者", "local_type": 1,
                      "message_text": f"测试消息 {query.get('q') or device} {query.get('offset')}"}
            if has_resources:
                result["resource"] = {"items": [{"export": {"kind": "image", "download_name": "image/probe.png",
                                                            "file_name": "probe.png", "size": 90}}]}
            return await route.fulfill(json={"items": [result], "total": 1 if query.get("q") else 41})
        if path == "db-media/image/probe.png":
            return await route.fulfill(body=b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>', content_type="image/svg+xml")
        if path == "db-chat-book/status":
            snapshot = {"status": "done", "title": "测试群志", "library_path": "/notes/library"} if started else None
            return await route.fulfill(json={"snapshot": snapshot, "task": None})
        if path == "db-chat-book/start":
            assert route.request.post_data_json["device_id"] == "wx"
            started = True
            return await route.fulfill(json={"task": {"task_id": "mock", "running": True}})
        if path == "db-chat-book/tasks/mock":
            return await route.fulfill(json={"task_id": "mock", "status": "completed"})
        if path == "db-sync-live":
            assert route.request.method == "POST" and device == "wx"
            return await route.fulfill(json={"copy": {"copied": 1}, "decrypt": {"decrypted": 1}, "media": {"new_files": 2}})
        raise AssertionError((path, query))

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return requests, legacy


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            wx = await browser.new_page(viewport={"width": 1280, "height": 820}, service_workers="block")
            wx_calls, wx_legacy = await fixture(wx, allowed={"notes.wechat"})
            await wx.goto(BASE + "/notes/wechat", wait_until="commit")
            await wx.get_by_role("button", name="折叠的聊天").click(timeout=30000)
            await wx.get_by_role("button", name="测试群").click(timeout=30000)
            await expect(wx.get_by_text(re.compile(r"测试消息 wx 40"))).to_be_visible(timeout=30000)
            await wx.get_by_role("button", name="probe.png").click()
            preview = wx.get_by_role("dialog", name="图片预览")
            await expect(preview).to_be_visible()
            await wx.context.grant_permissions(["clipboard-read", "clipboard-write"])
            await preview.get_by_role("button", name="复制图片", exact=True).click()
            await expect(preview.get_by_text("已复制图片，可直接粘贴", exact=True)).to_be_visible()
            assert await wx.evaluate("(async () => (await navigator.clipboard.read()).some(item => item.types.includes('image/png')))()")
            await wx.keyboard.press("Escape")
            await expect(preview).to_have_count(0)
            search = wx.get_by_role("searchbox", name="搜索消息")
            await search.fill("关键词")
            await search.press("Enter")
            await expect(wx.get_by_text(re.compile(r"测试消息 关键词 0"))).to_be_visible()
            await wx.get_by_role("button", name="语录成书").click()
            book = wx.get_by_role("dialog", name="群聊语录成书")
            await book.get_by_role("button", name="开始整理").click()
            await expect(book.get_by_role("button", name="打开图书馆")).to_be_visible()
            await book.get_by_role("button", name="关闭").click()
            await wx.get_by_role("button", name="同步本机").click()
            await expect(wx.get_by_text(re.compile(r"同步完成，复制 1"))).to_be_visible()
            assert not wx_legacy, wx_legacy
            assert all(query.get("device_id", "wx") == "wx" for _, query in wx_calls)
            assert [query["include_resources"] for path, query in wx_calls if path == "db-messages"][:2] == ["false", "true"]

            qq = await browser.new_page(service_workers="block")
            qq_calls, qq_legacy = await fixture(qq, allowed={"notes.qq"})
            await qq.goto(BASE + "/notes/qq-data", wait_until="commit")
            await qq.get_by_role("button", name="QQ朋友").click(timeout=30000)
            await expect(qq.get_by_text(re.compile(r"测试消息 tim 40"))).to_be_visible()
            await expect(qq.get_by_text(re.compile("CodeYun缓存"))).to_be_visible()
            await expect(qq.get_by_role("button", name="同步本机")).to_be_disabled()
            await expect(qq.get_by_role("button", name="语录成书")).to_have_count(0)
            assert all(query.get("device_id", "tim") == "tim" for _, query in qq_calls)
            assert not qq_legacy and all(query.get("include_resources") != "true" for _, query in qq_calls)

            missing = await browser.new_page(service_workers="block")
            empty_calls, _ = await fixture(missing, allowed={"notes.qq"}, qq_device=False)
            await missing.goto(BASE + "/notes/qq-data", wait_until="commit")
            await expect(missing.get_by_text("暂无 QQ/TIM 设备")).to_be_attached(timeout=30000)
            assert [path for path, _ in empty_calls] == ["db-devices"], empty_calls

            for path, permission in [("/notes/wechat-data", "notes.qq"), ("/notes/qq-data", "notes.wechat")]:
                denied = await browser.new_page(service_workers="block")
                forbidden, denied_legacy = await fixture(denied, allowed={permission})
                await denied.goto(BASE + path, wait_until="commit")
                await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
                assert not forbidden and not denied_legacy, (forbidden, denied_legacy)
        finally:
            await browser.close()
    print("WeChat and QQ archives, source scope, permissions, media, sync and book workflow passed")


if __name__ == "__main__":
    asyncio.run(main())
