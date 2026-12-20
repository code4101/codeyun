"""Exercise the React temperatures panel using only synthetic host data."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
ENDPOINT = '/api/hardware-temperatures'
API = re.compile(r'^https?://[^/]+/api(?:/|$)')


class Fixture:
    def __init__(self, context, *, allowed=True):
        self.context = context
        self.allowed = allowed
        self.reads = 0
        self.elevations = 0
        self.read_status = 200
        self.elevated = False
        self.read_started = asyncio.Event()
        self.read_gate = asyncio.Event()
        self.read_gate.set()

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'hardware-temperature-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket('**/api/**', lambda _: None)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        user = {'id': 7, 'username': 'temperature-fixture', 'is_superuser': False}
        if path == '/api/access/context':
            flat = dict(self.context['flat_items'])
            for key in ('cluster-tools', 'cluster.tasks'):
                flat[key] = {**flat[key], 'effective_value': self.allowed, 'visible': self.allowed}
            subject = {**self.context['subject'], 'kind': 'user', 'is_authenticated': True, 'user_id': 7}
            return await route.fulfill(json={**self.context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': self.context['navigation_revision'], 'user_id': 7})
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/devices/':
            return await route.fulfill(json=[
                {'id': 'remote', 'device_id': 'remote', 'alias': '模拟远程设备', 'mode': 'remote'},
                {'id': 'local', 'device_id': 'local', 'alias': '模拟本机设备', 'mode': 'local'},
            ])
        if path == ENDPOINT:
            assert request.method == 'GET' and request.headers['authorization'] == 'Bearer hardware-temperature-fixture'
            self.reads += 1
            if not self.read_gate.is_set():
                self.read_started.set()
            await self.read_gate.wait()
            if self.read_status != 200:
                return await route.fulfill(status=self.read_status, json={'detail': '模拟温度接口错误'})
            try:
                await route.fulfill(json={
                    'status': 'ok' if self.elevated else 'partial', 'source': 'CodeYun', 'elevated': self.elevated,
                    'observed_at': '2026-11-25T06:00:00Z', 'message': '模拟部分读数',
                    'devices': [{'id': 'cpu', 'name': '模拟处理器', 'kind': 'cpu', 'temperature': 44.5,
                                 'drive_letters': [], 'sensors': []}],
                })
            except Error:
                if not request.failure:
                    raise
            return
        if path == ENDPOINT + '/elevate':
            assert request.method == 'POST' and request.headers['authorization'] == 'Bearer hardware-temperature-fixture'
            self.elevations += 1
            return await route.fulfill(json={'status': 'started', 'message': '请在 Windows 提示中允许运行'})
        return await route.fulfill(json={'items': [], 'samples': [], 'latest': None})


async def verify_panel(browser, context):
    page = await browser.new_page()
    fixture = Fixture(context)
    await fixture.attach(page)
    await page.goto(BASE + '/cluster/runtime?entry_id=remote', wait_until='domcontentloaded')
    remote = page.get_by_role('tab', name=re.compile('模拟远程设备'))
    local = page.get_by_role('tab', name=re.compile('模拟本机设备'))
    panel = page.locator('#hardware-temperature')
    await expect(remote).to_have_attribute('aria-selected', 'true')
    assert fixture.reads == fixture.elevations == 0
    await expect(panel).to_have_count(0)

    await local.click()
    await expect(panel.get_by_text('44.5°C')).to_be_visible()
    await expect(panel.locator('time')).to_have_attribute('datetime', '2026-11-25T06:00:00.000Z')
    fixture.read_status = 503
    await panel.get_by_role('button', name='查看状态说明').hover()
    await expect(panel.get_by_role('tooltip')).to_contain_text('温度接口暂时无法连接，保留最后一次读数')
    await expect(panel.get_by_text('44.5°C')).to_be_visible()
    assert fixture.elevations == 0

    fixture.read_status = 200
    elevate = panel.get_by_role('button', name='读取完整温度')
    await elevate.click()
    await expect(panel.get_by_role('status', name='')).to_contain_text('请在 Windows 提示中允许运行')
    await expect(panel.get_by_role('button', name='正在请求完整温度…')).to_be_disabled()
    fixture.elevated = True
    await expect(panel.get_by_text('实时', exact=True)).to_be_visible()
    await expect(elevate).to_have_count(0)
    assert fixture.elevations == 1

    fixture.read_status = 403
    await expect(panel.get_by_text('没有读取本机温度的权限')).to_be_visible()
    await expect(panel.get_by_text('44.5°C')).to_have_count(0)
    fixture.read_status = 200
    fixture.read_gate.clear()
    try:
        await asyncio.wait_for(fixture.read_started.wait(), 10)
        reads = fixture.reads
        await page.wait_for_timeout(2150)
        assert fixture.reads == reads, 'polls must not overlap while a read is pending'
        async with page.expect_event('requestfailed', predicate=lambda request: urlsplit(request.url).path == ENDPOINT):
            await remote.click()
        await expect(panel).to_have_count(0)
        assert fixture.reads == reads
    finally:
        fixture.read_gate.set()
        await page.close()


async def main():
    fixtures = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            fixture_page = await browser.new_page()
            response = await fixture_page.request.get(fixtures + '/api/access/context')
            assert response.ok
            context = await response.json()
            await fixture_page.close()
            await verify_panel(browser, context)
            alias = await browser.new_page()
            fixture = Fixture(context)
            await fixture.attach(alias)
            await alias.goto(BASE + '/tools/hardware-temperature', wait_until='domcontentloaded')
            await expect(alias).to_have_url(re.compile(r'/cluster/runtime#hardware-temperature$'))
            await expect(alias.locator('#hardware-temperature').get_by_text('44.5°C')).to_be_visible()
            assert fixture.elevations == 0
            await alias.close()
            denied = await browser.new_page()
            fixture = Fixture(context, allowed=False)
            await fixture.attach(denied)
            await denied.goto(BASE + '/cluster/runtime?entry_id=local', wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert fixture.reads == fixture.elevations == 0
        finally:
            await browser.close()
    print('Hardware temperatures: local-only polling, stale reads, elevation prompt, cancellation and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
