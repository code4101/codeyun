"""Verify the React diary workbench with synthetic notes and permissions."""

import asyncio
from datetime import datetime
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/notes/center?tab=calendar&ui=1"
KEY = "notes.center"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
CONTENT = re.compile(r"/mountDiaryContent(?:-[^.]+)?\.(?:js|ts)(?:\?|$)")


async def attach(page, allowed=True, release=None):
    requests, chunks = [], []
    await page.add_init_script("localStorage.setItem('token', 'diary-fixture')")
    page.on("request", lambda request: chunks.append(request.url) if CONTENT.search(request.url) else None)
    timestamp = int(datetime.now().replace(day=15, hour=12, minute=0, second=0).timestamp())

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "diary-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 66, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "diary-fixture", "user_id": 66})
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": 66, "username": "diary-fixture", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path.startswith("/api/notes/"):
            requests.append((path, route.request.post_data_json))
        if path in {"/api/notes/query-program", "/api/notes/query"}:
            assert route.request.headers.get("authorization") == "Bearer diary-fixture"
            return await route.fulfill(json={"nodes": [{
                "id": 991, "version": 1, "weight": 1, "title": "星图日记测试节点", "can_edit": False,
                "created_at": timestamp, "updated_at": timestamp, "start_at": timestamp, "custom_fields": [],
            }], "edges": []})
        if path == "/api/notes/category-palette":
            return await route.fulfill(json={"items": []})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    if release is not None:
        async def pause(route):
            await release.wait()
            await route.continue_()
        await page.route(CONTENT, pause)
    return requests, chunks


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        release = asyncio.Event()
        try:
            page = await browser.new_page(viewport={"width": 1180, "height": 800})
            reads, chunks = await attach(page, release=release)
            await page.goto(BASE + PATH, wait_until="commit")
            menu = page.get_by_role("navigation", name="工作区菜单")
            await expect(menu.get_by_role("button", name="日记")).to_be_visible(timeout=30000)
            await expect(page.get_by_role("status").filter(has_text="正在加载日记视图")).to_be_visible()
            assert not reads, reads
            release.set()
            tabs = page.get_by_role("tablist", name="日记视图")
            await expect(tabs.get_by_role("tab", name="日历")).to_have_attribute("aria-selected", "true", timeout=30000)
            await expect(page.get_by_text("星图日记测试节点", exact=True).first).to_be_visible(timeout=30000)
            assert chunks and any(rule["action"] == "exclude" and rule["matcher"].get("value") == "mf:v4_db_storage"
                                  for path, payload in reads if path.endswith("query-program")
                                  for rule in payload["program"]["select"]["rules"])

            await menu.get_by_role("button", name="窗口", exact=True).click()
            await menu.get_by_role("button", name="星图日记设置", exact=True).click()
            field = page.get_by_role("spinbutton", name="月历每日行数上限")
            await field.fill("9")
            await field.press("Enter")
            await page.get_by_role("button", name="调整2号排序规则的优先级").press("ArrowUp")
            await expect(page.get_by_role("combobox", name="排序字段 1")).to_have_value("time")
            assert await page.evaluate("localStorage.getItem('codeyun.notes-center.compact-day-rows.v1:66')") == '9'

            await menu.get_by_role("button", name="视图", exact=True).click()
            await menu.get_by_role("button", name="列表", exact=True).click()
            await expect(tabs.get_by_role("tab", name="列表")).to_have_attribute("aria-selected", "true")
            await page.wait_for_function("new URLSearchParams(location.search).get('tab') === 'list'")
            assert parse_qs(urlsplit(page.url).query)["ui"] == ["1"]
            await tabs.get_by_role("tab", name="列表").press("ArrowLeft")
            await expect(tabs.get_by_role("tab", name="日历")).to_have_attribute("aria-selected", "true")
            await tabs.get_by_role("button", name="关闭 列表").click()
            await expect(tabs.get_by_role("tab", name="列表")).to_have_count(0)
            await page.reload(wait_until="commit")
            await expect(tabs.get_by_role("tab", name="日历")).to_have_attribute("aria-selected", "true", timeout=30000)
            await expect(tabs.get_by_role("tab", name="列表")).to_have_count(0)

            denied = await browser.new_page()
            denied_calls, denied_chunks = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_chunks
        finally:
            release.set()
            await browser.close()
    print("Diary React chrome, settings, tab history, independent lazy views, and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
