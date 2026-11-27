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
BRIDGE = re.compile(r'/mountConfigSettings(?:-[^.]+)?\.(?:js|tsx?)(?:\?|$)')
LEGACY_RUNTIME = re.compile(r'/(?:@vue|vue|pinia|element-plus|app-shared)(?:[-_./][^?]*)?\.(?:js|tsx?)(?:\?|$)|\.vue(?:\?|$)', re.I)
KEY = 'fixture-visible-in-memory-only'
NEW_ADDRESS = 'http://new.example.invalid/v1'
NEW_MODEL = 'new-fixture-model'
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


async def attach(page, context, allowed, *, providers=PROVIDERS, is_admin=False):
    calls, chunks = [], []
    flat = dict(context['flat_items'])
    for key in ('ai-tools', 'tools.ai-config'):
        flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
    await page.add_init_script("localStorage.setItem('token', 'fixture-account-token')")
    page.on('request', lambda request: chunks.append(request.url) if BRIDGE.search(request.url) else None)
    saved_key = dict(id='key-a', label='模拟账号 Key', masked_value='•••a', is_active=True, models=[])
    user = dict(id=75, username='fixture-ai-config', nickname='模拟账号', is_superuser=is_admin)
    configs = {item['id']: dict(provider=item['id'], base_url=item['base_url'], base_urls=[], base_url_count=0,
                              preferred_model='gpt-fixture', preferred_models=['gpt-fixture'], has_api_key=True,
                              active_key_id='key-a', key_count=1, keys=[saved_key]) for item in providers}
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
            return await route.fulfill(json={'default_provider': 'fixture-a', 'items': providers})
        if suffix == 'saved-configs':
            return await route.fulfill(json={'signed_in': True, 'items': list(configs.values())})
        if suffix == 'saved-configs/fixture-a' and request.method == 'PUT':
            payload = request.post_data_json
            assert not payload.get('api_key') and not payload.get('clear_api_key')
            config = configs['fixture-a']
            address = payload.get('base_url')
            if address == '':
                config.update(base_url='', active_base_url_id=None, base_url_count=0, base_urls=[])
            elif address and not config['base_urls']:
                config.update(base_url=address, active_base_url_id='base-url-a', base_url_count=1,
                              base_urls=[dict(id='base-url-a', label='地址1', value=address, is_active=True)])
            models = payload.get('preferred_models')
            if models is not None:
                config.update(preferred_models=models, preferred_model=models[0] if models else '')
            return await route.fulfill(json=config)
        if suffix == 'app-configs':
            return await route.fulfill(json={'items': list(apps.values()), 'signed_in': True})
        if suffix.startswith('app-configs/') and request.method == 'PUT':
            item = apps[suffix.removeprefix('app-configs/')]
            item.update(request.post_data_json)
            return await route.fulfill(json=item)
        if suffix == 'status':
            assert not request.post_data_json.get('api_key')
            provider = next(item for item in providers if item['id'] == request.post_data_json['provider'])
            return await route.fulfill(json={**provider, 'provider': provider['id'], 'available': True})
        if suffix == 'saved-configs/fixture-a/keys/key-a':
            return await route.fulfill(json={**saved_key, 'plaintext_value': KEY})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket('**/api/**', lambda _: None)
    return calls, chunks, preferences


def watch_legacy_runtime(page):
    requests = []
    page.on('request', lambda request: requests.append(request.url) if LEGACY_RUNTIME.search(request.url) else None)
    return requests


