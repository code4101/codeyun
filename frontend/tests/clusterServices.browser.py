"""Verify the service console with synthetic accounts, devices, and tokens."""

import asyncio
import os
import re
import sys
from urllib.parse import unquote, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/services?ui=2&entry_id=remote&keep=1#fixture'
API = '/api/cluster/services'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
REMOTE_SECRET = 'fixture-secret-remote'


async def install_policy(page, context, role):
    allowed, admin = role != 'denied', role == 'admin'
    items = dict(context['flat_items'])
    for key, enabled in [('cluster-tools', True), ('cluster.services', allowed)]:
        items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
    user = {'id': 7, 'username': 'services-fixture', 'is_superuser': admin}
    subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': admin, 'user_id': 7}
    await page.add_init_script("localStorage.setItem('token','services-fixture');")
    await page.route_web_socket('**/api/access/context/events', lambda _: None)
    await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
    await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 7}))
    await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
    await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))


def ocr(entry, state='idle'):
    return {
        'key': 'ocr', 'device': f'{entry}-cpu', 'lang': 'ch', 'state': state,
        'loaded': state != 'cold', 'instance_count': int(state != 'cold'),
        'max_instances': 2, 'active_instance_count': 0, 'idle_timeout_seconds': 45,
        'idle_remaining_seconds': 17.1, 'call_count': 4, 'error_count': 0,
    }


def token(identity, **values):
    return {'id': identity, 'label': identity, 'masked_value': f'{identity}-•••', 'enabled': True, 'call_count': 0, **values}


class ServiceFixture:
    def __init__(self):
        self.requests = []
        self.tokens = {'remote': {'remote-original': token('remote-original')}, 'local': {}}
        self.hold_reveal = False
        self.reveal_started = asyncio.Event()
        self.reveal_release = asyncio.Event()
        self.reset_entries = set()

    async def attach(self, page):
        async def devices(route):
            self.requests.append(('GET', '/devices/'))
            await route.fulfill(json=[
                {'id': 'local', 'device_id': 'local-node', 'alias': '本机设备', 'device': {'type': 'LocalDevice'}},
                {'id': 'remote', 'device_id': 'remote-node', 'alias': '远程设备', 'server_url': 'https://fixture.invalid'},
            ])

        await page.route('**/api/devices/', devices)
        await page.route(re.compile(re.escape(BASE + API) + r'/.*'), self.respond)

    async def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        entry, _, path = url.path.removeprefix(API + '/').partition('/')
        method = request.method
        self.requests.append((method, f'/{entry}/{path}'))
        rows = self.tokens[entry]
        if not path:
            assert method == 'GET' and 'ocr' in url.query
            state = 'cold' if entry in self.reset_entries else 'idle'
            return await route.fulfill(json={'ok': True, 'services': [ocr(entry, state)]})
        if path == 'ocr/reset':
            assert method == 'POST'
            self.reset_entries.add(entry)
            return await route.fulfill(json={'ok': True, 'service': ocr(entry, 'cold')})
        if path == 'docs':
            return await route.fulfill(json={'ok': True, 'connections': [
                {'kind': 'local', 'url': 'http://127.0.0.1:8000/api/ocr'},
                {'kind': 'public', 'url': '', 'label': '公开'},
            ], 'examples': {'python': 'print("OCR")', 'curl': 'curl fixture.invalid', 'javascript': 'fetch("OCR")'}})
        if path == 'tokens' and method == 'GET':
            # An unexpected plaintext in a list payload must stay out of the UI.
            return await route.fulfill(json={'tokens': [{**row, 'plaintext_value': 'fixture-redacted'} for row in rows.values()]})
        if path == 'tokens' and method == 'POST':
            body = request.post_data_json
            assert body == {} or body.get('scopes') in [['mobile.sms:upload'], ['sealed-docs:write']]
            identity = body.get('label', '普通服务')
            rows[identity] = token(identity)
            return await route.fulfill(json={'token': {**rows[identity], 'plaintext_value': f'{identity}-fixture-plain'}})
        _, identity, *action = path.split('/')
        identity = unquote(identity)
        if action == ['reveal']:
            if self.hold_reveal:
                self.reveal_started.set()
                await self.reveal_release.wait()
            try:
                return await route.fulfill(json={'token': {**rows[identity], 'plaintext_value': REMOTE_SECRET}})
            except Error:
                if not self.hold_reveal:
                    raise
                return
        if method == 'PATCH':
            rows[identity].update(enabled=request.post_data_json['enabled'])
            return await route.fulfill(json={'token': rows[identity]})
        assert method == 'DELETE'
        del rows[identity]
        return await route.fulfill(json={'ok': True})


