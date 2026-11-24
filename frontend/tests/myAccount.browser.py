"""Run with uv run python frontend/tests/myAccount.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/system/my-account'
MENU_KEY = 'path:/tools/password-generator'
GENERATED = 'Test-Fixture_Example-67'


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        anonymous = json.load(response)
    member = {**anonymous, 'subject': {
        'kind': 'user', 'user_id': 17, 'username': 'migration-member', 'is_authenticated': True, 'is_superuser': False,
    }}
    profile = dict(id=17, username='migration-member', nickname='迁移测试账号', is_superuser=False, password_needs_reset=True)
    hidden = {MENU_KEY: '随机密码'}
    writes = []
    usage_reads = 0
    first_usage_requested = asyncio.Event()
    deny_account = False
    usage = {'owner_id': 17, 'generated_at': 1760000000, 'total_bytes': 1024, 'notes': ['测试统计口径'], 'categories': [{
        'key': 'library', 'title': '图书馆', 'resource_count': 1, 'total_bytes': 1024, 'data_bytes': 0, 'file_bytes': 1024,
        'retained_bytes': 0, 'external_reference_bytes': 512, 'unknown_external_size_count': 1, 'unavailable_count': 0, 'parts': [],
    }]}

    async def serve(route):
        nonlocal usage_reads
        path = urlsplit(route.request.url).path
        method = route.request.method
        signed_in = route.request.headers.get('authorization') == 'Bearer account-migration-fixture'
        context = member if signed_in else anonymous
        if path == '/api/access/context':
            if signed_in and deny_account:
                flat_items = dict(member['flat_items'])
                flat_items['admin.account-data'] = {**flat_items['admin.account-data'], 'effective_value': False, 'visible': False}
                return await route.fulfill(json={**member, 'flat_items': flat_items})
            return await route.fulfill(json=context)
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': context['subject']['user_id']})
        assert signed_in, (method, path)
        if method != 'GET':
            writes.append((method, path))
        if path == '/api/auth/me':
            if method == 'PATCH':
                profile.update(route.request.post_data_json)
            elif not deny_account:
                await asyncio.wait_for(first_usage_requested.wait(), timeout=12)
            return await route.fulfill(json=profile)
        if path == '/api/auth/me/navigation-preferences':
            if method == 'PATCH':
                assert route.request.post_data_json == {'key': MENU_KEY, 'title': '随机密码', 'hidden': False}
                hidden.clear()
            return await route.fulfill(json=hidden)
        if path == '/api/resources/account-usage':
            usage_reads += 1
            first_usage_requested.set()
            return await route.fulfill(json=usage)
        if path == '/api/auth/me/avatar':
            assert method == 'POST' and 'fixture.png' in route.request.post_data
            profile['avatar_url'] = 'data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA='
            return await route.fulfill(json=profile)
        if path == '/api/auth/me/password-generate':
            return await route.fulfill(json={'password': GENERATED})
        if path == '/api/auth/me/password-strength':
            accepted = route.request.post_data_json['password'] == GENERATED
            return await route.fulfill(json={'score': 4 if accepted else 1, 'label': '强' if accepted else '弱', 'accepted': accepted, 'reasons': []})
        if path == '/api/auth/me/password':
            assert route.request.post_data_json == {'new_password': GENERATED, 'confirm_password': GENERATED}
            profile['password_needs_reset'] = False
            return await route.fulfill(json={})
        await route.fulfill(status=404, json={})

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            page_errors = []
            page.on('pageerror', lambda error: page_errors.append(str(error)))
            page.set_default_timeout(10000)
            page.set_default_navigation_timeout(30000)
            await page.add_init_script("localStorage.setItem('token', 'account-migration-fixture')")
            await page.route(BASE + '/api/**', serve)
            await page.route_web_socket('**/api/access/context/events', lambda _: None)
            await page.goto(BASE + PATH, wait_until='domcontentloaded')
            await expect(page.get_by_role('heading', name='我的账号', exact=True)).to_be_visible(timeout=30000)
            await expect(page.locator('#app > .common-layout .pane-body > .my-account-page')).to_be_visible()

            await page.get_by_label('昵称', exact=True).fill('已更新昵称')
            await page.get_by_role('button', name='更新信息').click()
            await expect(page.get_by_text('个人资料已保存')).to_be_visible()
            assert profile['nickname'] == '已更新昵称'
            await page.locator('input[type=file]').set_input_files({'name': 'fixture.png', 'mimeType': 'image/png', 'buffer': b'test fixture'})
            await expect(page.get_by_text('头像已更新')).to_be_visible()

            await page.get_by_role('button', name='恢复显示随机密码').click()
            await expect(page.get_by_text('没有隐藏的菜单项。')).to_be_visible()
            await page.get_by_role('button', name='展开图书馆').click()
            await expect(page.get_by_text('服务器文件与书籍资源')).to_be_visible()
            await expect(page.get_by_text('外部 PDF 引用 512 B', exact=False)).to_be_visible()

            await verify_password(page)
            assert ('POST', '/api/auth/me/password') in writes
            reads_before_denial = usage_reads
            deny_account = True
            await page.evaluate("localStorage.removeItem('codeyun:feature-access-context:v3')")
            await page.reload(wait_until='domcontentloaded')
            await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert page.url == BASE + PATH and usage_reads == reads_before_denial

            downloads = []
            page.on('request', lambda request: downloads.append(request.url) if '/api/admin-downloads/' in request.url else None)
            await page.goto(BASE + '/tools/downloads', wait_until='domcontentloaded')
            await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not downloads

            compat = '/system/url-compatibility'
            await page.goto(BASE + compat, wait_until='domcontentloaded')
            await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)

            profile['is_superuser'] = True
            member['subject']['is_superuser'] = True
            decision = member['flat_items']['admin.url-compatibility']
            decision.update(effective_value=True, visible=True)
            legacy_assets = []
            page.on('request', lambda request: legacy_assets.append(request.url)
                    if re.search(r'/(?:startMainApp|app-shared|vue(?:-router)?|pinia)[-./]', request.url) else None)
            await page.evaluate("localStorage.removeItem('codeyun:feature-access-context:v3')")
            await page.reload(wait_until='domcontentloaded')
            await expect(page.get_by_role('heading', name='旧 URL 兼容', exact=True)).to_be_visible(timeout=30000)
            await page.get_by_role('searchbox', name='搜索兼容地址').fill('/cluster/hardware-temperature')
            await expect(page.get_by_text('/cluster/runtime#hardware-temperature', exact=True)).to_be_visible()
            assert not legacy_assets, legacy_assets

            guest = await browser.new_page()
            guest_calls = []

            async def guest_api(route):
                guest_calls.append(urlsplit(route.request.url).path)
                await serve(route)

            await guest.route(BASE + '/api/**', guest_api)
            await guest.goto(BASE + PATH, wait_until='domcontentloaded')
            await expect(guest.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
            assert urlsplit(guest.url).path == '/login'
            assert all(path.startswith('/api/access/') for path in guest_calls), guest_calls
            assert not page_errors, page_errors
            print(f'{BASE} 个人资料、头像、密码、菜单恢复、存储用量、权限拒绝和访客登录跳转通过')
        finally:
            await browser.close()


async def verify_password(page):
    await page.set_viewport_size({'width': 390, 'height': 780})
    await page.get_by_role('button', name='重置密码').click()
    dialog = page.get_by_role('dialog', name='修改密码')
    await expect(dialog).to_be_visible()
    bounds = await dialog.bounding_box()
    assert 0 <= bounds['x'] and bounds['x'] + bounds['width'] <= 390
    await expect(dialog.get_by_label('新密码', exact=True)).to_be_focused()
    await dialog.get_by_role('button', name='生成随机密码').click()
    await expect(dialog.get_by_role('meter')).to_have_attribute('value', '4')
    await dialog.get_by_label('确认新密码', exact=True).fill('Different-Test-Password!')
    save = dialog.get_by_role('button', name='保存', exact=True)
    await save.click()
    await expect(dialog.get_by_role('alert')).to_have_text('两次输入的新密码不一致')
    await dialog.get_by_label('新密码', exact=True).fill('weak-password')
    await expect(save).to_be_disabled()
    await expect(dialog.get_by_role('meter')).to_have_attribute('value', '1')
    await page.keyboard.press('Escape')
    await expect(dialog).to_have_count(0)
    await page.get_by_role('button', name='修改密码').click()
    await expect(dialog.get_by_label('新密码', exact=True)).to_have_value('')
    await dialog.get_by_role('button', name='生成随机密码').click()
    await dialog.get_by_label('确认新密码', exact=True).fill(GENERATED)
    await save.click()
    await expect(dialog).to_have_count(0)
    await expect(page.get_by_text('密码已修改，下次登录请使用新密码')).to_be_visible()
    await expect(page.get_by_role('button', name='重置密码')).to_have_count(0)


if __name__ == '__main__':
    asyncio.run(main())
