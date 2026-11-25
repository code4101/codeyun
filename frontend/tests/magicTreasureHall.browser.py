"""Exercise the hall against isolated catalog and account fixtures."""

import asyncio
import json
import re
import sys
import time
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/fanxiu/inventory/magic-treasure-hall"
KEY = "fanxiu.inventory.magic-treasure-hall"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
VUE = re.compile(r"/(?:mountLegacyApp|startMainApp|vue-route-registry|vue(?:-router)?|pinia)[-./]")


def treasure(item_id, name, *, owned=False, rank=0):
    return {
        "id": item_id, "name": name, "rank": rank, "owned": owned, "quality": rank + 1,
        "category": "先天古宝", "type": "灵力", "wujing_level": 11, "catalog_quality_name": "极品",
        "catalog_quality_color": "#bd4515", "catalog_item_id": rank + 200,
        "catalog_description": "测试图鉴说明", "original_effect": "神光护体",
        "upgrade_effects": [
            {"stage": 1, "description": "攻击 +50", "segments": []},
            {"stage": 18, "description": "解锁新效果",
             "segments": [{"text": "解锁新效果", "role": "skill", "color": "#bd4515"}]},
        ],
        "shenlian_gradients": [{"level": 11, "pin": 2, "pin_label": "二炼", "effect_description": "神炼特效",
                                "effect_segments": [], "current": True, "active": True}],
    }


async def attach(page, *, allowed=True, owner=False):
    observations = {"catalog": [], "vue": []}
    revision = "magic-treasure-fixture"
    token = "magic-treasure-test"
    if owner:
        await page.add_init_script(f"localStorage.setItem('token', {json.dumps(token)})")
    page.on("request", lambda request: observations["vue"].append(request.url) if VUE.search(request.url) else None)

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": revision, "user_id": 41 if owner else None})
        if path == "/api/access/context":
            subject = {"kind": "user", "user_id": 41, "is_authenticated": True} if owner else {
                "kind": "anonymous", "is_authenticated": False,
            }
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision=revision, items=[], overrides={},
                subject={**subject, "is_superuser": False},
                effective_keys=[KEY] if allowed else [],
                flat_items={KEY: dict(effective_value=allowed, visible=allowed)},
            ))
        if path == "/api/auth/me" and owner:
            return await route.fulfill(json={"id": 41, "username": "凡修手游", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path in {"/api" + PATH, "/api" + PATH + "/collect"}:
            method = route.request.method
            observations["catalog"].append((method, path))
            if not allowed or (method == "POST" and not owner):
                return await route.fulfill(status=403, json={})
            if owner:
                assert route.request.headers.get("authorization") == "Bearer " + token
            name = "更新后的宝物" if method == "POST" else "宝物甲"
            return await route.fulfill(json={
                "fabao": [treasure("second", "宝物乙")], "houtiangubao": [],
                "xiantiangubao": [treasure("first", name, owned=True, rank=11)],
                "runtime_updated_at": int(time.time()) if owner else 0, "runtime_item_count": 2,
            })
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return observations


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 760}, service_workers="block")
            observed = await attach(page)
            await page.goto(BASE + PATH, wait_until="commit")
            await expect(page.get_by_role("heading", name="宝物甲")).to_be_visible(timeout=30000)
            assert await page.get_by_role("table").locator("tbody button").all_text_contents() == ["宝物甲", "宝物乙"]
            await expect(page.get_by_role("link", name="查看完整图鉴")).to_have_attribute(
                "href", "/fanxiu/wiki?ui=1&tab=item&id=211")
            await expect(page.get_by_text("解锁新效果", exact=True)).to_be_visible()
            await expect(page.get_by_text("攻击 +50", exact=True)).to_have_count(0)
            await expect(page.get_by_text("神炼特效", exact=True)).to_be_visible()
            await expect(page.get_by_role("button", name="从游戏更新")).to_be_disabled()

            search = page.get_by_role("searchbox", name="搜索名称或效果")
            await search.fill("宝物乙")
            await expect(page.get_by_role("table").locator("tbody tr")).to_have_count(1)
            await page.get_by_role("button", name="宝物乙").click()
            await expect(page.get_by_text("攻击 +50", exact=True)).to_be_visible()
            divider = page.get_by_role("separator", name="法宝列表高度")
            height = int(await divider.get_attribute("aria-valuenow"))
            await divider.press("ArrowDown")
            await expect(divider).to_have_attribute("aria-valuenow", str(height + 16))
            assert observed == {"catalog": [("GET", "/api" + PATH)], "vue": []}, observed

            owner = await browser.new_page(service_workers="block")
            authorized = await attach(owner, owner=True)
            await owner.goto(BASE + PATH, wait_until="commit")
            await owner.get_by_role("button", name="从游戏更新").click(timeout=30000)
            await expect(owner.get_by_role("heading", name="更新后的宝物")).to_be_visible()
            assert authorized["catalog"] == [("GET", "/api" + PATH), ("POST", "/api" + PATH + "/collect")]

            denied = await browser.new_page(service_workers="block")
            forbidden = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert forbidden == {"catalog": [], "vue": []}, forbidden
        finally:
            await browser.close()
    print("magic treasure catalog, progression, resizing, refresh and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
