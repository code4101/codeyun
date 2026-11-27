"""Verify React resources and account-scoped configuration using synthetic data only."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/tools/ai-config'
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountConfigSettings(?:-[^.]+)?\.(?:js|ts)(?:\?|$)')
LEGACY_RUNTIME = re.compile(r'/(?:vue|pinia|element-plus|app-shared)(?:[-./][^?]*)?\.(?:js|ts)(?:\?|$)', re.I)
KEY = 'fixture-visible-in-memory-only'
PROVIDERS = [
    dict(id=id_, label=label, kind='openai_compatible', is_custom=False, sharing_mode='builtin',
         can_manage=False, configured=True, requires_api_key=True, base_url='http://example.invalid',
         default_model='gpt-fixture', models=['gpt-fixture'], supports_stream=True, supports_vision=False)
    for id_, label in [('fixture-a', '模拟来源甲'), ('fixture-b', '模拟来源乙')]
]
APPS = [
    dict(id=id_, group=group, label=label, description=description, enabled=True, provider='fixture-a',
         model='', task_models={}, updated_at=1700000000000)
    for id_, group, label, description in [
        ('note-taxonomy', '星图笔记', '笔记分类', '仅分析当前标题，并参考已有条目的标题、分类、形态、阶段后回写结果。'),
        ('codex-diary', '星图笔记', 'Codex 星图日记', '按日期读取 Codex 会话，按主题拆分后写入星图笔记节点。'),
        ('ai-git-commit', '开发工具', 'AI提交', '生成 Git 提交信息。'),
    ]
]


async def attach(page, context, allowed):
    calls, chunks = [], []
    flat = dict(context['flat_items'])
    for key in ('ai-tools', 'tools.ai-config'):
        flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
    await page.add_init_script("localStorage.setItem('token', 'fixture-account-token')")
    page.on('request', lambda request: chunks.append(request.url) if BRIDGE.search(request.url) else None)
    saved_key = dict(id='key-a', label='模拟账号 Key', masked_value='•••a', is_active=True, models=[])
    user = dict(id=75, username='fixture-ai-config', nickname='模拟账号', is_superuser=False)
    configs = [dict(provider=item['id'], base_url=item['base_url'], base_urls=[], base_url_count=0,
                    preferred_model='gpt-fixture', preferred_models=['gpt-fixture'], has_api_key=True,
                    active_key_id='key-a', key_count=1, keys=[saved_key]) for item in PROVIDERS]
    preferences = {'hidden-providers': [], 'provider-order': [], 'hidden-models': [], 'model-channel-order': {}}
    apps = {item['id']: {**item} for item in APPS}

    async def serve(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == '/api/access/context':
            subject = {**context.get('subject', {}), 'kind': 'user', 'is_authenticated': True, 'user_id': user['id']}
            return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': user['id']})
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if not path.startswith('/api/ai-chat/'):
            return await route.fulfill(json={})
        assert request.headers.get('authorization') == 'Bearer fixture-account-token'
        suffix = path.removeprefix('/api/ai-chat/')
        calls.append((request.method, suffix))
        if suffix in preferences:
            if request.method == 'PUT':
                preferences[suffix] = request.post_data_json['items']
            return await route.fulfill(json={'items': preferences[suffix]})
        if suffix == 'providers':
            return await route.fulfill(json={'default_provider': 'fixture-a', 'items': PROVIDERS})
        if suffix == 'saved-configs':
            return await route.fulfill(json={'signed_in': True, 'items': configs})
        if suffix == 'app-configs':
            return await route.fulfill(json={'items': list(apps.values()), 'signed_in': True})
        if suffix.startswith('app-configs/') and request.method == 'PUT':
            item = apps[suffix.removeprefix('app-configs/')]
            item.update(request.post_data_json)
            return await route.fulfill(json=item)
        if suffix == 'status':
            assert not request.post_data_json.get('api_key')
            provider = next(item for item in PROVIDERS if item['id'] == request.post_data_json['provider'])
            return await route.fulfill(json={**provider, 'provider': provider['id'], 'available': True})
        if suffix == 'saved-configs/fixture-a/keys/key-a':
            return await route.fulfill(json={**saved_key, 'plaintext_value': KEY})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket('**/api/**', lambda _: None)
    return calls, chunks, preferences


async def assert_business_bindings(browser, context):
    page = await browser.new_page()
    calls, chunks, _ = await attach(page, context, allowed=True)
    runtime_requests = []
    page.on('request', lambda request: runtime_requests.append(request.url) if LEGACY_RUNTIME.search(request.url) else None)
    await page.goto(BASE + PATH + '?view=apps', wait_until='domcontentloaded')
    await expect(page.get_by_role('heading', name='笔记分类')).to_be_visible(timeout=25000)
    await page.get_by_role('button', name=re.compile('星图笔记')).click()
    await expect(page.get_by_role('button', name=re.compile('Codex 星图日记'))).to_have_count(0)
    await page.get_by_role('button', name=re.compile('星图笔记')).click()
    await page.get_by_role('button', name=re.compile('Codex 星图日记')).click()

    def field(label):
        return page.get_by_role('combobox', name=label, exact=True)

    async def set_model(label, value):
        await field(label).fill(value)
        await field(label).press('Enter')
        await expect(field(label)).to_have_value(value)

    await expect(field('AI来源')).to_have_value('模拟来源甲')
    await expect(field('AI来源')).to_be_enabled()
    await set_model('模型', 'custom-default')
    await set_model('日记总结模型', 'custom-summary')
    await set_model('年度标题模型', 'custom-year')
    await field('月份标题模型').fill('unsaved-model')
    await field('月份标题模型').press('Escape')
    await expect(field('月份标题模型')).to_have_value('')
    await field('AI来源').fill('来源乙')
    await expect(page.get_by_role('option', name='模拟来源甲')).to_have_count(0)
    await page.get_by_role('option', name='模拟来源乙').click()
    await expect(field('模型')).to_have_value('')
    await expect(field('日记总结模型')).to_have_value('custom-summary')
    await expect(field('年度标题模型')).to_have_value('custom-year')
    def saved_diary(response, model):
        request = response.request
        return request.method == 'PUT' and response.url.endswith('/app-configs/codex-diary') \
            and request.post_data_json['provider'] == 'fixture-b' and request.post_data_json['model'] == model

    async with page.expect_response(lambda response: saved_diary(response, 'gpt-fixture')):
        await set_model('模型', 'gpt-fixture')
    async with page.expect_response(lambda response: saved_diary(response, '')) as response:
        await page.get_by_role('button', name='跟随首选').click()
    saved = await (await response.value).json()
    assert saved['provider'] == 'fixture-b' and saved['model'] == ''
    assert saved['task_models'] == {'summary': 'custom-summary', 'year-title': 'custom-year'}
    assert sum(method == 'PUT' for method, _ in calls) == 6
    assert not chunks and not runtime_requests and ('POST', 'status') not in calls, (chunks, runtime_requests, calls)

    groups = page.locator('.app-tree-group')
    rows = groups.first.locator('.app-tree-item')
    source = rows.first.get_by_role('button', name='拖拽调整业务顺序')
    target = rows.nth(1).get_by_role('button', name='拖拽调整业务顺序')
    await source.drag_to(target, target_position={'x': 10, 'y': 19})
    await expect(rows.first).to_contain_text('Codex 星图日记')
    await rows.first.get_by_role('button', name='拖拽调整业务顺序').press('Alt+ArrowDown')
    await expect(rows.first).to_contain_text('笔记分类')
    await groups.first.get_by_role('button', name='拖拽调整分组顺序').press('Alt+ArrowDown')
    await expect(groups.first).to_contain_text('开发工具')
    rows = groups.nth(1).locator('.app-tree-item')
    await rows.first.get_by_role('button', name='拖拽调整业务顺序').press('Alt+ArrowDown')
    await expect(rows.first).to_contain_text('Codex 星图日记')
    await page.reload(wait_until='domcontentloaded')
    await expect(groups.first).to_contain_text('开发工具')
    await expect(rows.first).to_contain_text('Codex 星图日记')
    await rows.first.get_by_role('button', name=re.compile('Codex 星图日记')).click()
    await expect(field('AI来源')).to_have_value('模拟来源乙')
    await expect(field('日记总结模型')).to_have_value('custom-summary')
    assert not chunks and not runtime_requests, (chunks, runtime_requests)
    await page.close()


async def main():
    fixture_url = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            fixture = await browser.new_page()
            response = await fixture.request.get(fixture_url + '/api/access/context')
            assert response.ok
            context = await response.json()
            await fixture.close()

            page = await browser.new_page()
            calls, chunks, preferences = await attach(page, context, allowed=True)
            await page.goto(BASE + PATH + '?keep=1#models', wait_until='domcontentloaded')
            table = page.get_by_role('table')
            row = table.get_by_role('row').filter(has=page.get_by_role('cell', name='gpt-fixture', exact=True))
            await expect(row).to_be_visible(timeout=25000)
            assert not chunks and ('POST', 'status') not in calls
            await row.get_by_role('button', name='模拟来源乙').press('Alt+ArrowLeft')
            await expect(row.get_by_role('button').first).to_have_text('模拟来源乙')
            assert preferences['model-channel-order'] == {'gpt-fixture': ['fixture-b', 'fixture-a']}
            await page.get_by_label('OpenAI 选择显示的模型').click()
            toggle = page.get_by_role('checkbox', name='gpt-fixture')
            await toggle.uncheck()
            await expect(row).to_have_count(0)
            assert preferences['hidden-models'] == ['gpt-fixture']
            await toggle.check()
            await expect(row).to_be_visible()

            await row.get_by_role('button', name='模拟来源甲').click()
            await expect(page).to_have_url(re.compile(r'/tools/ai-config\?keep=1&view=providers&provider=fixture-a#models$'))
            await expect(page.get_by_text('•••a', exact=True)).to_be_visible()
            assert chunks and not any('/keys/' in suffix for _, suffix in calls)
            await page.get_by_title('查看明文').click()
            await expect(page.get_by_text(KEY, exact=True)).to_be_visible()
            await page.get_by_title('隐藏明文').click()
            await expect(page.get_by_text(KEY, exact=True)).to_have_count(0)
            await page.get_by_title('查看明文').click()
            await expect(page.get_by_text(KEY, exact=True)).to_be_visible()
            await page.get_by_role('button', name='聚合查看').click()
            await expect(row).to_be_visible()
            await expect(page.get_by_text(KEY, exact=True)).to_have_count(0)
            await row.get_by_role('button', name='模拟来源甲').click()
            await expect(page.get_by_text('•••a', exact=True)).to_be_visible()
            await expect(page.get_by_text(KEY, exact=True)).to_have_count(0)
            assert not await page.evaluate("secret => JSON.stringify(localStorage).includes(secret)", KEY)
            await page.get_by_title('新增API Key').click()
            editor = page.locator('.el-message-box input[type=password]')
            await editor.fill('fixture-unsaved-key')
            await page.get_by_role('button', name='聚合查看').evaluate('button => button.click()')
            await expect(editor).to_have_count(0)
            assert not any(method == 'PUT' and suffix.startswith('saved-configs') for method, suffix in calls)
            await page.get_by_role('button', name='业务', exact=True).click()
            await expect(page.get_by_text('应用设置', exact=True)).to_be_visible()
            assert [('GET', 'saved-configs/fixture-a/keys/key-a')] == [call for call in calls if '/keys/' in call[1]]
            await page.close()

            await assert_business_bindings(browser, context)
            for query in ('?view=providers&provider=fixture-a', '?view=apps'):
                denied = await browser.new_page()
                calls, chunks, _ = await attach(denied, context, allowed=False)
                await denied.goto(BASE + PATH + query, wait_until='domcontentloaded')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
                assert not calls and not chunks
                await denied.close()
        finally:
            await browser.close()

    print('AI configuration: React catalog and business bindings, preferences, provider key isolation, and route denial passed')


if __name__ == '__main__':
    asyncio.run(main())
