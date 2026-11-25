"""Exercise the React catalog with synthetic data and the shipped calculator iframe."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = '/api/pokemon-tcg'
CATALOG = '/pokemon-tcg/catalog?ui=1'
DSP = '/dsp/calculator?ui=1'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
IMAGE = '<svg xmlns="http://www.w3.org/2000/svg" width="30" height="40"><rect width="30" height="40" fill="navy"/></svg>'


def card(number):
    return {'source_card_slug': f'demo-{number}', 'source_url': 'https://example.invalid/source',
            'display_title': f'Sample {number}', 'official_name': f'Sample {number}', 'official_id': f'DMO-{number}',
            'official_number': str(number), 'official_total': '35', 'set_slug': 'base-set', 'set_name': 'Base Set',
            'hp': '42', 'color': '{ G }', 'attacks_text': 'Sample attack', 'retreat_cost': 0,
            'local_image_path': f'images/card-{number}.svg',
            'zh': {'display_title': f'测试卡 {number} · 译文', 'official_name': f'测试卡 {number}', 'attacks_text': '招式译文'}}


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    slow_started, release_slow = asyncio.Event(), asyncio.Event()
    report = dict(progress={'status': 'ready', 'target_count': 35, 'done_count': 35}, type_counts={'{ G }': {'count': 35}})
    cards = [card(index) for index in range(1, 36)]

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            read = await browser.new_page()
            response = await read.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()
            await read.close()

            async def policy(page, allowed):
                items = dict(context['flat_items'])
                for key in ('pokemon-tcg.catalog', 'dsp.calculator'):
                    items[key] = {**items[key], 'effective_value': allowed, 'visible': allowed}
                await page.route_web_socket('**/api/access/context/events', lambda _: None)
                await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'flat_items': items}))
                await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={
                    'revision': context['navigation_revision'], 'user_id': None,
                }))

            await verify_catalog(browser, policy, cards, report, slow_started, release_slow)
            await verify_calculator_and_denial(browser, policy)
        finally:
            release_slow.set()
            await browser.close()
    print('catalog filters, pagination, stale requests, resizing, calculator and permission checks passed')


async def verify_catalog(browser, policy, cards, report, slow_started, release_slow):
    page = await browser.new_page(viewport={'width': 1280, 'height': 850})
    await policy(page, True)
    await page.add_init_script("localStorage.setItem('pokemon-tcg:catalog-card-pane-height', '320')")
    assets, aborted, query_log = [], [], []
    page.on('request', lambda request: assets.append(request.url))
    page.on('requestfailed', lambda request: aborted.append(request.url))

    async def serve(route):
        url = urlsplit(route.request.url)
        if url.path == API + '/meta':
            return await route.fulfill(json=report)
        if url.path.startswith(API + '/images/'):
            return await route.fulfill(content_type='image/svg+xml', body=IMAGE)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        query_log.append(query)
        page_size = int(query['page_size'])
        page_index = int(query['page'])
        matches = cards
        if query.get('q') == '慢请求':
            slow_started.set()
            await release_slow.wait()
            matches = [cards[1]]
        elif query.get('q') == '失败':
            await route.fulfill(status=503, json={'detail': 'fixture unavailable'})
            return
        elif query.get('q') == '新结果':
            matches = [cards[-1]]
        if query.get('set') == 'jungle' or query.get('type') == 'none':
            matches = []
        start = (page_index - 1) * page_size
        try:
            return await route.fulfill(json={'items': matches[start:start + page_size], 'total': len(matches),
                                             'page': page_index, 'page_size': page_size})
        except Error:
            if query.get('q') != '慢请求':
                raise

    await page.route(BASE + API + '/**', serve)
    await page.goto(BASE + CATALOG, wait_until='commit')
    await expect(page.get_by_role('heading', name='宝可梦 TCG 旧卡图鉴')).to_be_visible(timeout=25000)
    wall = page.get_by_role('region', name='卡墙')
    details = page.get_by_role('complementary', name='卡牌详情')
    await expect(wall.get_by_role('button')).to_have_count(35)
    await expect(details.get_by_role('heading')).to_have_text('测试卡 1 · 译文')
    assert await wall.evaluate('''el => Math.abs(el.scrollHeight - el.firstElementChild.scrollHeight - el.clientHeight * .2) <= 2''')
    await wall.get_by_role('button', name=re.compile(r'DMO-2$')).click()
    await expect(details.get_by_role('heading')).to_have_text('测试卡 2 · 译文')
    await expect(details.get_by_text('— / — / 0')).to_be_visible()
    await expect(page.get_by_role('option', name='草 35')).to_have_count(1)

    await page.get_by_role('combobox', name='每页条数').select_option('30')
    await page.get_by_role('button', name='下一页').click()
    await expect(wall.get_by_role('button')).to_have_count(5)
    await expect(details.get_by_role('heading')).to_have_text('测试卡 31 · 译文')
    await page.get_by_role('combobox', name='卡包', exact=True).select_option('jungle')
    await expect(wall.get_by_text('没有匹配的卡牌')).to_be_visible()
    assert query_log[-1]['page'] == '1'
    await page.get_by_role('combobox', name='卡包', exact=True).select_option('')
    await page.get_by_role('combobox', name='属性', exact=True).select_option('none')
    await expect(wall.get_by_text('没有匹配的卡牌')).to_be_visible()
    assert query_log[-1]['type'] == 'none'
    await page.get_by_role('combobox', name='属性', exact=True).select_option('{ G }')

    search = page.get_by_role('searchbox')
    await search.fill('慢请求')
    await asyncio.wait_for(slow_started.wait(), timeout=8)
    await search.fill('新结果')
    await expect(details.get_by_role('heading')).to_have_text('测试卡 35 · 译文')
    release_slow.set()
    await expect(wall.get_by_role('button')).to_have_count(1)
    assert any('cards' in url and 'q=' in url for url in aborted)
    assert await wall.evaluate('el => el.scrollHeight === el.clientHeight')

    await search.fill('失败')
    await expect(wall.get_by_role('alert')).to_be_visible()
    attempts = len(query_log)
    await wall.get_by_role('button', name='重试').click()
    await expect(wall.get_by_role('alert')).to_be_visible()
    assert len(query_log) == attempts + 1
    await search.fill('新结果')
    await expect(details.get_by_role('heading')).to_have_text('测试卡 35 · 译文')

    separator = page.get_by_role('separator', name='卡墙高度')
    await expect(separator).to_have_attribute('aria-valuenow', '320')
    await separator.press('ArrowDown')
    await expect(separator).to_have_attribute('aria-valuenow', '336')
    assert await page.evaluate("localStorage.getItem('pokemon-tcg:catalog-card-pane-height')") == '336'
    await page.set_viewport_size({'width': 390, 'height': 820})
    assert await page.locator('.pokemon-tcg-page').evaluate('el => el.scrollWidth <= el.clientWidth')
    assert not any(LEGACY.search(url) for url in assets)
    await page.close()


async def verify_calculator_and_denial(browser, policy):
    page = await browser.new_page(viewport={'width': 1280, 'height': 850})
    await policy(page, True)
    urls = []
    page.on('request', lambda request: urls.append(request.url))
    await page.goto(BASE + DSP, wait_until='commit')
    frame = page.locator('iframe[title="戴森球计划量化计算器"]')
    await expect(frame).to_be_visible(timeout=25000)
    await expect(frame.content_frame.locator('#root').locator('button').first).to_be_visible(timeout=25000)
    assert await frame.evaluate('el => Math.abs(el.getBoundingClientRect().height - el.parentElement.clientHeight) <= 1')
    assert not any(LEGACY.search(url) for url in urls)
    await page.close()

    for path in (CATALOG, DSP):
        blocked = await browser.new_page()
        await policy(blocked, False)
        requests = []
        blocked.on('request', lambda request: requests.append(request.url))
        await blocked.goto(BASE + path, wait_until='commit')
        await expect(blocked.locator('[data-page-access="denied"]')).to_be_visible(timeout=25000)
        assert not any(API in url or '/dsp-calc/' in url for url in requests), requests
        await blocked.close()


if __name__ == '__main__':
    asyncio.run(main())
