"""Verify the activity workspace with browser-local list, note and access responses."""

import asyncio
import re
import sys
from copy import deepcopy
from datetime import datetime
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/activity-list'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
ROWS = [
    {'id': 'old', 'name': '往期样本', 'cross_count': 2, 'start_date': '2000-01-01', 'end_date': '2000-01-02', 'note_id': None},
    {'id': 'current', 'name': '活动样本 8跨', 'start_date': '2080-01-01', 'end_date': '2090-01-02', 'note_id': '71'},
]
IMAGE = ('<img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0ZsAAAAASUVORK5CYII=" '
         'width="24" height="24" alt="活动样本图">')


class ActivityResponses:
    def __init__(self, *, admin=False, allowed=True):
        self.admin = admin
        self.allowed = allowed
        self.rows = deepcopy(ROWS)
        self.notes = {'current': self.note(71, '活动样本', f'<p>样本文档正文</p><p>{IMAGE}</p>')}
        self.calls = []
        self.legacy = []
        self.errors = []
        self.hold_content_write = False
        self.note_write_started = asyncio.Event()
        self.release_note_write = asyncio.Event()

    def note(self, note_id, title, content=''):
        return {'id': note_id, 'title': title, 'content': content, 'format_type': 'html', 'can_edit': self.admin,
                'node_type': 'memo', 'note_kind': 'fanxiu_activity_item', 'private_level': 0, 'weight': 0,
                'created_at': 1672531200, 'updated_at': 1672531200, 'start_at': 1672531200, 'custom_fields': [], 'history': []}

    async def attach(self, page):
        if self.admin:
            await page.add_init_script("localStorage.setItem('token', 'activity-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)
        page.on('request', self.record_request)
        page.on('pageerror', lambda error: self.errors.append(str(error)))

    def record_request(self, request):
        path = urlsplit(request.url).path
        if LEGACY.search(path):
            self.legacy.append(path)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        user = {'id': 9, 'username': 'fixture-admin', 'nickname': '样本管理员', 'is_superuser': self.admin}
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': user['id'] if self.admin else None})
        if path == '/api/access/context':
            key = 'fanxiu.activity-list'
            subject = {'kind': 'user' if self.admin else 'anonymous', 'is_authenticated': self.admin, 'is_superuser': self.admin,
                       'user_id': user['id'] if self.admin else None, 'username': user['username'] if self.admin else None}
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'fixture', 'subject': subject, 'overrides': {}, 'items': [],
                'flat_items': {key: {'effective_value': self.allowed, 'visible': self.allowed}}, 'effective_keys': [key] if self.allowed else [],
            })
        if path == '/api/fanxiu/activity-list':
            self.calls.append((request.method, path))
            if request.method == 'PUT':
                assert self.admin
                self.rows = request.post_data_json['items']
            return await route.fulfill(json={'items': self.rows})
        if path.startswith('/api/fanxiu/activity-notes/'):
            self.calls.append((request.method, path))
            item_id = path.rsplit('/', 1)[-1]
            row = next((row for row in self.rows if row['id'] == item_id), None)
            if row is None:
                return await route.fulfill(status=404, json={'detail': '活动条目不存在'})
            if request.method == 'PUT':
                assert self.admin
                note = self.notes.setdefault(item_id, self.note(72, row['name']))
                patch = request.post_data_json
                start_at = datetime.fromisoformat(row['start_date']).timestamp()
                if self.hold_content_write and patch.get('content'):
                    self.note_write_started.set()
                    await self.release_note_write.wait()
                note.update(patch)
                note['start_at'] = start_at
                row['note_id'] = str(note['id'])
            return await route.fulfill(content_type='application/json', body='null') if item_id not in self.notes else await route.fulfill(json=self.notes[item_id])
        if path == '/api/notes/category-palette':
            return await route.fulfill(json={'items': []})
        return await route.abort()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            reader = await browser.new_page(viewport={'width': 390, 'height': 760})
            readonly = ActivityResponses()
            await readonly.attach(reader)
            await reader.goto(BASE + PATH + '?ui=1#activities')
            await expect(reader.get_by_role('button', name='活动样本')).to_be_visible()
            await expect(reader.get_by_role('row').nth(1)).to_contain_text('8跨')
            await expect(reader.get_by_role('row').nth(2)).to_have_attribute('data-ended', 'true')
            assert not readonly.legacy, readonly.legacy
            await expect(reader.get_by_role('button', name='新增条目')).to_have_count(0)
            await reader.get_by_role('button', name='活动样本').click()
            await expect(reader.get_by_text('样本文档正文')).to_be_visible(timeout=30_000)
            await expect(reader.get_by_role('img', name='活动样本图')).to_be_visible()
            assert all(method == 'GET' for method, _ in readonly.calls)
            assert not readonly.errors, readonly.errors

            editor = await browser.new_page(viewport={'width': 1150, 'height': 930})
            editable = ActivityResponses(admin=True)
            await editable.attach(editor)
            await editor.goto(BASE + PATH)
            add = editor.get_by_role('button', name='新增条目')
            await expect(add).to_be_visible()
            assert not editable.legacy, editable.legacy
            separator = editor.get_by_role('separator', name='活动列表高度')
            original_height = int(await separator.get_attribute('aria-valuenow'))
            await separator.press('ArrowUp')
            await expect(separator).to_have_attribute('aria-valuenow', str(original_height - 16))
            await add.click()
            name = editor.get_by_role('textbox', name='活动名称')
            await expect(name).to_be_focused()
            await name.fill('新增样本 4跨')
            assert await editor.evaluate("JSON.parse(localStorage.getItem('fanxiu:activity-list:9')).snapshot.items.some(row => row.name === '新增样本')")
            await name.press('Enter')
            new_row = editor.get_by_role('row').filter(has_text='新增样本')
            await expect(new_row.get_by_role('combobox', name='跨数')).to_have_value('4')
            await new_row.get_by_label('开始日期').fill('2099-10-02')
            await expect(new_row.get_by_label('结束日期')).to_have_value('2099-10-02')
            async with editor.expect_response(lambda response: '/activity-notes/' in response.url and response.request.method == 'PUT'):
                await editor.get_by_role('button', name='新增样本').click()
            document = editor.get_by_role('region', name='活动文档')
            content = document.locator('[contenteditable=true]').last
            await expect(content).to_be_visible(timeout=30_000)
            editable.hold_content_write = True
            async with editor.expect_response(lambda response: response.url.endswith('/activity-list')
                    and response.request.method == 'PUT'
                    and any(row['start_date'] == '2099-10-04' for row in response.request.post_data_json['items'])):
                await content.fill('新增文档正文')
                await asyncio.wait_for(editable.note_write_started.wait(), timeout=15)
                await new_row.get_by_label('开始日期').fill('2099-10-04')
                editable.release_note_write.set()
            assert '新增文档正文' in next(note for note in editable.notes.values() if note['id'] == 72)['content']
            await expect(new_row.get_by_label('开始日期')).to_have_value('2099-10-04')
            assert next(row for row in editable.rows if row['note_id'] == '72')['start_date'] == '2099-10-04'
            await new_row.click(button='right')
            async with editor.expect_response(lambda response: response.url.endswith('/activity-list') and response.request.method == 'PUT'):
                await editor.get_by_role('button', name='删除', exact=True).click()
            await expect(new_row).to_have_count(0)
            assert not editable.errors, editable.errors
            assert not editable.legacy, editable.legacy

            blocked = await browser.new_page()
            denied = ActivityResponses(allowed=False)
            await denied.attach(blocked)
            await blocked.goto(BASE + PATH)
            await expect(blocked.locator('[data-page-access=denied]')).to_be_visible()
            assert not denied.calls and not denied.legacy and not denied.errors, (denied.calls, denied.legacy, denied.errors)
        finally:
            await browser.close()
    print('Activity access, lazy editor, list and document autosave, row controls and pane resizing passed.')


if __name__ == '__main__':
    asyncio.run(main())
