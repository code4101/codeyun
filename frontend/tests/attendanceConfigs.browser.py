"""Exercise configuration writes, access and password handling with synthetic HTTP only."""

import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/kq5034/configs'
ATTENDANCE = '/api/attendance'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
VUE = re.compile(r'/(?:mountLegacyApp|startMainApp|vue-route-registry|vue(?:-router)?|pinia)[-./]')
KEY = 'attendance.configs'
CACHE = 'codeyun.attendance-configs.bootstrap.v1'
SECRET = 'questionnaire-fixture-password'


class Fixture:
    def __init__(self, *, signed_in=True, allowed=True, manager=True, fail_first_load=False):
        self.signed_in = signed_in
        self.allowed = allowed
        self.manager = manager
        self.fail_first_load = fail_first_load
        self.calls = []
        self.vue = []
        self.release_bootstrap = None
        self.account = {'id': 'a1', 'name': '样例账号', 'login_username': '样例账号', 'password': SECRET}
        self.service = {'execution_device_entry_id': 'remote', 'scan_reminder_users': ['样例提醒'],
                        'order_lookup_mode': 'browser_only', 'order_operation_password_configured': True}
        self.flow = {'browser_device_entry_id': '', 'data_device_entry_id': '',
                     'step_device_entry_ids': {'1': 'remote'}}

    async def attach(self, page):
        if self.signed_in:
            await page.add_init_script("localStorage.setItem('token', 'attendance-config-fixture')")
        await page.add_init_script(f"sessionStorage.setItem({json.dumps(CACHE)}, {json.dumps(SECRET)})")
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)
        page.on('request', lambda request: self.vue.append(request.url) if VUE.search(request.url) else None)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        method = request.method
        uid = 61 if self.signed_in else None
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': uid, 'username': 'fixture', 'is_active': True, 'is_superuser': self.manager})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': uid})
        if path == '/api/access/context':
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user' if self.signed_in else 'anonymous', 'is_authenticated': self.signed_in,
                            'user_id': uid, 'is_superuser': self.manager},
                'effective_keys': [KEY] if self.allowed else [],
                'flat_items': {KEY: {'effective_value': self.allowed, 'visible': self.allowed}},
            })
        if not path.startswith(ATTENDANCE):
            return await route.abort()
        assert request.headers.get('authorization') == 'Bearer attendance-config-fixture'
        payload = request.post_data_json if request.post_data else None
        self.calls.append((method, path, payload))
        if not self.manager:
            return await route.fulfill(status=403, json={'detail': '没有禅寺考勤管理权限'})
        if path == ATTENDANCE + '/config/bootstrap' and method == 'GET':
            if self.release_bootstrap is not None:
                await self.release_bootstrap.wait()
            if self.fail_first_load:
                self.fail_first_load = False
                return await route.fulfill(status=503, json={'detail': '样例配置暂不可用'})
            return await route.fulfill(json={
                'config': {'service': self.service}, 'course_data_flow_config': {'course_data_flow': self.flow},
                'accounts': [self.account] if self.account else [],
                'devices': [{'id': 'remote', 'device_id': 'fixture-remote', 'name': '远程样例', 'mode': 'remote', 'is_active': True},
                            {'id': 'local', 'device_id': 'fixture-local', 'name': '本地样例', 'mode': 'local', 'is_active': True}],
            })
        if path == ATTENDANCE + '/course-data-flow/config' and method == 'PUT':
            self.flow = payload
            return await route.fulfill(json={'course_data_flow': self.flow})
        if path == ATTENDANCE + '/config' and method == 'PUT':
            self.service.update({key: payload[key] for key in ('execution_device_entry_id', 'scan_reminder_users', 'order_lookup_mode')})
            if payload.get('clear_order_operation_password'):
                self.service['order_operation_password_configured'] = False
            if payload.get('order_operation_password'):
                self.service['order_operation_password_configured'] = True
            return await route.fulfill(json={'service': self.service})
        if path == ATTENDANCE + '/accounts/a1' and method == 'DELETE':
            self.account = None
            return await route.fulfill(json={'ok': True})
        if (method, path) in {('PUT', ATTENDANCE + '/accounts/a1'), ('POST', ATTENDANCE + '/accounts')}:
            self.account = {'id': 'a1', 'name': payload['login_username'], **payload}
            return await route.fulfill(json=self.account)
        await route.abort()


