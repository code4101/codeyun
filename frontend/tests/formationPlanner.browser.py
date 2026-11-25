"""Verify the React formation planner with a browser-local legacy plan and mock inventory."""

import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
HALL = "/fanxiu/inventory/magic-treasure-hall"
PATH = HALL + "/formations"
KEY = "fanxiu.inventory.magic-treasure-formations"
STORAGE = "fanxiu:magic-treasure-formations:41"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
VUE = re.compile(r"/(?:mountLegacyApp|startMainApp|vue-route-registry|vue(?:-router)?|pinia)[-./]")
TOKEN = "formation-fixture-owner"


async def attach(page, *, allowed, owner):
    seen = {"inventory": [], "vue": [], "status": 200}
    if owner:
        legacy = {
            STORAGE: {"version": 2, "cards": [{"id": "legacy", "templateId": "fixture", "slots": [
                {"itemId": "item-00", "locked": True},
            ]}]},
            "fanxiu:magic-treasure-formation-templates:41": {"templates": [{
                "id": "fixture", "name": "旧阵图", "rawConditions": ["入阵1个仙品法宝"],
            }]},
        }
        await page.add_init_script(f"""
            localStorage.setItem('token', {json.dumps(TOKEN)});
            for (const [key, value] of Object.entries({json.dumps(legacy, ensure_ascii=False)})) {{
              if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify(value));
            }}
        """)
    page.on("request", lambda request: seen["vue"].append(request.url) if VUE.search(request.url) else None)

    async def serve(route):
        path = urlsplit(route.request.url).path
        subject = {"kind": "user", "is_authenticated": True, "user_id": 41} if owner else {
            "kind": "anonymous", "is_authenticated": False,
        }
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "formations-fixture", "user_id": subject.get("user_id")})
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "formations-fixture", "items": [], "overrides": {},
                "subject": {**subject, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if path == "/api/auth/me" and owner:
            return await route.fulfill(json={"id": 41, "username": "测试用户", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path == "/api" + HALL:
            seen["inventory"].append(route.request.method)
            assert allowed and route.request.method == "GET"
            if owner:
                assert route.request.headers.get("authorization") == f"Bearer {TOKEN}"
            if seen["status"] != 200:
                return await route.fulfill(status=seen["status"], json={"detail": "暂时无法读取法宝"})
            items = [
                {"id": f"item-{index:02}", "name": f"测试法宝{index:02}", "type": "攻击",
                 "rank": index + 1, "quality": 2, "shenlian": 0, "date": "2026-01-01", "main_use": "追击,持续"}
                for index in range(10)
            ]
            return await route.fulfill(json={"fabao": items, "xiantiangubao": [], "houtiangubao": []})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return seen


async def exercise_owner(browser):
    page = await browser.new_page(viewport={"width": 1280, "height": 870}, service_workers="block")
    seen = await attach(page, allowed=True, owner=True)
    await page.goto(BASE + PATH, wait_until="commit")
    card = page.get_by_role("article", name="旧阵图")
    await expect(card.get_by_text("1/8 · 已触发 1/1")).to_be_visible(timeout=30000)
    await expect(card.get_by_role("textbox", name="触发条件 1")).to_have_value("入阵1个仙品法宝")
    first = card.get_by_role("combobox", name="第 1 个法宝槽")
    second = card.get_by_role("combobox", name="第 2 个法宝槽")
    await expect(first).to_have_value(re.compile("测试法宝00"))
    await expect(card.get_by_role("button", name="解锁第 1 个法宝槽")).to_be_visible()

    await second.fill("测试法宝01")
    await card.get_by_role("option", name=re.compile("测试法宝01")).click()
    await card.get_by_role("region", name="法宝槽位").get_by_role("button", name="调整顺序，当前第 2 项").press("ArrowUp")
    await expect(first).to_have_value(re.compile("测试法宝01"))
    await expect(card.get_by_role("button", name="解锁第 2 个法宝槽")).to_be_visible()
    await card.get_by_role("button", name="清空未锁定").click()
    await expect(first).to_have_value("")
    await expect(second).to_have_value(re.compile("测试法宝00"))
    await card.get_by_role("button", name="添加条件").click()
    rule = card.get_by_role("textbox", name="触发条件 2")
    await rule.fill("暂未识别")
    await expect(rule).to_have_attribute("aria-invalid", "true")
    await rule.fill("入阵2个仙品法宝")
    await expect(rule).to_have_attribute("aria-invalid", "false")
    await card.get_by_role("button", name="编辑词条说明").nth(1).click()
    details = card.get_by_role("textbox", name="词条说明 2")
    await details.fill("说明一\n说明二")
    await details.press("Escape")
    await expect(card.get_by_text(re.compile(r"说明一\s+说明二"))).to_be_visible()
    await card.get_by_role("button", name="智能放置").click(timeout=30000)
    await expect(card.get_by_text("8/8 · 已触发 2/2")).to_be_visible()

    await page.get_by_role("button", name="新增空白卡片").click()
    blank = page.get_by_role("article", name="新阵图2")
    await blank.get_by_role("combobox", name="第 1 个法宝槽").fill("测试法宝00")
    await expect(blank.get_by_text("没有匹配的法宝")).to_be_visible()
    await blank.get_by_role("combobox", name="第 1 个法宝槽").press("Escape")
    await blank.get_by_role("textbox", name="阵图备注").fill("浏览器本地配置")

    seen["status"] = 503
    await page.get_by_role("button", name="刷新法宝").click()
    await expect(page.get_by_role("alert")).to_have_text("暂时无法读取法宝")
    await expect(card.get_by_text("8/8 · 已触发 2/2")).to_be_visible()
    seen["status"] = 200
    await page.reload(wait_until="commit")
    await expect(card.get_by_text("8/8 · 已触发 2/2")).to_be_visible(timeout=30000)
    await expect(blank.get_by_role("textbox", name="阵图备注")).to_have_value("浏览器本地配置")
    assert await page.evaluate("(key) => JSON.parse(localStorage.getItem(key)).version", STORAGE) == 6
    assert await page.evaluate("localStorage.getItem('fanxiu:magic-treasure-formations:fanxiu')") is None
    assert seen["inventory"] == ["GET", "GET", "GET"], seen
    assert not seen["vue"], seen
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await exercise_owner(browser)
            denied = await browser.new_page(service_workers="block")
            seen = await attach(denied, allowed=False, owner=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not seen["inventory"] and not seen["vue"], seen
        finally:
            await browser.close()
    print("Formation planner legacy storage, rules, slots, recipes, refresh, and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