async def verify_admin(page, service, dev):
    page.on('dialog', lambda dialog: dialog.accept())
    assets, aborted = [], []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    page.on('requestfailed', lambda request: aborted.append(request.url))
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_text('remote-cpu · ch')).to_be_visible(timeout=25000)
    await expect(page.get_by_text('18s', exact=True)).to_be_visible()
    await expect(page.get_by_text('fixture-redacted')).to_have_count(0)
    assert not any(path.endswith('/docs') for _, path in service.requests)
    if not dev:
        assert not any(LEGACY.search(asset) for asset in assets)

    await page.get_by_role('button', name='使用文档').click()
    docs = page.get_by_role('dialog', name='OCR 使用文档')
    await expect(docs.get_by_text('print("OCR")')).to_be_visible()
    await docs.get_by_role('button', name='curl', exact=True).click()
    await expect(docs.get_by_text('curl fixture.invalid')).to_be_visible()
    await page.keyboard.press('Escape')
    await expect(docs).to_have_count(0)
    await expect(page.get_by_role('button', name='使用文档')).to_be_focused()

    await page.get_by_role('button', name='释放 OCR').click()
    await expect(page.get_by_text('冷启动', exact=True)).to_be_visible()
    assert ('POST', '/remote/ocr/reset') in service.requests
    original = page.get_by_role('listitem').filter(has_text='remote-original')
    await original.get_by_role('button', name='查看明文').click()
    await expect(original.get_by_text(REMOTE_SECRET)).to_be_visible()
    await original.get_by_role('button', name='隐藏明文').click()
    await expect(original.get_by_text(REMOTE_SECRET)).to_have_count(0)
    await original.get_by_role('checkbox', name='启用').click()
    await expect(original.get_by_role('checkbox', name='启用')).not_to_be_checked()
    await page.get_by_role('button', name='新增 Token', exact=True).click()
    await expect(page.get_by_text('普通服务-•••')).to_be_visible()
    await expect(page.get_by_text('普通服务-fixture-plain')).to_have_count(0)
    await page.get_by_role('button', name='新增短信上传 Token').click()
    await expect(page.get_by_text('小米短信上传-fixture-plain')).to_be_visible()
    await page.get_by_role('button', name='新增密件写入 Token').click()
    await expect(page.get_by_text('密件写入-fixture-plain')).to_be_visible()

    try:
        service.hold_reveal = True
        await original.get_by_role('button', name='查看明文').click()
        await asyncio.wait_for(service.reveal_started.wait(), timeout=8)
        await page.get_by_role('button', name='本机设备').click()
        await expect(page.get_by_text('local-cpu · ch')).to_be_visible()
        assert urlsplit(page.url).query == 'ui=2&entry_id=local&keep=1'
        assert urlsplit(page.url).fragment == 'fixture'
        service.reveal_release.set()
        await expect(page.get_by_text('暂无服务 Token')).to_be_visible()
        await expect(page.get_by_text(REMOTE_SECRET)).to_have_count(0)
        assert any(url.endswith('/tokens/remote-original/reveal') for url in aborted)
    finally:
        service.reveal_release.set()
        service.hold_reveal = False

    await page.get_by_role('button', name='远程设备').click()
    await expect(page.get_by_text('remote-original-•••')).to_be_visible()
    await expect(page.get_by_text('小米短信上传-fixture-plain')).to_have_count(0)
    await original.get_by_role('button', name='删除 Token').click()
    await expect(original).to_have_count(0)

    await page.set_viewport_size({'width': 390, 'height': 840})
    panels = page.locator('.services-page')
    assert await panels.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
    await page.get_by_role('button', name='使用文档').click()
    await expect(docs.get_by_text('连接方式')).to_be_visible()
    box = await docs.bounding_box()
    assert box and box['x'] >= 0 and box['width'] <= 390
    await docs.get_by_role('button', name='关闭').click()
    await page.set_viewport_size({'width': 1280, 'height': 850})
    sms_token = page.get_by_role('listitem').filter(has_text='小米短信上传')
    await sms_token.get_by_role('button', name='查看明文').click()
    await expect(sms_token.get_by_text(REMOTE_SECRET)).to_be_visible()
    await page.get_by_role('button', name='账号：services-fixture').click()
    await page.get_by_role('menuitem', name='退出登录').click()
    await expect(panels).to_have_count(0)
    await expect(page.get_by_text(REMOTE_SECRET)).to_have_count(0)
    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            admin = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await admin.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()
            admin_service = ServiceFixture()
            await install_policy(admin, context, 'admin')
            await admin_service.attach(admin)
            await verify_admin(admin, admin_service, BASE == 'http://127.0.0.1:5173')
            await admin.close()

            for role in ['member', 'denied']:
                page = await browser.new_page()
                service = ServiceFixture()
                await install_policy(page, context, role)
                await service.attach(page)
                await page.goto(BASE + PATH, wait_until='commit')
                if role == 'denied':
                    await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
                    assert not service.requests
                else:
                    await expect(page.get_by_text('remote-cpu · ch')).to_be_visible(timeout=25000)
                    await expect(page.get_by_text('管理员可管理')).to_be_visible()
                    await expect(page.get_by_role('button', name='释放 OCR')).to_be_disabled()
                    await page.get_by_role('button', name='使用文档').click()
                    await expect(page.get_by_role('dialog').get_by_text('连接方式')).to_be_visible()
                    assert not any('/tokens' in path or method != 'GET' for method, path in service.requests)
                await page.close()
        finally:
            await browser.close()
    print('Cluster services device links, OCR, docs, token actions, cancellation, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
