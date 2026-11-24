"""Run with uv run python frontend/tests/digitalFootprint.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/notes/digital-footprint?ui=1'
API = '/api/digital-footprint'
TOKEN = 'digital-footprint-fixture-only'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')

REPORT = {
    'seedIdentifiers': [{'id': 'sample', 'kind': '合成账号', 'value': '<img src=x> 合成标识', 'sensitivity': 'high', 'uniqueness': 'strong'}],
    'timelineNodes': [{'id': 'sample', 'stage': '合成履历', 'org': '合成机构', 'start': '2010-01', 'end': '', 'confidence': 'derived', 'basis': '合成依据'}],
    'collectionAdapters': [{'id': 'sample', 'name': '合成采集源', 'dimension': '合成维度', 'tool': '—', 'status': 'done', 'note': ''}],
    'findings': [{'id': 'sample', 'adapterId': 'sample', 'field': '合成字段', 'value': '合成结果', 'sourceUrl': 'javascript:alert(1)', 'sensitivity': 'low'}],
    'derivedBirthYear': {'from': 1990, 'to': 1992, 'basis': '合成推算'},
}


async def main():
    origin = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(origin + '/api/access/context', timeout=15) as response:
        context = json.load(response)

    async def intercept(page, *, auth=True, allowed=True):
        calls, legacy = [], []
        if auth:
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            path = urlsplit(route.request.url).path
            if path == '/api/access/context':
                subject = {**context['subject'], 'kind': 'user', 'user_id': 17, 'is_authenticated': True} if auth else context['subject']
                flat = dict(context['flat_items'])
                key = 'notes.digital-footprint'
                flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17 if auth else None})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'footprint-fixture', 'is_superuser': False})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if path != API:
                return await route.fulfill(status=404, json={})
            calls.append(path)
            if not (auth and allowed):
                return await route.fulfill(status=403, json={})
            assert route.request.headers.get('authorization') == f'Bearer {TOKEN}'
            if len(calls) == 1:
                return await route.fulfill(status=503, json={'detail': '合成读取错误'})
            return await route.fulfill(json=REPORT, headers={'Cache-Control': 'private, no-store'})

        await page.route(BASE + '/api/**', serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            member = await browser.new_page(viewport={'width': 390, 'height': 780})
            calls, legacy = await intercept(member)
            await member.goto(BASE + PAGE, wait_until='commit')
            await expect(member.get_by_role('heading', name='数字足迹自查')).to_be_visible(timeout=30000)
            await expect(member.get_by_role('alert')).to_have_text('合成读取错误')
            await member.get_by_role('button', name='重试').click()
            table = member.get_by_role('table', name='标识符入口')
            await expect(table.get_by_role('cell', name='<img src=x> 合成标识')).to_be_visible()
            await expect(table.locator('img')).to_have_count(0)
            await expect(member.get_by_text('合成机构')).to_be_visible()
            await expect(member.get_by_role('table', name='采集源')).to_contain_text('已完成')
            await expect(member.get_by_role('table', name='发现')).to_contain_text('合成结果')
            await expect(member.get_by_role('link', name='javascript:alert(1)')).to_have_count(0)
            assert await table.evaluate('(n) => n.closest("[tabindex]").scrollWidth - n.offsetWidth >= n.closest("[tabindex]").clientWidth * .2 - 1')
            assert calls == [API, API] and not legacy, (calls, legacy)

            for auth in (False, True):
                page = await browser.new_page()
                calls, legacy = await intercept(page, auth=auth, allowed=False)
                await page.goto(BASE + PAGE, wait_until='commit')
                if auth:
                    await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                else:
                    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                assert not calls and not legacy, (calls, legacy)
                await page.close()
        finally:
            await browser.close()
    print('digital footprint gate, report rendering, retry, and Vue isolation passed')


if __name__ == '__main__':
    asyncio.run(main())
