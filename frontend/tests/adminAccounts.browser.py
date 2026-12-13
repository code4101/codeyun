"""Browser regression test for the account and permission pages with synthetic data."""

import asyncio
import os
import re
import sys
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
ACCOUNTS = '/system/accounts?ui=2'
PERMISSIONS = '/system/permissions?ui=2&user=5#fixture'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def user(identity, name, admin=False):
    return {'id': identity, 'username': name, 'nickname': '', 'admin_note': '', 'email': None, 'phone': None,
            'is_active': True, 'is_superuser': admin, 'created_at': 1700000000}


class MockAdmin:
    def __init__(self, baseline):
        self.baseline = baseline
        self.accounts = {3: user(3, 'admin-fixture', True), 5: user(5, 'member-fixture')}
        for index in range(23):
            self.accounts[100 + index] = user(100 + index, f'page-fixture-{index:02d}')
        self.overrides = {'users/5': {'leaf': 'hidden'}}
        self.moves = []
        self.calls = []
        self.runtime_loads = 0
        self.slow_disclosure = False
        self.disclosure_started, self.disclosure_release = asyncio.Event(), asyncio.Event()
        self.slow_permissions = False
        self.permissions_started, self.permissions_release = asyncio.Event(), asyncio.Event()

    async def attach(self, page, admin=True):
        active = self.accounts[3 if admin else 5]
        context = deepcopy(self.baseline)
        context['subject'] = {**context['subject'], 'kind': 'user', 'is_authenticated': True,
                              'is_superuser': admin, 'user_id': active['id'], 'username': active['username']}
        for key in ['admin-tools', 'admin.accounts']:
            context['flat_items'][key].update(effective_value=True, visible=True)

        async def runtime(route):
            self.runtime_loads += 1
            await route.fulfill(json=context)

        await page.add_init_script("localStorage.setItem('token','admin-account-fixture');")
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=active))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', runtime)
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(
            json={'revision': context['navigation_revision'], 'user_id': active['id']}))
        await page.route(re.compile(re.escape(BASE) + r'/api/admin/(?:accounts|feature-access)(?:[/?]|$)'), self.respond)

    def tree(self, subject):
        def node(key, title, parent, children):
            state = self.overrides.get(subject, {}).get(key, 'allow')
            return {'key': key, 'title': title, 'parent_key': parent, 'node_type': 'group' if children else 'feature',
                    'configured_decision': state, 'effective_decision': state, 'local_decision': state,
                    'effective_value': state != 'deny', 'source': 'explicit_allow', 'children': children}

        leaf = node('leaf', '样例子项', 'folder', [])
        item = node('other', '样例同级项', 'folder' if self.moves else None, [])
        folder = node('folder', '样例目录', None, [leaf] + ([item] if self.moves else []))
        return [folder] if self.moves else [folder, item]

    async def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path.removeprefix('/api/admin/')
        self.calls.append((request.method, path))
        if path == 'accounts':
            if request.method == 'GET':
                assert parse_qs(url.query).get('include_password') == ['false']
                return await route.fulfill(json=list(self.accounts.values()))
            body = request.post_data_json
            assert body['password'] and body['username'] == 'new-fixture'
            self.accounts[8] = {**user(8, body['username']), **{key: body[key] for key in ['nickname', 'admin_note']}}
            return await route.fulfill(json={**self.accounts[8], 'password_plain': 'ignored-mutation-response'})
        if path.startswith('accounts/'):
            _, uid, *action = path.split('/')
            identity = int(uid)
            if action == ['password']:
                if self.slow_disclosure:
                    self.disclosure_started.set()
                    await self.disclosure_release.wait()
                try:
                    return await route.fulfill(json={'password_plain': 'synthetic-member-password'})
                except Error:
                    if not self.slow_disclosure:
                        raise
                    return
            if action == ['profile']:
                body = request.post_data_json
                assert body['password'] == ''
                self.accounts[identity].update(nickname=body['nickname'])
                return await route.fulfill(json=self.accounts[identity])
            assert request.method == 'DELETE' and identity == 8
            del self.accounts[identity]
            return await route.fulfill(json={'success': True})
        if path == 'feature-access/directory/move':
            body = request.post_data_json
            assert body == {'key': 'other', 'target_key': 'folder', 'position': 'inside'}
            self.moves.append(body)
            return await route.fulfill(json={'success': True})
        subject = path.removeprefix('feature-access/subjects/')
        delayed = self.slow_permissions and subject == 'users/5' and request.method == 'GET'
        if delayed:
            self.permissions_started.set()
            await self.permissions_release.wait()
        if request.method == 'PUT':
            body = request.post_data_json
            choices = dict(body['overrides'])
            if body.get('apply_to_descendants') == 'folder':
                choices['leaf'] = choices['folder']
                if self.moves:
                    choices['other'] = choices['folder']
            self.overrides[subject] = choices
        try:
            await route.fulfill(json={
                'subject': {'kind': 'user' if subject.startswith('users/') else 'anonymous', 'is_superuser': subject == 'users/3'},
                'items': self.tree(subject), 'overrides': self.overrides.get(subject, {}), 'flat_items': {}, 'effective_keys': [],
            })
        except Error:
            if not delayed:
                raise


