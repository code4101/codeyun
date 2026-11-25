"""Verify the native spirit hall against an isolated storage and access fixture."""

import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/fanxiu/inventory/spirit-artifact-hall"
SYNC = "/api/fanxiu/business-data/storage-bag/sync"
KEY = "fanxiu.inventory.spirit-artifact-hall"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
VUE = re.compile(r"/(?:mountLegacyApp|startMainApp|vue-route-registry|vue(?:-router)?|pinia)[-./]")


def snapshot(synced):
    def bag(title, quantity, artifact, part):
        return {"title": title, "quantity": quantity, "choices": [
            {"artifactName": artifact, "partName": part, "rawName": f"{artifact}·{part}"},
        ]}

    return {
        "runtime_complete": True, "runtime_source": "lua_main_state_server_sync",
        "runtime_equipped_count": 3, "runtime_updated_at": 1795500000,
        "artifacts": [
            {"order": 9, "name": "青暝岁月灯", "core_attributes": ["测试核心"], "rows": [
                {"order": 2, "part_name": "芯", "rank": 6, "realm": 1, "runtime_base_id": 106, "stage": "预备"},
                {"order": 1, "part_name": "盏", "rank": 7, "realm": 0, "runtime_base_id": 105, "stage": "初始"},
            ]},
            {"order": 1, "name": "弥罗宝光幢", "rows": [
                {"order": 1, "part_name": "焰", "rank": 5, "realm": 2, "runtime_base_id": 106, "stage": "无双"},
            ]},
        ],
        "market_currency_count": 19 if synced else 7,
        "market_items": [
            {"artifactName": "青冥岁月灯", "partName": "盏", "cost": 80},
            {"artifactName": "青暝岁月灯", "partName": "盏", "cost": 120},
            {"artifactName": "青暝岁月灯", "partName": "芯", "cost": 80},
            {"artifactName": "不存在", "partName": "芯", "cost": 40},
        ],
        "storage_bag_items": [
            bag("弥罗自选宝匣·贰", 4, "弥罗宝光幢", "焰"),
            bag("珍藏灵器自选匣", 9 if synced else 2, "青冥岁月灯", "盏"),
            bag("弥罗自选宝匣·壹", 2, "弥罗宝光幢", "焰"),
        ],
    }


async def attach(page, *, allowed=True, owner=False):
    revision = "spirit-artifact-hall-fixture"
    token = "isolated-hall-owner"
    calls = []
    state = {"synced": False, "fail_read": False, "vue": []}
    if owner:
        await page.add_init_script(f"localStorage.setItem('token', {json.dumps(token)})")
    page.on("request", lambda request: state["vue"].append(request.url) if VUE.search(request.url) else None)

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
                subject={**subject, "is_superuser": False}, effective_keys=[KEY] if allowed else [],
                flat_items={KEY: dict(effective_value=allowed, visible=allowed)},
            ))
        if path == "/api/auth/me" and owner:
            return await route.fulfill(json={"id": 41, "username": "凡修手游", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        calls.append((route.request.method, path))
        if allowed and path == "/api" + PATH and route.request.method == "GET":
            if state["fail_read"]:
                state["fail_read"] = False
                return await route.fulfill(status=503, json={"detail": "测试读取失败"})
            return await route.fulfill(json=snapshot(state["synced"]))
        if allowed and owner and path == SYNC and route.request.method == "POST":
            assert route.request.headers.get("authorization") == "Bearer " + token
            state["synced"] = True
            return await route.fulfill(json={"ok": True})
        return await route.fulfill(status=403, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return state, calls


async def verify_guest(browser):
    page = await browser.new_page(viewport={"width": 390, "height": 760}, service_workers="block")
    state, calls = await attach(page)
    await page.goto(BASE + PATH, wait_until="commit")
    await expect(page.get_by_role("heading", name="道具仓库 · 2 灵器")).to_be_visible(timeout=30000)
    await expect(page.get_by_role("button", name="同步储物袋")).to_be_disabled()
    await expect(page.get_by_text("每件 80 元魄", exact=False)).to_be_visible()
    market = page.get_by_role("table", name="珍宝阁灵器")
    await expect(market.get_by_role("rowheader", name="1 青暝岁月灯")).to_be_visible()
    await expect(market.locator("tbody td").nth(0)).to_have_text("0阶")
    await expect(market.locator("tbody td").nth(1)).to_have_text("6阶")
    overview = page.get_by_role("table", name="灵器总览")
    await expect(overview.get_by_text("测试核心")).to_be_visible()
    assert await page.get_by_role("region", name="储物袋").get_by_role("heading", level=3).all_text_contents() == [
        "1 珍藏灵器自选匣", "2 弥罗系列",
    ]
    realms = page.get_by_role("table", name="弥罗系列")
    assert await realms.locator("tbody th").all_text_contents() == ["弥罗自选宝匣·壹", "弥罗自选宝匣·贰"]
    await expect(realms.get_by_role("cell", name="2境").first).to_be_visible()
    assert calls == [("GET", "/api" + PATH)], calls
    assert not state["vue"], state["vue"]
    await page.close()


async def verify_owner(browser):
    page = await browser.new_page(service_workers="block")
    await page.clock.install()
    state, calls = await attach(page, owner=True)
    await page.goto(BASE + PATH, wait_until="commit")
    await expect(page.get_by_text("服务器装配引用", exact=False)).to_be_visible(timeout=30000)
    await page.get_by_role("button", name="同步储物袋").click()
    await expect(page.get_by_role("status")).to_have_text("储物袋数量与自选奖励已同步")
    await expect(page.get_by_text("数量：9", exact=True)).to_be_visible()
    await expect(page.get_by_text("灵器铸形元魄：7", exact=True)).to_be_visible()
    assert calls == [("GET", "/api" + PATH), ("POST", SYNC), ("GET", "/api" + PATH)], calls

    state["fail_read"] = True
    await page.get_by_role("button", name="刷新数据库快照").click()
    await expect(page.get_by_role("alert")).to_have_text("测试读取失败")
    await expect(page.get_by_text("灵器铸形元魄：7", exact=True)).to_be_visible()
    await page.get_by_role("button", name="刷新数据库快照").click()
    await expect(page.get_by_text("灵器铸形元魄：19", exact=True)).to_be_visible()
    async with page.expect_response(lambda response: urlsplit(response.url).path == "/api" + PATH):
        await page.clock.fast_forward(10000)
    assert calls[-3:] == [("GET", "/api" + PATH)] * 3, calls
    assert not state["vue"], state["vue"]
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_guest(browser)
            await verify_owner(browser)
            denied = await browser.new_page(service_workers="block")
            state, calls = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not calls and not state["vue"], state
        finally:
            await browser.close()
    print("Spirit hall React matrices, access, explicit synchronization, refresh and polling passed")


if __name__ == "__main__":
    asyncio.run(main())
