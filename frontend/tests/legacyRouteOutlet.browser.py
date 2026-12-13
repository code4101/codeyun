"""Run with uv run python frontend/tests/legacyRouteOutlet.browser.py [base URL]."""

import asyncio
import base64
import json
import os
import re
import sys
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
DECISION = 'plugins.project-graph'
GRAPH_PATH = '/notes/project-graph'
REACT_PATH = '/tools/password-generator'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)(?:[-./])')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
USER = {'id': 707, 'username': 'fixture', 'nickname': '测试账号', 'is_superuser': False}
TOKEN = 'fixture.' + base64.urlsafe_b64encode(b'{"sub":"707","scope":"user-session"}').decode().rstrip('=') + '.fixture'


async def attach(page, context):
    await page.add_init_script(f'localStorage.setItem("token", {json.dumps(TOKEN)})')
    await page.route(API, lambda route: route.fulfill(json={}))
    await page.route(BASE + '/api/access/context', lambda route: route.fulfill(json=context))
    await page.route(BASE + '/api/auth/me', lambda route: route.fulfill(json=USER))
    await page.route(BASE + '/api/project-graph/files', lambda route: route.fulfill(json={'entries': []}))
    await page.route_web_socket('**/api/**', lambda _: None)


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    context['flat_items'][DECISION].update(effective_value=True, visible=True)
    context['flat_items']['note-tools'].update(effective_value=True, visible=True)
    context['subject'].update(kind='user', is_authenticated=True, user_id=USER['id'])
    context['flat_items']['tools.password-generator'].update(effective_value=True, visible=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1440, 'height': 900})
            requests, runtime_requests, errors = [], [], []
            page.on('request', lambda request: requests.append(request.url)
                    if 'GraphWorkspace' in request.url and request.resource_type == 'script' else None)
            page.on('request', lambda request: runtime_requests.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            page.on('pageerror', lambda error: errors.append(str(error)))
            await attach(page, context)

            await page.goto(BASE + '/contact-author?keep=1#start', wait_until='domcontentloaded')
            shell = page.locator('#app > .common-layout')
            await expect(shell).to_be_visible(timeout=30000)
            dialog = page.get_by_role('dialog', name='联系作者')
            await expect(dialog).to_be_visible()
            await expect(page).to_have_url(BASE + '/?keep=1#start')
            await page.keyboard.press('Escape')
            await expect(dialog).to_be_hidden()
            assert not requests, requests
            await shell.evaluate('element => { window.testShell = element }')

            group = page.locator('.main-aside [data-personal-nav-key="node:tools"] button')
            if await group.get_attribute('aria-expanded') == 'false':
                await group.click()
            await page.locator(f'.main-aside [data-personal-nav-key="path:{REACT_PATH}"] a').click()
            await expect(shell.get_by_role('heading', name='随机密码生成')).to_be_visible(timeout=30000)
            await expect(page).to_have_url(BASE + REACT_PATH)
            assert not runtime_requests, runtime_requests
            assert await shell.evaluate('element => element === window.testShell')

            graph_group = page.locator('.main-aside [data-personal-nav-key="node:note-tools"] button').first
            if await graph_group.get_attribute('aria-expanded') == 'false':
                await graph_group.click()
            await page.locator(f'.main-aside [data-personal-nav-key="path:{GRAPH_PATH}"] a').click()
            heading = shell.get_by_role('heading', name='从一张图开始', exact=True)
            await expect(heading).to_be_visible(timeout=30000)
            await expect(page).to_have_url(BASE + GRAPH_PATH)
            assert len(requests) == 1, requests
            assert await shell.evaluate('element => element === window.testShell')

            await page.go_back()
            await expect(page).to_have_url(BASE + REACT_PATH)
            await expect(heading).to_have_count(0)
            await page.go_back()
            await expect(page).to_have_url(BASE + '/?keep=1#start')
            await expect(heading).to_have_count(0)
            assert await shell.evaluate('element => element === window.testShell')
            await page.go_forward()
            await expect(page).to_have_url(BASE + REACT_PATH)
            await page.go_forward()
            await expect(heading).to_be_visible(timeout=30000)
            assert requests and not errors, (requests, errors)
            assert not any('startMainApp' in url or 'mountLegacyApp' in url for url in runtime_requests)

            alias = await browser.new_page()
            alias_runtime = []
            alias.on('request', lambda request: alias_runtime.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            context['flat_items']['tools.units'].update(effective_value=True, visible=True)
            await attach(alias, context)
            await alias.goto(BASE + '/standalone/tools/length-scale?keep=1&keep=2&show#unit', wait_until='commit')
            await expect(alias.get_by_role('heading', name='单位比喻')).to_be_visible(timeout=30000)
            await expect(alias).to_have_url(BASE + '/tools/units?keep=1&keep=2&show&ui=1#unit')
            assert not alias_runtime, alias_runtime

            # A denied feature must leave the menu even if a stale context still marks it visible.
            context['flat_items'][DECISION].update(effective_value=False, visible=True)
            denied = await browser.new_page()
            await attach(denied, context)
            denied_requests = []
            denied.on('request', lambda request: denied_requests.append(request.url) if 'GraphWorkspace' in request.url else None)
            await denied.goto(BASE + GRAPH_PATH, wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            note_group = denied.locator('.main-aside [data-personal-nav-key="node:note-tools"] button').first
            if await note_group.count() and await note_group.get_attribute('aria-expanded') == 'false':
                await note_group.click()
            assert await denied.locator(f'.main-aside [data-personal-nav-key="path:{GRAPH_PATH}"]').count() == 0
            assert not denied_requests and denied.url == BASE + GRAPH_PATH, denied_requests

            context['flat_items'][DECISION].update(effective_value=True, visible=True)
            broken = await browser.new_page()
            await attach(broken, context)
            attempts = []

            async def block_outlet(route):
                attempts.append(route.request.url)
                await route.abort()

            await broken.route('**/GraphWorkspace*', block_outlet)
            try:
                await broken.goto(BASE + GRAPH_PATH + '?keep=1#palette', wait_until='commit')
            except PlaywrightError as error:
                if 'ERR_ABORTED' not in str(error):
                    raise
            await expect(broken.get_by_role('button', name='重试')).to_be_visible(timeout=30000)
            assert attempts
            assert 'keep=1' in broken.url and broken.url.endswith('#palette'), broken.url
            print(f'{BASE} React 首屏和站内切换无 Vue 请求，共享路由、权限门和资源重试通过')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
