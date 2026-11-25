"""Exercise shared links through the production router with isolated API responses."""
import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        release_link_targets = asyncio.Event()
        try:
            page = await browser.new_page()
            calls, scripts = [], []
            access_writes = []
            manager = {'role': 'manager', 'capabilities': {'can_read': True, 'can_edit_content': True, 'can_manage_access': True}}
            inherited = {'subject_type': 'user', 'subject_key': 'user:42', 'subject_user_id': 42,
                         'username': 'linked', 'nickname': '继承成员', 'role': 'editor', 'graphs': [{'id': '1', 'title': '来源图谱'}]}
            owner = {'subject_type': 'user', 'subject_key': 'user:7', 'subject_user_id': 7,
                     'username': 'owner', 'nickname': '文档所有者', 'role': 'manager'}
            page.on('request', lambda request: scripts.append(request.url) if request.resource_type == 'script' else None)

            async def respond(route):
                url = urlsplit(route.request.url)
                path = url.path
                calls.append(path)
                if path == '/api/note-docs/sample':
                    return await route.fulfill(status=403, json={'detail': 'fixture denied'})
                if path == '/api/note-docs/200':
                    return await route.fulfill(json={'id': 200, 'numeric_id': 200, 'title': '授权回归文档',
                                                     'format_type': 'html', 'content': '<p>内容</p>',
                                                     'can_edit': True, 'access': manager, 'user_id': 7})
                if path == '/api/note-docs/200/access':
                    if route.request.method == 'PUT':
                        access_writes.append(route.request.post_data_json['grants'])
                        if len(access_writes) == 1:
                            return await route.fulfill(status=403, json={'detail': '禁止修改文档权限'})
                    elif len(access_writes) == 2:
                        return await route.fulfill(status=403, json={'detail': '没有管理权限'})
                    return await route.fulfill(json={'resource_type': 'note', 'resource_id': 200, 'public_id': 200,
                                                     'access': manager, 'grants': [owner], 'inherited_grants': [inherited]})
                if path == '/api/fanxiu/resources/items/card':
                    item_id = parse_qs(url.query).get('item_id', [''])[0]
                    if item_id == '13':
                        return await route.fulfill(status=403, json={'detail': '此资源不可访问'})
                    return await route.fulfill(json={
                        'card': {'id': '12', 'name': '共享资源测试', 'description': '可查看下一项资源'}
                    })
                if path == '/api/fanxiu/resources/wiki/link-targets':
                    await release_link_targets.wait()
                    return await route.fulfill(json={'items': [{
                        'alias': '下一项资源', 'tab': 'item', 'id': '13',
                        'title': '下一项资源', 'preview': '资源说明',
                    }]})
                return await route.fulfill(status=404, json={})

            await page.route(API, respond)
            await page.route_web_socket('**/api/**', lambda _: None)
            await page.goto(BASE + '/doc/sample', wait_until='commit')
            await expect(page.get_by_text('文档不存在或不可访问', exact=True)).to_be_visible(timeout=25000)
            assert '/api/note-docs/sample' in calls
            await expect(page.locator('.common-layout')).to_have_attribute('data-ui', '1')

            await page.goto(BASE + '/doc/200', wait_until='commit')
            access_trigger = page.locator('button[title="设置权限"]')
            await access_trigger.click(timeout=25000)
            access_dialog = page.get_by_role('dialog', name='设置权限：授权回归文档')
            view = access_dialog.get_by_role('region', name='查看', exact=True)
            edit = access_dialog.get_by_role('region', name='编辑', exact=True)
            await expect(edit.get_by_text('继承自图：来源图谱')).to_be_visible(timeout=20000)
            await edit.get_by_role('button', name='移除编辑权限：继承成员（linked）').click()
            await expect(edit.get_by_text('继承成员（linked）', exact=True)).to_have_count(0)
            await view.get_by_role('button', name='移除查看权限：继承成员（linked）').click()
            await expect(access_dialog.get_by_role('region', name='禁止访问')).to_be_visible()
            assert not access_writes
            save = access_dialog.get_by_role('button', name='保存', exact=True)
            await save.click()
            await expect(access_dialog.get_by_role('alert')).to_contain_text('禁止修改文档权限')
            expected = [
                {'subject_type': 'user', 'username': 'linked', 'subject_user_id': 42, 'role': 'deny'},
                {'subject_type': 'user', 'username': 'owner', 'subject_user_id': 7, 'role': 'manager'},
            ]
            assert access_writes == [expected]
            await save.click()
            await expect(access_dialog).to_have_count(0)
            assert access_writes == [expected, expected]
            await access_trigger.click()
            await expect(access_dialog.get_by_role('alert')).to_contain_text('没有管理权限')
            await expect(save).to_be_disabled()
            await access_dialog.get_by_role('button', name='取消').click()

            await page.goto(BASE + '/fanxiu-resource/item/12?ui=1', wait_until='commit')
            await expect(page.get_by_role('heading', name='共享资源测试')).to_be_visible(timeout=25000)
            await expect(page.get_by_role('link', name='返回凡修图鉴')).to_have_attribute('href', '/fanxiu/wiki?ui=1&tab=item&id=12')
            await expect(page.get_by_text('可查看下一项资源', exact=True)).to_be_visible()
            release_link_targets.set()
            link = page.get_by_role('link', name='下一项资源')
            await expect(link).to_have_attribute('href', '/fanxiu-resource/item/13')
            await link.hover()
            preview = page.locator('.fanxiu-resource-preview')
            await expect(preview.get_by_text('资源说明')).to_be_visible()
            await preview.get_by_role('button', name='固定悬浮窗').click()
            await expect(preview.get_by_role('button', name='关闭')).to_be_visible()
            await page.keyboard.press('Escape')
            await expect(preview).to_have_count(0)
            await page.evaluate('window.resourceNavigationMarker = true')
            await link.click()
            await expect(page.get_by_role('heading', name='此资源不可访问')).to_be_visible()
            await expect(page.get_by_role('heading', name='共享资源测试')).to_have_count(0)
            assert await page.evaluate('window.resourceNavigationMarker') is True
            await page.go_back()
            await expect(page.get_by_role('heading', name='共享资源测试')).to_be_visible()

            await page.goto(BASE + '/kq5034/workbook/33', wait_until='commit')
            await expect(page.locator('.common-layout')).to_have_attribute('data-ui', '0', timeout=25000)
            await page.goto(BASE + '/not-a-codeyun-page?keep=1#anchor', wait_until='commit')
            await expect(page.get_by_role('heading', name='页面不存在')).to_be_visible(timeout=25000)
            assert page.url.endswith('?keep=1#anchor') and not any('startMainApp' in url or 'mountLegacyApp' in url for url in scripts)
        finally:
            release_link_targets.set()
            await browser.close()
    print('Public document, resource detail, attendance workbook and missing route use one React router')


if __name__ == '__main__':
    asyncio.run(main())
