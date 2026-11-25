"""Verify the static resource reference and its access gate with browser-local HTTP fixtures."""

import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/activity-list/divine-resource'
DEEP_LINK = PATH + '?ui=1&from=activity#comparison'
KEY = 'fanxiu.activity-list.divine-resource'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
TABLES = {
    '神物基础折算': [
        ['编号', '神物', '对应活动', '单件价值(灵石)', '日产数量', '周产数量'],
        ['1', '天雷竹', '魔道入侵', '0.6', '96', '672'],
        ['2', '玄玉葫芦', '云梦试剑', '0.4', '144', '1008'],
        ['3', '星海火树', '兽渊探秘', '0.3', '192', '1344'],
        ['4', '堕天松', '虚天殿', '0.2', '288', '2016'],
        ['5', '灵眼神树', '天地弈局', '0.15', '384', '2688'],
    ],
    '月光神物宝匣': [
        ['编号', '神物', '宝匣数量', '单件价值(灵石)', '总价值(灵石)', '倍率'],
        ['1', '天雷竹', '6700', '0.6', '4020', '101%'],
        ['2', '堕天松', '20000', '0.2', '4000', '100%'],
        ['3', '星海火树', '13300', '0.3', '3990', '100%'],
        ['4', '玄玉葫芦', '10000', '0.4', '4000', '100%'],
        ['5', '灵眼神树', '26700', '0.15', '4005', '100%'],
    ],
    '拜谒日常': [
        ['编号', '选项', '奖励内容', '总价值(灵石)', '倍率'],
        ['1', '巅峰', '淬体精魄20 + 珍品饲灵丸20 + 炼丹灵草匣', '600', '100%'],
        ['2', '魔道', '天雷竹 1100', '660', '110%'],
        ['3', '万剑', '玄玉葫芦 1500', '600', '100%'],
        ['4', '潮汐', '星海火树 2000', '600', '100%'],
        ['5', '幻虚', '堕天松 3000', '600', '100%'],
        ['6', '仙弈', '灵眼神树 4000', '600', '100%'],
    ],
}


async def attach_access_fixture(page, allowed):
    unexpected_api = []
    legacy_requests = []
    errors = []
    context = {
        'registry_version': 2,
        'navigation_revision': 'fixture',
        'subject': {'kind': 'anonymous', 'is_authenticated': False, 'is_superuser': False,
                    'user_id': None, 'username': None},
        'overrides': {},
        'items': [],
        'flat_items': {KEY: {'effective_value': allowed, 'visible': allowed}},
        'effective_keys': [KEY] if allowed else [],
    }

    async def respond(route):
        request = route.request
        path = urlsplit(request.url).path
        if request.method == 'GET' and path == '/api/access/context':
            return await route.fulfill(json=context)
        unexpected_api.append((request.method, path))
        await route.abort()

    def record_legacy_request(request):
        path = urlsplit(request.url).path
        if LEGACY.search(path):
            legacy_requests.append(path)

    page.on('request', record_legacy_request)
    page.on('pageerror', lambda error: errors.append(str(error)))
    await page.route(API, respond)
    await page.route_web_socket(API, lambda _: None)
    return unexpected_api, legacy_requests, errors


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 940})
            api, assets, errors = await attach_access_fixture(page, allowed=True)
            await page.goto(BASE + DEEP_LINK)
            await expect(page.get_by_role('heading', name='活动列表 · 神物资源')).to_be_visible()
            await expect(page.get_by_text('57.6 灵石', exact=True)).to_be_visible()
            await expect(page.get_by_text('1 次 = 1 天自然产出', exact=True)).to_be_visible()
            assert page.url == BASE + DEEP_LINK
            for title, expected_rows in TABLES.items():
                table = page.get_by_role('table', name=title)
                await expect(table).to_be_visible()
                assert await table.get_by_role('row').evaluate_all('rows => rows.map(row => Array.from(row.cells, cell => cell.innerText))') == expected_rows

            await page.set_viewport_size({'width': 390, 'height': 760})
            reference = page.locator('.divine-resource-page')
            assert await reference.evaluate('el => el.scrollWidth === el.clientWidth')
            table_scroll = page.get_by_role('region', name='月光神物宝匣')
            assert await table_scroll.evaluate('el => el.scrollWidth > el.clientWidth')
            await table_scroll.focus()
            await table_scroll.press('ArrowRight')
            await page.wait_for_function("document.querySelector('[aria-labelledby=divine-resource-chest]').scrollLeft > 0")
            assert not api and not errors and not assets, (api, errors, assets)

            blocked = await browser.new_page()
            api, assets, errors = await attach_access_fixture(blocked, allowed=False)
            await blocked.goto(BASE + DEEP_LINK)
            await expect(blocked.locator('[data-page-access=denied]')).to_be_visible()
            await expect(blocked.get_by_role('heading', name='活动列表 · 神物资源')).to_have_count(0)
            assert blocked.url == BASE + DEEP_LINK
            assert not api and not errors and not assets, (api, errors, assets)
        finally:
            await browser.close()
    print('Resource tables, deep link, mobile keyboard scrolling, authorization and React-only loading passed.')


if __name__ == '__main__':
    asyncio.run(main())