async def verify_accounts(page, mock):
    await page.goto(BASE + ACCOUNTS, wait_until='commit')
    member = page.get_by_role('row').filter(has_text='member-fixture')
    await expect(member).to_be_visible(timeout=25000)
    assert ('GET', 'accounts/5/password') not in mock.calls
    first_page = page.get_by_role('row').filter(has_text='page-fixture-00')
    last_page = page.get_by_role('row').filter(has_text='page-fixture-22')
    await expect(first_page).to_be_visible()
    await expect(last_page).to_have_count(0)
    await page.get_by_role('button', name='下一页').click()
    await expect(last_page).to_be_visible()
    await expect(first_page).to_have_count(0)
    await page.get_by_role('button', name='上一页').click()
    await expect(first_page).to_be_visible()
    current = page.get_by_role('row').filter(has_text='admin-fixture')
    await expect(current.get_by_role('button', name='删除')).to_be_disabled()
    await current.get_by_role('button', name='编辑').click()
    edit = page.get_by_role('dialog', name='编辑资料')
    await expect(edit.get_by_label('权限类型')).to_be_disabled()
    await expect(edit.get_by_label('激活状态')).to_be_disabled()
    await edit.get_by_role('button', name='取消').click()

    await member.get_by_role('button', name='编辑').click()
    assert ('GET', 'accounts/5/password') not in mock.calls
    await edit.get_by_role('button', name='显示密码').click()
    await expect(edit.get_by_label('当前密码')).to_have_value('synthetic-member-password')
    await edit.get_by_role('button', name='隐藏密码').click()
    await expect(edit.get_by_label('当前密码')).to_have_count(0)
    await edit.get_by_label('昵称').fill('样例昵称')
    await edit.get_by_role('button', name='保存资料').click()
    await expect(member.get_by_text('样例昵称')).to_be_visible()

    mock.slow_disclosure = True
    await member.get_by_role('button', name='编辑').click()
    await edit.get_by_role('button', name='显示密码').click()
    await asyncio.wait_for(mock.disclosure_started.wait(), timeout=8)
    async with page.expect_event('requestfailed', predicate=lambda request: request.url.endswith('/accounts/5/password')):
        await edit.get_by_role('button', name='取消').click()
        await expect(edit).to_have_count(0)
    mock.disclosure_release.set()

    await page.get_by_role('button', name='新增账号').click()
    create = page.get_by_role('dialog', name='新增账号')
    await create.get_by_label('账号', exact=True).fill('new-fixture')
    await create.get_by_role('button', name='生成随机密码').click()
    assert len(await create.get_by_label('初始密码').input_value()) == 16
    await create.get_by_role('button', name='创建账号').click()
    added = page.get_by_role('row').filter(has_text='new-fixture')
    await expect(added).to_be_visible()
    page.on('dialog', lambda dialog: dialog.accept())
    await added.get_by_role('button', name='删除').click()
    await expect(added).to_have_count(0)
    await page.get_by_role('button', name='上一页').click()
    await member.get_by_role('button', name='权限').click()
    await expect(page.get_by_role('heading', name='权限管理')).to_be_visible()
    assert parse_qs(urlsplit(page.url).query)['user'] == ['5']


