"""Run with uv run python frontend/tests/latexArchive.browser.py [base URL]. All archive data is synthetic."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/about-author/latex'
API = '/api/admin/author-resume/latex'
TOKEN = 'latex-archive-fixture'
TEX = r'\textbf{<img src=x>} \% % comment'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        anonymous = json.load(response)
    anonymous['flat_items']['author-contact.latex'].update(effective_value=True, visible=True)
    anonymous['flat_items']['author-contact'].update(effective_value=True, visible=True)
    versions = [
        {'id': '2015', 'title': '2015 版', 'pages': [1, 2], 'sourceName': 'fixture.tex'},
        {'id': '2017', 'title': '2017 版', 'pages': [1], 'sourceName': None},
    ]
    previous_started = asyncio.Event()
    release_previous = asyncio.Event()

    def register_api(page, role, archive_calls):
        async def api(route):
            url = urlsplit(route.request.url)
            path = url.path
            admin = role == 'admin'
            subject = {**anonymous['subject'], 'kind': 'user', 'is_authenticated': True,
                       'is_superuser': admin, 'user_id': 17}
            context = anonymous if role == 'guest' else {**anonymous, 'subject': subject}
            if path == '/api/access/context':
                return await route.fulfill(json=context)
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'archive-test', 'nickname': '档案测试', 'is_superuser': admin})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if path == '/api/admin/author-resume':
                assert admin
                return await route.fulfill(json={'thoughts': [], 'experiences': [{
                    'id': 'archive-fixture', 'title': '历史记录', 'startDate': '2017', 'endDate': '2017',
                    'paragraphs': [f'![历史页]({API}/2017/pages/1)'],
                }]})
            if path.startswith(API):
                archive_calls.append(path + ('?' + url.query if url.query else ''))
                if not admin:
                    return await route.fulfill(status=403, json={})
                assert route.request.headers.get('authorization') == f'Bearer {TOKEN}'
                if path == API:
                    return await route.fulfill(json=versions)
                if path.endswith('/source'):
                    return await route.fulfill(content_type='text/plain; charset=utf-8', body=TEX)
                if path.endswith('/2015/pages/2'):
                    previous_started.set()
                    await release_previous.wait()
                width = 2 if url.query == 'size=preview' else 4
                image = f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="4"><rect width="100%" height="100%" fill="navy"/></svg>'
                try:
                    return await route.fulfill(content_type='image/svg+xml', body=image)
                except PlaywrightError:
                    if path.endswith('/2015/pages/2') and release_previous.is_set():
                        return
                    raise
            await route.fulfill(status=404, json={})

        return page.route(BASE + '/api/**', api)

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
            await page.add_init_script('''window.revokedImages = [];
                const revoke = URL.revokeObjectURL.bind(URL);
                URL.revokeObjectURL = url => { window.revokedImages.push(url); revoke(url); };''')
            await page.route_web_socket('**/api/access/context/events', lambda _: None)
            calls, legacy_assets = [], []
            page.on('request', lambda request: legacy_assets.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            await register_api(page, 'admin', calls)
            await page.goto(BASE + PATH, wait_until='commit')
            await expect(page.get_by_role('heading', name='LaTeX 简历')).to_be_visible(timeout=30000)
            preview = page.get_by_role('button', name='查看第 1 页高清原图')
            await expect(preview).to_be_visible()
            await asyncio.wait_for(previous_started.wait(), timeout=8)
            assert not any(call.endswith('/source') or call.endswith('/pages/1') for call in calls)

            await page.get_by_role('button', name='查看源码').click()
            source = page.locator('pre[aria-label="LaTeX 源码"]')
            await expect(source).to_have_text(TEX)
            assert await source.locator('img').count() == 0
            assert r'\%' in await source.locator('.command').all_text_contents()

            preview_url = await preview.get_by_role('img').get_attribute('src')
            await preview.click()
            modal = page.get_by_role('dialog', name='高清原图')
            await expect(modal).to_be_visible()
            image = modal.get_by_role('img')
            await expect(image).not_to_have_attribute('src', preview_url)
            original_url = await image.get_attribute('src')
            assert await image.evaluate('image => image.naturalWidth') == 4
            await page.keyboard.press('Escape')
            await expect(modal).to_have_count(0)
            await expect(preview).to_be_focused()
            assert await page.evaluate('url => window.revokedImages.includes(url)', original_url)

            await page.get_by_role('button', name='2017 版').click()
            await expect(page.get_by_role('img', name='2017 版 · 第 1 页')).to_be_visible()
            release_previous.set()
            await expect(page.get_by_text('这版仅找到 PDF，暂无对应源码。')).to_be_visible()
            await expect(page.get_by_role('img', name=re.compile('2015 版'))).to_have_count(0)
            await expect(source).to_have_count(0)
            assert await page.evaluate('url => window.revokedImages.includes(url)', preview_url)
            assert not legacy_assets, legacy_assets

            for role in ('member', 'guest'):
                blocked = await browser.new_page()
                denied_calls = []
                if role == 'member':
                    await blocked.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
                    await blocked.route_web_socket('**/api/access/context/events', lambda _: None)
                await register_api(blocked, role, denied_calls)
                await blocked.goto(BASE + PATH, wait_until='commit')
                if role == 'member':
                    await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                    assert blocked.url == BASE + PATH
                else:
                    await expect(blocked.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                assert not denied_calls, denied_calls

            legacy = await browser.new_page(viewport={'width': 1280, 'height': 850})
            await legacy.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
            await legacy.route_web_socket('**/api/access/context/events', lambda _: None)
            await register_api(legacy, 'admin', [])
            await legacy.goto(BASE + '/about-author', wait_until='commit')
            await legacy.get_by_role('button', name='放大历史页').click(timeout=30000)
            shared_modal = legacy.get_by_role('dialog', name='高清原图')
            await expect(shared_modal).to_be_visible()
            await legacy.wait_for_function("document.querySelector('.original-dialog img').naturalWidth === 4")
            assert await shared_modal.evaluate('element => getComputedStyle(element).display') == 'grid'

            print(f'{BASE} LaTeX 档案版本、源码、高清图、资源释放、权限拦截和 Vue 隔离通过')
        finally:
            release_previous.set()
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
