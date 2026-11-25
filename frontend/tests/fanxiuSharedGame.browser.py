"""Verify the shared game UI with intercepted requests and a synthetic frame."""

import asyncio
import re
import sys
from urllib.parse import urlsplit
from uuid import UUID

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/shared-game'
KEY = 'fanxiu-shared-game'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
FRAME = '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="320"><rect width="480" height="320" fill="#234"/></svg>'


class Responses:
    def __init__(self, allowed):
        self.allowed = allowed
        self.view = True
        self.busy = False
        self.control = True
        self.calls = []
        self.inputs = []
        self.unexpected = []
        self.legacy = []
        self.user = {'id': 52, 'username': 'game-sharing-fixture', 'is_superuser': False, 'is_active': True}

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'shared-game-ui-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)
        page.on('request', self.track_legacy)

    def track_legacy(self, request):
        path = urlsplit(request.url).path
        if LEGACY.search(path):
            self.legacy.append(path)

    async def respond(self, route):
        method = route.request.method
        path = urlsplit(route.request.url).path
        if path == '/api/auth/me':
            return await route.fulfill(json=self.user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': self.user['id']})
        if path == '/api/access/context':
            subject = {'kind': 'user', 'is_authenticated': True, 'is_superuser': False,
                       'user_id': self.user['id'], 'username': self.user['username']}
            return await route.fulfill(json={'registry_version': 2, 'navigation_revision': 'fixture', 'subject': subject,
                                             'items': [], 'overrides': {}, 'effective_keys': [KEY] if self.allowed else [],
                                             'flat_items': {KEY: {'effective_value': self.allowed, 'visible': self.allowed}}})
        self.calls.append((method, path))
        if method == 'GET' and path == '/api' + PATH + '/status':
            if not self.view:
                return await route.fulfill(status=403, json={'detail': '观看权限已撤回'})
            return await route.fulfill(json={'view': True, 'control': self.control, 'busy': self.busy, 'message': '样本状态'})
        if method == 'GET' and path == '/api' + PATH + '/frame':
            return await route.fulfill(content_type='image/svg+xml', body=FRAME)
        if method == 'POST' and path == '/api' + PATH + '/input':
            self.inputs.append(route.request.post_data_json)
            return await route.fulfill(json={'status': 'ok'})
        self.unexpected.append((method, path))
        await route.abort()


async def main():
    expect.set_options(timeout=12000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            denied = await browser.new_page()
            no_access = Responses(allowed=False)
            await no_access.attach(denied)
            await denied.goto(BASE + PATH)
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert not no_access.calls and not no_access.legacy
            await denied.close()

            page = await browser.new_page()
            game = Responses(allowed=True)
            await game.attach(page)
            await page.goto(BASE + PATH)
            image = page.get_by_role('img', name='当前游戏画面')
            control = page.get_by_role('checkbox', name='手动操作（点击、拖拽）')
            await expect(image).to_be_visible()
            await image.evaluate('element => element.decode()')
            await image.click()
            assert not game.inputs
            await control.check()
            await image.click()
            await expect(page.get_by_role('status').get_by_text('操作已执行')).to_be_visible()
            click, = game.inputs
            assert (click['width'], click['height']) == (480, 320) and 'end_x' not in click
            UUID(click['request_id'])

            box = await image.bounding_box()
            assert box
            x, y = box['x'] + box['width'] / 3, box['y'] + box['height'] / 3
            await page.mouse.move(x, y)
            await page.mouse.down()
            await page.mouse.move(x + 50, y + 22)
            await page.mouse.up()
            async with asyncio.timeout(5):
                while len(game.inputs) < 2:
                    await asyncio.sleep(.03)
            drag = game.inputs[1]
            assert drag['x'] < drag['end_x'] < 1 and drag['y'] < drag['end_y'] < 1
            assert UUID(drag['request_id']) != UUID(click['request_id'])

            await page.mouse.move(x, y)
            await page.mouse.down()
            game.busy = True
            await expect(control).to_be_disabled()
            await expect(control).not_to_be_checked()
            await page.mouse.up()
            assert len(game.inputs) == 2

            game.busy = False
            game.control = False
            await expect(control).to_have_count(0)
            await image.click()
            assert len(game.inputs) == 2

            game.view = False
            await expect(page.get_by_text('观看权限已撤回')).to_be_visible()
            await expect(image).to_have_count(0)
            assert not game.unexpected and not game.legacy
        finally:
            await browser.close()
    print('Shared game access, frame revocation, click and drag passed with intercepted requests')


if __name__ == '__main__':
    asyncio.run(main())