async def exercise(browser):
    page = await browser.new_page(viewport={'width': 425, 'height': 840}, service_workers='block')
    fixture = Fixture(fail_first_load=True)
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_role('alert')).to_contain_text('样例配置暂不可用')
    await page.get_by_role('button', name='重试').click()
    await expect(page.get_by_role('heading', name='问卷账号')).to_be_visible()
    assert await page.evaluate(f"sessionStorage.getItem({json.dumps(CACHE)})") is None
    assert not await page.get_by_text(SECRET, exact=True).count()

    await page.get_by_role('combobox', name='课程数据浏览器设备').select_option('remote')
    await page.get_by_role('combobox', name='课程数据主机').select_option('local')
    await page.get_by_role('combobox', name='step0 运行设备').select_option('local')
    await page.get_by_role('combobox', name='step6 运行设备').select_option('remote')
    await page.get_by_role('button', name='保存课程数据配置').click()
    await expect(page.get_by_role('status')).to_contain_text('课程数据配置已保存')
    assert fixture.calls[-1] == ('PUT', ATTENDANCE + '/course-data-flow/config', {
        'browser_device_entry_id': 'remote', 'data_device_entry_id': 'local',
        'step_device_entry_ids': {'0': 'local', '1': 'remote', '2': '', '3': '', '4': '', '5': '', '6': 'remote'},
    })

    order_password = page.get_by_label('操作密码', exact=True)
    await expect(order_password).to_have_value('')
    save_order = page.get_by_role('button', name='保存采集与订单配置')
    await page.get_by_role('combobox', name='订单查单模式').select_option('hybrid')
    await page.get_by_label(re.compile('订单扫码提醒对象')).fill(' 一号 \n\n二号 ')
    await save_order.click()
    await expect(page.get_by_role('status')).to_contain_text('采集与订单配置已保存')
    assert fixture.calls[-1][2] == {'execution_device_entry_id': 'remote', 'order_lookup_mode': 'hybrid',
                                   'scan_reminder_users': ['一号', '二号']}
    await page.get_by_role('button', name='清空已保存密码').click()
    await save_order.click()
    await expect(page.get_by_text('未配置', exact=True)).to_be_visible()
    assert fixture.calls[-1][2]['clear_order_operation_password'] is True
    await order_password.fill(' order-fixture ')
    await save_order.click()
    await expect(order_password).to_have_value('')
    assert fixture.calls[-1][2]['order_operation_password'] == 'order-fixture'
    assert 'clear_order_operation_password' not in fixture.calls[-1][2]

    await page.get_by_role('button', name='编辑账号').click()
    dialog = page.get_by_role('dialog', name='编辑问卷账号')
    password = dialog.get_by_label('登录密码', exact=True)
    await expect(password).to_have_attribute('type', 'password')
    await expect(password).to_have_value(SECRET)
    await dialog.get_by_role('button', name='显示登录密码').click()
    await expect(password).to_have_attribute('type', 'text')
    await dialog.get_by_label('登录账号').fill(' 更新账号 ')
    await password.fill(' new-fixture ')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(dialog).to_have_count(0)
    await expect(page.get_by_text('更新账号', exact=True)).to_be_visible()
    assert fixture.calls[-1] == ('PUT', ATTENDANCE + '/accounts/a1', {
        'login_username': '更新账号', 'password': ' new-fixture ',
    })

    delete = page.get_by_role('button', name='删除账号')
    await delete.click()
    dialog = page.get_by_role('dialog', name='删除问卷账号')
    await dialog.get_by_role('button', name='取消').click()
    assert fixture.calls[-1][0] == 'PUT'
    await delete.click()
    await dialog.get_by_role('button', name='确认删除').click()
    await expect(page.get_by_role('status')).to_have_text('账号已删除')
    assert fixture.calls[-1][:2] == ('DELETE', ATTENDANCE + '/accounts/a1')

    await page.get_by_role('button', name='配置账号').click()
    dialog = page.get_by_role('dialog', name='配置问卷账号')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(dialog.get_by_role('alert')).to_be_visible()
    await dialog.get_by_label('登录账号').fill('新账号')
    await dialog.get_by_label('登录密码', exact=True).fill('create-fixture')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(page.get_by_role('status')).to_have_text('账号已创建')
    assert fixture.calls[-1] == ('POST', ATTENDANCE + '/accounts', {'login_username': '新账号', 'password': 'create-fixture'})
    assert not fixture.vue, fixture.vue
    assert await page.evaluate(f"sessionStorage.getItem({json.dumps(CACHE)})") is None
    await page.close()


async def validate_access(browser):
    for signed_in in (False, True):
        page = await browser.new_page()
        fixture = Fixture(signed_in=signed_in, allowed=False, manager=False)
        await fixture.attach(page)
        await page.goto(BASE + PATH, wait_until='commit')
        if signed_in:
            await expect(page.locator('[data-page-access=denied]')).to_be_visible()
        else:
            await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
        assert not fixture.calls and not fixture.vue, (fixture.calls, fixture.vue)
        await page.close()
    page = await browser.new_page()
    fixture = Fixture(manager=False)
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_role('alert')).to_have_text('没有禅寺考勤管理权限')
    await expect(page.get_by_role('button', name='配置账号')).to_have_count(0)
    assert fixture.calls == [('GET', ATTENDANCE + '/config/bootstrap', None)]
    await page.close()


async def validate_sign_out(browser):
    page = await browser.new_page()
    fixture = Fixture()
    fixture.release_bootstrap = asyncio.Event()
    await fixture.attach(page)
    try:
        bootstrap = ATTENDANCE + '/config/bootstrap'
        async with page.expect_request(lambda request: urlsplit(request.url).path == bootstrap):
            await page.goto(BASE + PATH, wait_until='commit')
        async with page.expect_event('requestfailed', predicate=lambda request: urlsplit(request.url).path == bootstrap):
            await page.get_by_role('button', name='账号：fixture').click()
            await page.get_by_role('menuitem', name='退出登录').click()
        await expect(page).to_have_url(re.compile(r'/login(?:\?|$)'))
        await expect(page.get_by_role('heading', name='问卷账号')).to_have_count(0)
        assert fixture.calls == [('GET', bootstrap, None)]
    finally:
        fixture.release_bootstrap.set()
        await page.close()


async def main():
    expect.set_options(timeout=15000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            await exercise(browser)
            await validate_access(browser)
            await validate_sign_out(browser)
        finally:
            await browser.close()
    print('Attendance configs step0–6, devices, order secrets, account CRUD, retries, access and sign-out passed')


if __name__ == '__main__':
    asyncio.run(main())