async def verify_permissions(page, mock, aborted):
    picker = page.get_by_label('选择权限账号')
    await expect(picker).to_have_value('5')
    await expect(page.get_by_role('button', name='展开样例目录')).to_be_visible()
    await page.get_by_role('button', name='展开样例目录').click()
    leaf = page.get_by_label('样例子项的权限')
    await expect(leaf).to_have_value('hidden')
    await leaf.select_option('deny')
    await expect(leaf).to_have_value('deny')
    assert mock.overrides['users/5']['leaf'] == 'deny'
    await page.get_by_role('button', name='应用到子节点').click()
    await expect(leaf).to_have_value('allow')
    assert mock.overrides['users/5']['leaf'] == 'allow'

    await page.get_by_label('拖动 样例同级项').drag_to(page.locator('[data-directory-key=folder]'))
    await expect(page.get_by_text('目录已保存', exact=True)).to_be_visible()
    assert mock.moves and mock.runtime_loads >= 2
    await page.get_by_role('button', name='可用', exact=True).click()
    await expect(page.get_by_text('没有符合当前筛选的权限项。')).to_be_visible()
    await page.get_by_role('button', name='可用', exact=True).click()

    await page.set_viewport_size({'width': 390, 'height': 800})
    host = page.locator('.admin-account-console')
    widths = await host.evaluate("""node => [node.clientWidth, node.scrollWidth, ...[...node.querySelectorAll('label,select,.admin-account-panel')]
        .filter(child => child.getBoundingClientRect().right > node.getBoundingClientRect().right + 1)
        .map(child => [child.tagName, child.className, Math.round(child.getBoundingClientRect().width)])]""")
    assert widths[1] <= widths[0] + 1, widths
    await page.set_viewport_size({'width': 1280, 'height': 850})

    mock.slow_permissions = True
    await page.goto(BASE + PERMISSIONS, wait_until='commit')
    await asyncio.wait_for(mock.permissions_started.wait(), timeout=15)
    await picker.select_option('')
    await expect(page.get_by_label('样例目录的权限')).to_have_value('allow')
    assert urlsplit(page.url).fragment == 'fixture' and 'user' not in parse_qs(urlsplit(page.url).query)
    mock.permissions_release.set()
    await expect(picker).to_have_value('')
    assert any(url.endswith('/subjects/users/5') for url in aborted)
    await page.get_by_label('样例目录的权限').select_option('hidden')
    await expect(page.get_by_text('权限已保存', exact=True)).to_be_visible()
    assert mock.overrides['anonymous']['folder'] == 'hidden'


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        mock = None
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await page.request.get(backend + '/api/access/context')
            assert response.ok
            baseline = await response.json()
            mock = MockAdmin(baseline)
            await mock.attach(page)
            assets, aborted = [], []
            page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
            page.on('requestfailed', lambda request: aborted.append(request.url))
            await verify_accounts(page, mock)
            await verify_permissions(page, mock, aborted)
            if not BASE.startswith('http://127.0.0.1:'):
                assert not any(LEGACY.search(url) for url in assets)
            await page.close()

            member = await browser.new_page()
            rejected = MockAdmin(baseline)
            await rejected.attach(member, admin=False)
            for path in [ACCOUNTS, PERMISSIONS]:
                await member.goto(BASE + path, wait_until='commit')
                await expect(member.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not rejected.calls
        finally:
            if mock:
                mock.disclosure_release.set()
                mock.permissions_release.set()
            await browser.close()
    print('Account CRUD, explicit password disclosure, permission updates, directory moves, and access passed')


if __name__ == '__main__':
    asyncio.run(main())
