"""Verify the React calculator with fixture storage, auth and defaults."""

import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/fanxiu/calculator"
KEY = "fanxiu.calculator"
STORE = "soul_backpack_v7_vue"
DEFAULTS = "/api/fanxiu/beast-spirit/default-layout"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
VUE = re.compile(r"/(?:mountLegacyApp|startMainApp|vue-route-registry|vue(?:-router)?|pinia)[-./]")


async def intercept(page, *, allowed=True, signed_in=False, storage=None):
    calls, vue = [], []
    if signed_in:
        await page.add_init_script("localStorage.setItem('token', 'soul-fixture')")
    if storage is not None:
        await page.add_init_script(f"localStorage.setItem({json.dumps(STORE)}, {json.dumps(json.dumps(storage))})")
    page.on("request", lambda request: vue.append(request.url) if VUE.search(request.url) else None)
    subject = {"kind": "user" if signed_in else "anonymous", "user_id": 35 if signed_in else None,
               "is_authenticated": signed_in, "is_superuser": False}

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "soul-fixture", "items": [], "overrides": {},
                "subject": subject, "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "soul-fixture", "user_id": subject["user_id"]})
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": 35, "username": "soul-fixture", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path == DEFAULTS:
            calls.append((route.request.method, route.request.headers.get("authorization")))
            if not (allowed and signed_in):
                return await route.fulfill(status=403, json={})
            return await route.fulfill(json={
                "rows": 3, "cols": 2, "items": [{"item_id": "catalog", "score": 52, "code": "1"}],
            })
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return calls, vue


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            legacy = {"rows": 1, "cols": 4, "items": [
                {"id": "a", "code": "111", "score": 8},
                {"id": "b", "code": "11", "score": 6},
                {"id": "c", "code": "11", "score": 6},
            ]}
            page = await browser.new_page(viewport={"width": 390, "height": 780}, service_workers="block")
            calls, vue = await intercept(page, storage=legacy)
            await page.goto(BASE + PATH, wait_until="commit")
            result = page.get_by_role("region", name="计算结果")
            await expect(result.get_by_text("12", exact=True)).to_be_visible(timeout=30000)
            assert await page.locator(".soul-board span").all_text_contents() == ["2", "2", "3", "3"]
            await page.get_by_role("button", name="移动兽魂 2").press("ArrowUp")
            await expect(page.get_by_role("spinbutton", name="兽魂 1评分")).to_have_value("6")
            saved = await page.evaluate(f"JSON.parse(localStorage.getItem({json.dumps(STORE)}))")
            assert [row["id"] for row in saved["items"]] == ["b", "a", "c"]
            await page.get_by_role("button", name=re.compile(r"兽魂 1形状")).click()
            await page.get_by_role("button", name="拐角(3)", exact=True).click()
            await page.get_by_role("button", name="兽魂 1顺时针旋转").click()
            await page.get_by_role("button", name="兽魂 1左右翻转").click()
            saved_code = await page.evaluate(f"JSON.parse(localStorage.getItem({json.dumps(STORE)})).items[0].code")
            assert saved_code == "11;10"

            payload = {"rows": "2", "cols": 2, "items": [{"val": "custom", "custom": " #\n##", "score": "30"}]}
            await page.locator("input[type=file]").set_input_files({
                "name": "old-layout.json", "mimeType": "application/json", "buffer": json.dumps(payload).encode(),
            })
            await page.get_by_role("dialog").get_by_role("button", name="确定").click()
            await expect(result.get_by_text("30", exact=True)).to_be_visible()
            await expect(page.get_by_role("textbox", name="兽魂 1自定义形状")).to_have_value(" #\n##")
            await expect(page.get_by_role("table", name="单件兽魂评分").locator("tbody tr")).to_have_count(10)
            assert await page.locator(".soul-calculator").evaluate("(node) => node.scrollWidth <= node.clientWidth + 1")
            assert not calls and not vue, (calls, vue)

            await page.get_by_role("button", name="重置布局").click()
            await page.get_by_role("dialog").get_by_role("button", name="取消").click()
            await expect(result.get_by_text("30", exact=True)).to_be_visible()
            await page.get_by_role("button", name="重置布局").click()
            await page.get_by_role("dialog").get_by_role("button", name="确定").click()
            await expect(result.get_by_text("220", exact=True)).to_be_visible()
            assert not calls, calls

            member = await browser.new_page(service_workers="block")
            authorized, legacy_assets = await intercept(member, signed_in=True)
            await member.goto(BASE + PATH, wait_until="commit")
            await expect(member.get_by_text("52", exact=True)).to_be_visible(timeout=30000)
            assert authorized == [("GET", "Bearer soul-fixture")] and not legacy_assets

            denied = await browser.new_page(service_workers="block")
            forbidden, legacy_assets = await intercept(denied, allowed=False, signed_in=True)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not forbidden and not legacy_assets, (forbidden, legacy_assets)
        finally:
            await browser.close()
    print("soul calculator background solve, old files, reorder, defaults and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
