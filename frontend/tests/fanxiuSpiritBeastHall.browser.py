"""Exercise the React inventory and lazy document editor with browser-local responses."""

import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/inventory/spirit-beast-hall'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|FanxiuNoteEditor|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
SNAPSHOT = f'/api{PATH}'
NOTES = '/api/fanxiu/inventory/spirit-beast-notes/'


class SpiritBeastResponses:
    def __init__(self, admin=False):
        self.admin = admin
        self.rows = {
            'lingshou': [dict(id='beast', name='赤焰兽', type='攻击', quality=3, rank=2, shenlian=11,
                              main_use='攻击样本', acquisition='获取样本', date='2025-01-08', note_id='71')],
            'shengshou': [dict(id='sacred', name='圣兽样本', date='2024-10-16')],
        }
        self.notes = {'beast': self.note(71, '赤焰兽', '<p>灵兽文档正文</p>')}
        self.calls = []
        self.legacy = []
        self.errors = []

    def note(self, note_id, title, content=''):
        return dict(id=note_id, title=title, content=content, format_type='html', can_edit=self.admin,
                    node_type='memo', note_kind='fanxiu_spirit_beast', private_level=0, weight=2,
                    created_at=1672531200, updated_at=1672531200, start_at=1672531200,
                    custom_fields=[], history=[])

    async def attach(self, page):
        if self.admin:
            await page.add_init_script("localStorage.setItem('token', 'spirit-beast-fixture')")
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
        user = dict(id=9, username='fixture-admin', nickname='样本管理员', is_superuser=self.admin)
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json=dict(revision='fixture', user_id=user['id'] if self.admin else None))
        if path == '/api/access/context':
            key = 'fanxiu.inventory.spirit-beast-hall'
            subject = dict(kind='user' if self.admin else 'anonymous', is_authenticated=self.admin, is_superuser=self.admin,
                           user_id=user['id'] if self.admin else None, username=user['username'] if self.admin else None)
            return await route.fulfill(json=dict(registry_version=2, navigation_revision='fixture', subject=subject,
                                                 overrides={}, items=[], effective_keys=[key],
                                                 flat_items={key: dict(effective_value=True, visible=True)}))
        if path == SNAPSHOT:
            self.calls.append((request.method, path))
            if request.method == 'PUT':
                assert self.admin
                self.rows = request.post_data_json
            return await route.fulfill(json=self.rows)
        if path.startswith(NOTES):
            self.calls.append((request.method, path))
            item_id = path[len(NOTES):]
            row = next((row for rows in self.rows.values() for row in rows if row['id'] == item_id), None)
            if row is None:
                return await route.fulfill(status=404, json={'detail': '条目未保存'})
            if request.method == 'PUT':
                assert self.admin
                note = self.notes.setdefault(item_id, self.note(72, row['name']))
                note.update(request.post_data_json)
                row['note_id'] = str(note['id'])
            return await route.fulfill(body='null', content_type='application/json') if item_id not in self.notes else await route.fulfill(json=self.notes[item_id])
        if path == '/api/notes/category-palette':
            return await route.fulfill(json={'items': []})
        return await route.abort()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            reader = await browser.new_page(viewport={'width': 390, 'height': 760})
            readonly = SpiritBeastResponses()
            await readonly.attach(reader)
            await reader.goto(BASE + PATH)
            await expect(reader.get_by_role('button', name='赤焰兽')).to_be_visible()
            await expect(reader.get_by_role('row').filter(has_text='赤焰兽')).to_contain_text('1阶3/8')
            await expect(reader.get_by_role('button', name='新增条目')).to_have_count(0)
            assert readonly.calls == [('GET', SNAPSHOT)], readonly.calls
            assert not readonly.legacy, readonly.legacy
            await reader.get_by_role('button', name='赤焰兽').click()
            await expect(reader.get_by_text('灵兽文档正文')).to_be_visible(timeout=30_000)
            await reader.get_by_role('button', name='圣兽样本').click()
            await expect(reader.get_by_text('当前条目暂无文档')).to_be_visible()
            assert readonly.calls == [('GET', SNAPSHOT), ('GET', NOTES + 'beast'), ('GET', NOTES + 'sacred')]
            assert not readonly.errors, readonly.errors

            editor = await browser.new_page(viewport={'width': 1150, 'height': 930})
            editable = SpiritBeastResponses(admin=True)
            await editable.attach(editor)
            await editor.goto(BASE + PATH)
            section = editor.get_by_role('region', name='2.1 灵兽')
            original = section.get_by_role('row').filter(has_text='赤焰兽')
            await expect(original).to_contain_text('仙品二星')
            assert not editable.legacy, editable.legacy
            await original.get_by_role('button', name='提高品质').click()
            await expect(original).to_contain_text('仙品三星')
            await section.get_by_role('button', name='新增条目').click()
            name = section.get_by_role('textbox', name='名称')
            await expect(name).to_be_focused()
            await name.fill('新灵兽样本')
            await name.press('Enter')
            await section.get_by_role('button', name='新灵兽样本').click()
            await expect(editor.locator('.inventory-hall-note .shared-note-editor')).to_be_visible(timeout=30_000)
            new_item = next(row for row in editable.rows['lingshou'] if row['name'] == '新灵兽样本')
            assert editable.calls.index(('PUT', SNAPSHOT)) < editable.calls.index(('PUT', NOTES + new_item['id']))
            assert new_item['note_id'] == '72'
            assert next(row for row in editable.rows['lingshou'] if row['id'] == 'beast')['quality'] == 4
            content = editor.get_by_role('region', name='条目文档').locator('[contenteditable=true]').last
            async with editor.expect_response(lambda response: response.url.endswith(NOTES + new_item['id'])
                    and response.request.method == 'PUT' and '保存的灵兽文档' in response.request.post_data_json.get('content', '')):
                await content.fill('保存的灵兽文档')
            assert '保存的灵兽文档' in editable.notes[new_item['id']]['content']
            async with editor.expect_response(lambda response: response.url.endswith(SNAPSHOT) and response.request.method == 'PUT'):
                await section.get_by_role('row').filter(has_text='新灵兽样本').get_by_role('button', name='删除').click()
            await expect(section.get_by_role('button', name='新灵兽样本')).to_have_count(0)
            await expect(editor.get_by_text('点击上方条目查看文档')).to_be_visible()
            assert all(row['id'] != new_item['id'] for row in editable.rows['lingshou'])
            assert not editable.errors, editable.errors
        finally:
            await browser.close()
    print('Spirit beast inventory, lazy document editor, and list and document saves passed.')


if __name__ == '__main__':
    asyncio.run(main())
