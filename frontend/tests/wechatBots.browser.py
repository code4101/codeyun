"""Test robot configuration and ordering against a synthetic admin API."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/tools/wechat-bots?ui=2'
API = '/api/wechat-bots'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def chat(identity, group, enabled=True, trigger='mention'):
    return {'id': identity, 'group': group, 'kind': 'direct', 'name': f'{identity}聊天', 'chat_type': '群聊',
            'status': '空闲', 'last_reply_at': '', 'values': {'enabled': enabled, 'trigger_mode': trigger,
            'follow_minutes': 10, 'peer': '', 'agent': 'cx', 'cwd': 'C:/fixture/project'}}


class MockBotSettings:
    def __init__(self, context):
        self.context = context
        self.groups = ['甲组', '乙组']
        self.rows = [chat('alpha', '甲组', enabled=False), chat('branch', '甲组'), chat('beta', '乙组', trigger='follow')]
        self.presets = {}
        self.requests = []
        self.hold_read = False
        self.read_pending, self.read_release = asyncio.Event(), asyncio.Event()
        self.hold_change = False
        self.change_pending, self.change_release = asyncio.Event(), asyncio.Event()

    async def attach(self, page, admin=True, allowed=True):
        context = self.context
        items = dict(context['flat_items'])
        for key, enabled in [('ai-tools', True), ('tools.wechat-bots', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': admin, 'user_id': 5}
        user = {'id': 5, 'username': 'wechat-fixture', 'is_superuser': admin}
        await page.add_init_script("localStorage.setItem('token','wechat-fixture');")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 5}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route('**/api/wechat-archive/agent/diagnostics', lambda route: route.fulfill(
            json={'findings': [{'code': 'service_stopped', 'detail': ''}]}))
        await page.route(re.compile(re.escape(BASE + API) + r'(?:[/?.].*)?$'), self.respond)

    async def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path.removeprefix(API)
        method = request.method
        body = request.post_data_json if method in ['PUT', 'PATCH'] else None
        self.requests.append((method, path, body))
        if not path:
            if self.hold_read:
                self.read_pending.set()
                await self.read_release.wait()
            try:
                return await route.fulfill(json={'rows': self.rows, 'group_order': self.groups, 'group_settings': self.presets,
                    'options': {'direct': {'agent': ['cx', 'dot'], 'peer': [{'value': 'test-peer', 'label': '测试设备'}],
                        'trigger_mode': [{'value': 'mention', 'label': '点名'}, {'value': 'follow', 'label': '跟聊'},
                                         {'value': 'all', 'label': '全收'}], 'follow_minutes': {'min': 1, 'max': 1440}}}})
            except Error:
                if not self.hold_read:
                    raise
                return
        if path == '/xlsx':
            return await route.fulfill(body=b'fixture', content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        if method == 'PATCH':
            row = next(row for row in self.rows if row['id'] == unquote(path[1:]))
            field, value = body['field'], body['value']
            if self.hold_change and field == 'cwd':
                self.change_pending.set()
                await self.change_release.wait()
            row['values'][field] = value
            return await route.fulfill(json={'changed': True})
        if path == '/group-order':
            self.groups = body['groups']
        elif path == '/order':
            self.rows.sort(key=lambda row: body['ids'].index(row['id']))
        elif path == '/groups/settings':
            group, field, value = body['group'], body['field'], body['value']
            settings = self.presets.setdefault(group, {})
            members = [row for row in self.rows if row['group'] == group]
            if value is None:
                settings.pop(field, None)
            else:
                settings[field] = value
                for row in members:
                    row['values'][field] = value
            return await route.fulfill(json={'applied': len(members), 'failed': []})
        elif path == '/groups/members':
            for row in self.rows:
                if row['id'] in body['ids']:
                    row['group'] = body['group']
                    row['values'].update(self.presets.get(row['group'], {}))
            return await route.fulfill(json={'applied': len(body['ids']), 'failed': []})
        elif path == '/groups/rename':
            self.groups[self.groups.index(body['old'])] = body['new']
        elif path == '/groups' and method == 'DELETE':
            name = parse_qs(url.query)['name'][0]
            self.groups.remove(name)
            for row in self.rows:
                if row['group'] == name:
                    row['group'] = ''
        else:
            raise AssertionError(f'Unexpected fixture call {method} {path}')
        return await route.fulfill(json={'ok': True})


async def verify_admin(page, mock):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    confirm = False

    async def confirm_delete(dialog):
        await (dialog.accept() if confirm else dialog.dismiss())

    page.on('dialog', confirm_delete)
    await page.clock.install()
    await page.goto(BASE + PAGE, wait_until='commit')
    await expect(page.get_by_role('heading', name='微信机器人')).to_be_visible(timeout=25000)
    alpha = page.get_by_role('row', name='alpha聊天')
    await expect(alpha).to_be_visible()
    await expect(page.get_by_text('机器人服务未运行', exact=False)).to_be_visible()
    await page.get_by_role('button', name='收起 甲组').click()
    await expect(alpha).to_have_count(0)
    assert await page.evaluate("JSON.parse(localStorage.getItem('codeyun.wechat-bots.collapsed-groups'))") == ['甲组']
    await page.get_by_role('button', name='展开 甲组').click()
    group_check = page.get_by_role('checkbox', name='统一启停 甲组')
    await expect(group_check).to_have_js_property('indeterminate', True)
    await group_check.click()
    await expect(alpha.get_by_role('checkbox')).to_be_checked()

    batch_agent = page.get_by_label('甲组 分组智能体')
    await batch_agent.select_option('dot')
    await expect(alpha.get_by_label('alpha聊天 智能体')).to_have_value('dot')
    await batch_agent.select_option('dot')
    await expect(page.get_by_text('「甲组」已更新 2 条')).to_be_visible()
    assert len([call for call in mock.requests if call[1] == '/groups/settings']) == 2
    await batch_agent.select_option(label='取消组设置')
    await expect(page.get_by_text('「甲组」已取消组设置，成员保持现值')).to_be_visible()
    await expect(alpha.get_by_label('alpha聊天 智能体')).to_have_value('dot')

    mock.hold_change = True
    await alpha.get_by_role('button', name='alpha聊天 工作目录').click()
    editor = page.get_by_role('dialog', name='完整工作目录')
    await editor.get_by_label('路径').fill('D:/fixture/new-folder')
    await editor.get_by_role('button', name='保存').click()
    await asyncio.wait_for(mock.change_pending.wait(), timeout=8)
    await expect(group_check).to_be_disabled()
    seen = len(mock.requests)
    await page.clock.fast_forward(5000)
    assert len(mock.requests) == seen
    mock.change_release.set()
    await expect(alpha.get_by_role('button', name='alpha聊天 工作目录')).to_have_text('new-folder')
    await expect(group_check).to_be_enabled()

    beta = page.get_by_role('row', name='beta聊天')
    await beta.get_by_role('button', name='10 分钟').click()
    follow = page.get_by_role('dialog', name='跟聊时长')
    await follow.get_by_label('时长（分钟）').fill('27')
    await follow.get_by_role('button', name='保存').click()
    await expect(beta.get_by_role('button', name='27 分钟')).to_be_enabled()

    height = (await beta.bounding_box())['height']
    await alpha.get_by_role('button', name='拖动 alpha聊天').drag_to(beta, target_position={'x': 55, 'y': height - 3})
    await expect(page.get_by_text('「alpha聊天」已放入「乙组」')).to_be_visible()
    assert next(row for row in mock.rows if row['id'] == 'alpha')['group'] == '乙组'
    await page.get_by_role('button', name='拖动 乙组 分组').drag_to(
        page.get_by_role('row', name='甲组 分组'), target_position={'x': 55, 'y': 3})
    await expect(page.get_by_text('分组顺序已保存')).to_be_visible()
    assert mock.groups == ['乙组', '甲组']

    await page.get_by_role('button', name='新建分组').click()
    await page.get_by_text('新分组', exact=True).dblclick()
    name = page.get_by_label('分组名称')
    await name.fill('模拟新组')
    await name.press('Enter')
    new_group = page.get_by_role('row', name='模拟新组 分组')
    await expect(new_group).to_be_visible()
    await new_group.press('Delete')
    assert not any(method == 'DELETE' for method, _, _ in mock.requests)
    confirm = True
    await new_group.press('Delete')
    await expect(new_group).to_have_count(0)

    async with page.expect_download() as download:
        await page.get_by_role('button', name='下载 xlsx').click()
    assert (await download.value).suggested_filename == '微信机器人.xlsx'
    await page.set_viewport_size({'width': 390, 'height': 850})
    host = page.locator('.wechat-bots-page')
    assert await host.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    scroll = page.get_by_role('region', name='微信机器人配置')
    await expect(scroll).to_be_visible()
    await page.wait_for_function("""() => {
        const node = document.querySelector('.wb-viewport');
        return node && node.scrollWidth >= node.querySelector('table').scrollWidth + node.clientWidth * .19;
    }""")
    await page.set_viewport_size({'width': 1280, 'height': 850})

    mock.hold_read = True
    await page.clock.fast_forward(5000)
    await asyncio.wait_for(mock.read_pending.wait(), timeout=8)
    await page.get_by_role('button', name='账号：wechat-fixture').click()
    async with page.expect_event('requestfailed', predicate=lambda request: request.url.endswith(API)):
        await page.get_by_role('menuitem', name='退出登录').click()
        await expect(host).to_have_count(0)
    mock.read_release.set()
    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(url) for url in assets)


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        mock = None
        try:
            admin = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await admin.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()
            mock = MockBotSettings(context)
            await mock.attach(admin)
            await verify_admin(admin, mock)
            await admin.close()
            for is_admin, allowed in [(False, True), (True, False)]:
                page = await browser.new_page()
                denied = MockBotSettings(context)
                await denied.attach(page, admin=is_admin, allowed=allowed)
                await page.goto(BASE + PAGE, wait_until='commit')
                await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
                assert not denied.requests
                await page.close()
        finally:
            if mock:
                mock.change_release.set()
                mock.read_release.set()
            await browser.close()
    print('WeChat bot group edits, drag ordering, export, cancellation and admin access passed')


if __name__ == '__main__':
    asyncio.run(main())
