"""Run with uv run python frontend/tests/globe.browser.py [base URL]."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
MAP_STYLE = 'https://tiles.openfreemap.org/styles/liberty'


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True, args=['--enable-unsafe-swiftshader'])
        try:
            page = await browser.new_page(viewport={'width': 1250, 'height': 900})
            requests, errors, workers = [], [], []
            page.on('request', lambda request: requests.append(request.url))
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('worker', lambda worker: workers.append(worker.url))
            cors = {'Access-Control-Allow-Origin': '*'}
            await page.route(MAP_STYLE, lambda route: route.fulfill(headers=cors, json={
                'version': 8, 'sources': {}, 'layers': [{'id': 'ocean', 'type': 'background', 'paint': {'background-color': '#dcecf7'}}],
            }))
            await page.route('https://flagcdn.com/**', lambda route: route.fulfill(status=404))
            await page.route('https://geo.datav.aliyun.com/**', lambda route: route.fulfill(headers=cors, json={'type': 'FeatureCollection', 'features': []}))

            async def encyclopedia(route):
                title = parse_qs(urlsplit(route.request.url).query)['titles'][0]
                await route.fulfill(headers=cors, json={'query': {'pages': [{'extract': f'{title}测试简介'}]}})

            await page.route('https://zh.wikipedia.org/w/api.php?*', encyclopedia)
            await page.goto(BASE + '/tools/world-clock?ui=1#map', wait_until='commit')
            await expect(page).to_have_url(re.compile(r'/tools/globe\?ui=1#map$'), timeout=30000)
            await expect(page.get_by_role('heading', name='时区时间')).to_be_visible()
            await expect(page.locator('.timeline-chart')).to_contain_text('北京')
            frame = page.get_by_role('region', name='交互式世界地图')
            await expect(frame.locator('canvas.maplibregl-canvas')).to_be_visible(timeout=30000)
            await expect(frame.get_by_role('status')).to_have_count(0, timeout=30000)
            assert MAP_STYLE in requests

            await frame.click(button='right', position={'x': 50, 'y': 65})
            menu = page.get_by_role('dialog', name='地图显示')
            await expect(menu.get_by_role('checkbox', name='道路与标注')).to_be_visible()
            await menu.get_by_role('checkbox', name='道路与标注').check()
            await menu.get_by_role('checkbox', name='道路与标注').press('Escape')
            await expect(menu).to_have_count(0)

            await frame.get_by_role('button', name='平面', exact=True).click()
            flat = frame.locator('.equal-earth svg')
            await expect(flat).to_be_visible()
            await expect(frame.locator('canvas.maplibregl-canvas')).to_be_hidden()
            france = flat.get_by_role('button', name='查看法国介绍', exact=True)
            await france.press('Enter')
            await expect(page.get_by_role('heading', name='法国', exact=True)).to_be_visible()
            await expect(page.get_by_text('法国测试简介', exact=True)).to_be_visible()
            await expect(france).to_have_attribute('aria-pressed', 'true')
            china = flat.get_by_role('button', name='查看中国介绍', exact=True)
            await china.press('Enter')
            await expect(page.get_by_role('heading', name='中国', exact=True)).to_be_visible()
            china_label = flat.locator('g.labels text').filter(has_text=re.compile('^中国$'))
            await expect(china_label).to_be_visible()
            bounds = await china_label.bounding_box()
            await page.mouse.move(bounds['x'] + bounds['width'] * .5, bounds['y'] + bounds['height'] * .5)
            await page.mouse.wheel(0, -1600)
            group = flat.locator('g[transform]').first
            await expect(group).not_to_have_attribute('transform', 'translate(0,0) scale(1)')
            await page.wait_for_function("document.querySelector('.equal-earth .admin-region') !== null", timeout=18000)
            assert any('adminRegions.worker' in url for url in workers), workers
            await flat.locator('.admin-region').first.press('Enter')
            await expect(page.locator('.region-info h2')).to_be_visible()
            await flat.press('Home')
            await expect(group).to_have_attribute('transform', 'translate(0,0) scale(1)')

            await frame.get_by_role('button', name='地球', exact=True).click()
            await expect(frame.locator('canvas.maplibregl-canvas')).to_be_visible()
            await expect(page.locator('.region-info h2')).to_be_visible()
            assert requests.count(MAP_STYLE) == 1, requests.count(MAP_STYLE)
            assert await page.evaluate("JSON.parse(localStorage.getItem('codeyun.globe.display.v1')).roads")
            await page.set_viewport_size({'width': 390, 'height': 820})
            assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert not errors and not any(LEGACY.search(url) for url in requests), (errors, [url for url in requests if LEGACY.search(url)])

            denied = await browser.new_page()
            api_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
            policy = await denied.request.get(api_base + '/api/access/context')
            assert policy.ok
            access = await policy.json()
            access['flat_items']['tools.globe'].update({'effective_value': False, 'visible': False})
            blocked_assets = []
            denied.on('request', lambda request: blocked_assets.append(request.url) if 'tiles.openfreemap.org' in request.url or 'GlobeSurface' in request.url else None)
            await denied.route_web_socket('**/api/access/context/events', lambda _: None)
            await denied.route('**/api/access/context', lambda route: route.fulfill(json=access))
            await denied.route('**/api/access/context/revision', lambda route: route.fulfill(json={
                'revision': access['navigation_revision'], 'user_id': None,
            }))
            await denied.goto(BASE + '/tools/globe', wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not blocked_assets, blocked_assets
        finally:
            await browser.close()
    print('globe alias, clock, both projections, menu, worker subdivision and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
