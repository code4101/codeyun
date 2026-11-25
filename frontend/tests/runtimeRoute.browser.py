"""Exercise runtime navigation and the operation boundary with a mock fleet."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect

BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
OPERATIONS = re.compile(r'/mountRuntimeOperations(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')


def device(entry):
    return {'id': entry, 'device_id': f'host-{entry}', 'name': f'测试设备 {entry}', 'mode': 'remote'}


def snapshot(entry):
    item = {
        'id': f'command:{entry}', 'key': entry, 'kind': 'service', 'source': 'command',
        'title': f'测试服务 {entry}', 'command': 'fixture-command', 'active': True,
        'status': {'running': True}, 'raw': {}, 'actions': ['stop', 'logs'],
    }
    return {
        'device_id': f'host-{entry}', 'device': {}, 'items': [item], 'groups': [], 'runner_running': True,
        'next_wake_at': None, 'queue': {'running': None, 'pending': [{'id': 'queued', 'name': f'测试队列 {entry}'}], 'recent': []},
    }


class Fleet:
    def __init__(self, context, *, allowed=True):
        self.context = context
        self.allowed = allowed
        self.requests = []
        self.operations = []
        self.mutations = []
        self.delayed_entry = ''
        self.status_started = asyncio.Event()
        self.resume_status = asyncio.Event()

    async def install(self, page):
        await page.add_init_script("localStorage.setItem('token', 'runtime-route-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket('**/api/**', lambda _: None)
        page.on('request', lambda request: self.operations.append(request.url) if OPERATIONS.search(request.url) else None)

    async def respond(self, route):
        path = urlsplit(route.request.url).path
        if path == '/api/access/context':
            flat = dict(self.context['flat_items'])
            for key in ('cluster-tools', 'cluster.tasks'):
                flat[key] = {**flat[key], 'effective_value': self.allowed, 'visible': self.allowed}
            subject = {**self.context['subject'], 'kind': 'user', 'is_authenticated': True, 'user_id': 7}
            return await route.fulfill(json={**self.context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': self.context['navigation_revision'], 'user_id': 7})
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 7, 'username': 'runtime-fixture', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        self.requests.append(path)
        if path == '/api/devices/':
            return await route.fulfill(json=[device('alpha'), device('beta')])
        if path.endswith('/runtime/status'):
            entry = path.split('/')[3]
            if entry != self.delayed_entry:
                return await route.fulfill(json=snapshot(entry))
            self.status_started.set()
            await self.resume_status.wait()
            try:
                return await route.fulfill(json=snapshot(entry))
            except Error:
                if not route.request.failure:
                    raise
                return
        if path.endswith('/runtime/system-metrics'):
            return await route.fulfill(json={'samples': [], 'latest': None})
        if path == '/api/device-entries/alpha/task/alpha/stop':
            assert route.request.method == 'POST'
            assert route.request.headers['authorization'] == 'Bearer runtime-route-fixture'
            self.mutations.append(path)
            return await route.fulfill(status=403, json={'detail': '模拟操作权限不足'})
        return await route.fulfill(status=404, json={'detail': '未模拟的接口'})


async def main():
    fixtures = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page()
            response = await page.request.get(fixtures + '/api/access/context')
            assert response.ok
            context = await response.json()
            fleet = Fleet(context)
            await fleet.install(page)
            await page.goto(BASE + '/cluster/runtime?device_id=host-beta&keep=1', wait_until='domcontentloaded')
            await expect(page.get_by_role('tab', name=re.compile('测试设备 beta'))).to_have_attribute('aria-selected', 'true')
            await expect(page.get_by_role('link', name='测试服务 beta')).to_be_visible()
            await expect(page.get_by_text('测试队列 beta')).to_be_visible()
            assert not fleet.operations
            assert not fleet.mutations

            alpha = page.get_by_role('tab', name=re.compile('测试设备 alpha'))
            beta = page.get_by_role('tab', name=re.compile('测试设备 beta'))
            fleet.delayed_entry = 'alpha'
            try:
                await alpha.click()
                await asyncio.wait_for(fleet.status_started.wait(), 10)
                async with page.expect_event('requestfailed', predicate=lambda request: '/alpha/runtime/status' in request.url):
                    await beta.click()
                await expect(page.get_by_role('link', name='测试服务 beta')).to_be_visible()
            finally:
                fleet.delayed_entry = ''
                fleet.resume_status.set()

            await alpha.click()
            await expect(page.get_by_role('link', name='测试服务 alpha')).to_be_visible()
            await expect(page.get_by_role('link', name='测试服务 beta')).to_have_count(0)
            await expect(page).to_have_url(re.compile('keep=1&entry_id=alpha$'))
            await page.get_by_role('button', name='管理设备与任务').click()
            await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 alpha')).to_be_visible()
            assert fleet.operations
            assert not fleet.mutations
            await page.get_by_title('点击停止').click()
            await expect(page.get_by_text('模拟操作权限不足')).to_be_visible()
            assert len(fleet.mutations) == 1
            await page.get_by_role('button', name='返回运行概览').click()
            await page.go_back()
            await expect(page.get_by_role('link', name='测试服务 beta')).to_be_visible()

            denied = await browser.new_page()
            restricted = Fleet(context, allowed=False)
            await restricted.install(denied)
            await denied.goto(BASE + '/cluster/runtime?entry_id=alpha', wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert not restricted.requests
            assert not restricted.operations
        finally:
            await browser.close()
    print('React runtime: device links, independent status/queue, lazy operations, backend denial and protected route passed')


if __name__ == '__main__':
    asyncio.run(main())