async def assert_provider_writes(page):
    def saved(response):
        return response.request.method == 'PUT' and response.url.endswith('/saved-configs/fixture-a')

    await page.get_by_title('新增地址').click()
    address_dialog = page.get_by_role('dialog', name='新增地址')
    await address_dialog.get_by_role('textbox').fill(NEW_ADDRESS)
    async with page.expect_response(saved) as response:
        await address_dialog.get_by_role('button', name='保存', exact=True).click()
    write = await response.value
    assert write.ok and write.request.post_data_json['base_url'] == NEW_ADDRESS
    await expect(page.get_by_text(NEW_ADDRESS, exact=True)).to_be_visible()

    await page.get_by_title('新增模型').click()
    model_dialog = page.get_by_role('dialog', name='新增模型')
    await model_dialog.get_by_role('textbox').fill(NEW_MODEL)
    async with page.expect_response(saved) as response:
        await model_dialog.get_by_role('button', name='新增', exact=True).click()
    write = await response.value
    assert write.ok and write.request.post_data_json['preferred_models'] == ['gpt-fixture', NEW_MODEL]
    await expect(page.get_by_text(NEW_MODEL, exact=True)).to_be_visible()
    await expect(page.get_by_text(NEW_ADDRESS, exact=True)).to_be_visible()


async def assert_privacy_permission(browser, context):
    providers = [*PROVIDERS, {**PROVIDERS[0], 'id': 'ds', 'label': 'DeepSeek 官方'}]
    for is_admin in (False, True):
        page = await browser.new_page()
        calls, chunks, _ = await attach(page, context, allowed=True, providers=providers, is_admin=is_admin)
        runtime_requests = watch_legacy_runtime(page)
        await page.goto(BASE + PATH + '?view=providers&provider=ds', wait_until='domcontentloaded')
        await expect(page.get_by_text('•••a', exact=True)).to_be_visible(timeout=25000)
        privacy = page.get_by_role('heading', name='隐私翻译官')
        if is_admin:
            await expect(privacy).to_be_visible()
            await expect(page.get_by_role('button', name='生成脱敏任务')).to_be_disabled()
        else:
            await expect(privacy).to_have_count(0)
            await expect(page.get_by_label('待脱敏任务')).to_have_count(0)
        assert chunks and not runtime_requests and not any(suffix.startswith('privacy/') for _, suffix in calls)
        await page.close()


async def assert_business_bindings(browser, context):
    page = await browser.new_page()
    calls, chunks, _ = await attach(page, context, allowed=True)
    runtime_requests = watch_legacy_runtime(page)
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
            runtime_requests = watch_legacy_runtime(page)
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
            assert chunks and not runtime_requests and not any('/keys/' in suffix for _, suffix in calls)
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
            dialog = page.get_by_role('dialog', name='新增API Key')
            editor = dialog.locator('input[type=password]')
            await expect(editor).to_be_focused()
            await editor.fill('fixture-unsaved-key')
            await dialog.get_by_role('button', name='取消', exact=True).click()
            await expect(dialog).to_have_count(0)
            await assert_provider_writes(page)
            await page.get_by_title('新增API Key').click()
            await expect(editor).to_have_value('')
            await editor.fill('fixture-unsaved-key')
            await page.get_by_role('button', name='聚合查看').evaluate('button => button.click()')
            await expect(dialog).to_have_count(0)
            assert [suffix for method, suffix in calls if method == 'PUT' and suffix.startswith('saved-configs')] == [
                'saved-configs/fixture-a', 'saved-configs/fixture-a',
            ]
            await page.get_by_role('button', name='业务', exact=True).click()
            await expect(page.get_by_text('应用设置', exact=True)).to_be_visible()
            assert [('GET', 'saved-configs/fixture-a/keys/key-a')] == [call for call in calls if '/keys/' in call[1]]
            assert not runtime_requests, runtime_requests
            await page.close()

            await assert_business_bindings(browser, context)
            await assert_privacy_permission(browser, context)
            for query in ('?view=providers&provider=fixture-a', '?view=apps'):
                denied = await browser.new_page()
                calls, chunks, _ = await attach(denied, context, allowed=False)
                runtime_requests = watch_legacy_runtime(denied)
                await denied.goto(BASE + PATH + query, wait_until='domcontentloaded')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
                assert not calls and not chunks and not runtime_requests, (calls, chunks, runtime_requests)
                await denied.close()
        finally:
            await browser.close()

    print('AI configuration: React catalog, sources, business bindings, preferences, key isolation, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
