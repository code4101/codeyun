"""Verify the native Qiji calculator against an isolated access context."""

import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/fanxiu/activity-list/qiji-zhumo"
FEATURE_KEY = "fanxiu.activity-list.qiji-zhumo"
STORAGE_KEY = "codeyun_fanxiu_qiji_zhumo_v1"
LEGACY_STORAGE_KEY = "codeyun_fanxiu_stat_optimizer_v1"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
VUE = re.compile(r"/(?:mountLegacyApp|startMainApp|vue-route-registry|vue(?:-router)?|pinia)[-./]")


async def attach(page, *, allowed=True):
    unexpected = []

    def record(request):
        if VUE.search(request.url):
            unexpected.append(request.url)

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "qiji-fixture", "user_id": None})
        if path == "/api/access/context":
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision="qiji-fixture", items=[], overrides={},
                subject={"kind": "anonymous", "is_authenticated": False, "is_superuser": False},
                effective_keys=[FEATURE_KEY] if allowed else [],
                flat_items={FEATURE_KEY: {"effective_value": allowed, "visible": allowed}},
            ))
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        unexpected.append(path)
        return await route.fulfill(status=404, json={})

    page.on("request", record)
    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return unexpected


async def exercise_calculator(browser):
    page = await browser.new_page(viewport={"width": 390, "height": 760}, service_workers="block")
    unexpected = await attach(page)
    legacy = {
        "totalPoints": 13, "baseAttack": 100, "speedPercent": 25, "speedMode": "compound",
        "topCount": 4, "capIncrement": 25, "incrementText": "10，20, 30",
    }
    await page.add_init_script(f"""
      if (!localStorage.getItem({json.dumps(STORAGE_KEY)})) {{
        localStorage.setItem({json.dumps(LEGACY_STORAGE_KEY)}, {json.dumps(json.dumps(legacy))});
      }}
    """)
    await page.goto(BASE + PATH, wait_until="commit")
    await expect(page.get_by_role("heading", name="活动列表 · 奇技诛魔")).to_be_visible(timeout=30000)
    numbers = page.get_by_role("table", name="候选分配").locator("tbody tr")
    tokens = page.get_by_role("spinbutton", name="降神令数量")
    await expect(tokens).to_have_value("65")
    await expect(numbers).to_have_count(4)
    await expect(numbers.first.get_by_role("cell", name="195.313")).to_be_visible()

    await tokens.fill("68")
    await page.get_by_role("button", name="增加降神令数量").click()
    await expect(tokens).to_have_value("73")
    await tokens.press("ArrowDown")
    await expect(tokens).to_have_value("68")
    await expect(page.get_by_text("可升级 13 次，余 3")).to_be_visible()
    await page.get_by_text("线性", exact=True).click()
    await expect(numbers.first.get_by_role("cell", name="175")).to_be_visible()

    increments = page.get_by_role("textbox", name="每级增幅")
    await increments.fill("10，坏值，-5")
    await expect(page.get_by_role("alert")).to_have_text("无法解析：坏值、-5")
    await expect(numbers.get_by_text("暂无数据")).to_be_visible()
    await increments.fill("10")
    await expect(page.get_by_role("alert")).to_have_count(0)
    await page.wait_for_function(
        "(key) => JSON.parse(localStorage.getItem(key) ?? 'null')?.jiangshenTokenCount === 68",
        arg=STORAGE_KEY,
    )
    await page.reload(wait_until="commit")
    await expect(tokens).to_have_value("68", timeout=30000)
    await expect(increments).to_have_value("10")
    await expect(page.get_by_role("radio", name="线性")).to_be_checked()

    await page.get_by_label("查看计算说明").click()
    await expect(page.get_by_text("DPS = 最终攻击力 x 攻速倍率。")).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(page.get_by_text("DPS = 最终攻击力 x 攻速倍率。")).not_to_be_visible()
    await page.get_by_label("查看计算说明").click()
    await page.get_by_role("heading", name="资源", exact=True).click()
    await expect(page.get_by_text("DPS = 最终攻击力 x 攻速倍率。")).not_to_be_visible()

    await page.get_by_role("button", name="恢复默认").click()
    await expect(page.get_by_role("status")).to_have_text("已恢复默认参数")
    await expect(tokens).to_have_value("235")
    await expect(numbers).to_have_count(10)
    await expect(numbers.first.get_by_role("cell", name="1728")).to_be_visible()
    assert not unexpected, unexpected
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await exercise_calculator(browser)
            denied = await browser.new_page(service_workers="block")
            unexpected = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            await expect(denied.get_by_role("heading", name="活动列表 · 奇技诛魔")).to_have_count(0)
            assert await denied.evaluate(f"localStorage.getItem({json.dumps(STORAGE_KEY)})") is None
            assert not unexpected, unexpected
        finally:
            await browser.close()
    print("Qiji React permission, legacy settings, live calculation, help and reset passed")


if __name__ == "__main__":
    asyncio.run(main())
