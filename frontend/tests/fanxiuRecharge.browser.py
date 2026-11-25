"""Exercise the native recharge calculator with legacy browser state and no game calls."""

import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/recharge'
KEY = 'fanxiu.recharge'
STORAGE_KEY = 'codeyun_fanxiu_recharge_v1'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def attach(page, allowed=True):
    unexpected = []

    async def respond(route):
        path = urlsplit(route.request.url).path
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'recharge-fixture', 'user_id': None})
        if path == '/api/access/context':
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision='recharge-fixture', items=[], overrides={},
                subject=dict(kind='anonymous', is_authenticated=False, is_superuser=False),
                effective_keys=[KEY] if allowed else [],
                flat_items={KEY: dict(effective_value=allowed, visible=allowed)},
            ))
        unexpected.append(path)
        await route.abort()

    await page.route(API, respond)
    await page.route_web_socket(API, lambda _: None)
    page.on('pageerror', lambda error: unexpected.append(str(error)))
    page.on('request', lambda request: unexpected.append(request.url) if LEGACY.search(request.url) else None)
    return unexpected


async def change_preset(page, current, preset):
    await page.get_by_role('button', name=current, exact=False).hover()
    await page.get_by_role('group', name='礼包预设').get_by_role('button', name=preset, exact=True).click()
    return page.get_by_role('dialog', name='提示')


async def verify_default(browser):
    page = await browser.new_page(viewport={'width': 390, 'height': 760}, service_workers='block')
    unexpected = await attach(page)
    await page.goto(BASE + PATH)
    await expect(page.get_by_role('heading', name='凡修充值礼包优化计算器 (Beta)')).to_be_visible()
    await expect(page.get_by_role('status')).to_contain_text('31 / 70 抽')
    table = page.get_by_role('table', name='礼包配置')
    await expect(table.locator('tbody tr')).to_have_count(7)

    calculate = page.get_by_role('button', name='生成最优购买序列')
    await calculate.click()
    result = page.get_by_role('region', name='购买策略建议')
    await expect(result.get_by_text('274 元')).to_be_visible()
    await expect(result.get_by_text('39 抽', exact=True)).to_be_visible()
    await expect(result.get_by_text('0 抽', exact=True)).to_be_visible()
    assert await result.locator('li strong').all_text_contents() == ['18元包', '30元包', '98元包', '128元包']
    await expect(result.get_by_text('最后补位')).to_be_visible()

    purchase = page.get_by_role('spinbutton', name='礼包 1 已购买', exact=True)
    await page.get_by_role('button', name='增加礼包 1 已购买', exact=True).click()
    await expect(purchase).to_have_value('1')
    await expect(page.get_by_role('status')).to_contain_text('33 / 70 抽')
    await page.get_by_role('button', name='添加轮次').click()
    await expect(page.get_by_role('tab', name='第 2 轮')).to_have_attribute('aria-selected', 'true')
    await expect(purchase).to_have_value('0')
    await expect(page.get_by_role('spinbutton', name='免费/灵石抽数')).to_have_value('31')
    await expect(page.get_by_role('status')).to_contain_text('64 / 140 抽')

    dialog = await change_preset(page, '2026春节', '2026/3/30 大话转转乐')
    await expect(dialog).to_contain_text('将丢失当前已填写的购买数量。')
    await dialog.get_by_role('button', name='取消').click()
    await expect(table.locator('tbody tr')).to_have_count(7)
    dialog = await change_preset(page, '2026春节', '2026/3/30 大话转转乐')
    await dialog.get_by_role('button', name='确定').click()
    await expect(table.locator('tbody tr')).to_have_count(8)
    await expect(table.get_by_text('∞抽 / ∞元', exact=True)).to_be_visible()
    await page.get_by_role('button', name='添加礼包').click()
    await expect(table.locator('tbody tr')).to_have_count(9)
    fractional = page.get_by_role('spinbutton', name='礼包 9 包含抽数', exact=True)
    await fractional.fill('2.75')
    await fractional.press('ArrowUp')
    await expect(fractional).to_have_value('3.25')
    await page.get_by_role('button', name='删除礼包 9').click()
    await expect(table.locator('tbody tr')).to_have_count(8)

    await page.get_by_role('button', name='删除第 2 轮').click()
    dialog = page.get_by_role('dialog', name='提示')
    await expect(dialog).to_contain_text('确定删除这一轮吗？')
    await page.keyboard.press('Escape')
    await expect(dialog).to_have_count(0)
    await expect(page.get_by_role('tab', name='第 2 轮')).to_be_visible()
    await page.get_by_role('button', name='删除第 2 轮').click()
    await dialog.get_by_role('button', name='确定').click()
    await expect(page.get_by_role('tab', name='第 2 轮')).to_have_count(0)
    await expect(purchase).to_have_value('1')

    await page.get_by_role('spinbutton', name='本轮目标抽数').fill('30')
    await calculate.click()
    await expect(result.get_by_role('status')).to_have_text('已达成目标，无需继续购买！')
    await page.wait_for_function('(key) => JSON.parse(localStorage.getItem(key))?.rounds[0].target_pulls === 30', arg=STORAGE_KEY)
    await page.reload()
    await expect(page.get_by_role('spinbutton', name='本轮目标抽数')).to_have_value('30')
    await expect(purchase).to_have_value('1')
    assert not unexpected, unexpected
    await page.close()


async def verify_legacy_state(browser):
    states = {
        'version': 1, 'active_tab': '1',
        'rounds': [
            dict(id=8, target_pulls=8.25, free_pulls=1.25, packs=[
                dict(name='旧小包', price=4, pulls=2.5, limit=1, purchased=1),
            ]),
            dict(id=19, target_pulls=9.25, free_pulls=0.5, packs=[
                dict(name='旧不限购', price=9, pulls=3.25, limit=0, purchased=1),
                dict(name='大礼包', price=108, pulls=10, limit=1, purchased=0),
            ]),
        ],
    }
    page = await browser.new_page(service_workers='block')
    unexpected = await attach(page)
    await page.add_init_script(f'localStorage.setItem({json.dumps(STORAGE_KEY)}, {json.dumps(json.dumps(states))})')
    await page.goto(BASE + PATH)
    await expect(page.get_by_role('tab', name='第 2 轮')).to_have_attribute('aria-selected', 'true')
    await expect(page.get_by_role('status')).to_contain_text('7.5 / 17.5 抽')
    await page.get_by_role('button', name='生成最优购买序列').click()
    result = page.get_by_role('region', name='购买策略建议')
    await expect(result.get_by_text('36 元')).to_be_visible()
    await expect(result.get_by_text('13 抽', exact=True)).to_be_visible()
    await expect(result.get_by_text('3 抽', exact=True)).to_be_visible()
    assert await result.locator('li strong').all_text_contents() == ['旧不限购'] * 4
    assert not unexpected, unexpected
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            denied = await browser.new_page(service_workers='block')
            unexpected = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH)
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            await expect(denied.get_by_role('heading', name='凡修充值礼包优化计算器 (Beta)')).to_have_count(0)
            assert not unexpected, unexpected
            await denied.close()
            await verify_default(browser)
            await verify_legacy_state(browser)
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
