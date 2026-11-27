"""Exercise the React chat workspace with intercepted providers and session storage."""

import asyncio
from contextlib import suppress
import json
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/tools/ai-chat'
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
VUE_RUNTIME = re.compile(r'/(?:mountChatWorkspace|startMainApp|app-shared|vue(?:-router)?|pinia|element-plus)(?:[-./_])')
PROVIDERS = [
    dict(id=id_, label=label, kind='openai_compatible', is_custom=False, sharing_mode='builtin',
         can_manage=False, configured=True, requires_api_key=False, base_url='http://example.invalid',
         default_model=model, models=[model], supports_stream=stream, supports_vision=vision)
    for id_, label, model, stream, vision in [('pool-a', '模拟甲', 'alpha', True, True), ('pool-b', '模拟乙', 'beta', False, False)]
]


async def attach(page, context, providers=PROVIDERS, *, allowed=True, chat=None, sessions=None):
    flat = dict(context['flat_items'])
    for key in ('ai-tools', 'tools.ai-chat', 'tools.ai-config'):
        flat[key] = {**flat[key], 'effective_value': True, 'visible': True}
    if not allowed:
        flat['tools.ai-chat'] = {**flat['tools.ai-chat'], 'effective_value': False, 'visible': False}
    unexpected = []

    async def serve(route):
        request = route.request
        path = urlsplit(request.url).path
        signed_in = request.headers.get('authorization') == 'Bearer chat-fixture-token'
        if path == '/api/access/context':
            subject = {**context['subject'], 'is_authenticated': signed_in,
                       'kind': 'user' if signed_in else 'anonymous', 'user_id': 467 if signed_in else None}
            return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 467 if signed_in else None})
        if path == '/api/auth/me' and signed_in:
            return await route.fulfill(json={'id': 467, 'username': 'chat-fixture', 'nickname': '', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/ai-chat/providers':
            return await route.fulfill(json={'default_provider': providers[0]['id'] if providers else '', 'items': providers})
        if path == '/api/ai-chat/status':
            provider = next((item for item in providers if item['id'] == request.post_data_json['provider']), None)
            if provider:
                return await route.fulfill(json={**provider, 'provider': provider['id'], 'available': True, 'error': ''})
        if path == '/api/ai-chat/saved-configs' and signed_in:
            return await route.fulfill(json={'items': []})
        if path == '/api/ai-chat/sessions' and signed_in:
            snapshot = sessions if sessions is not None else {'active_session_id': None, 'items': []}
            if request.method == 'PUT':
                snapshot.update(request.post_data_json)
            return await route.fulfill(json={'signed_in': True, **snapshot})
        if path in ('/api/ai-chat/chat', '/api/ai-chat/chat-stream') and chat:
            return await chat(route, signed_in)
        if '/api/ai-chat/' in path:
            unexpected.append(path)
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket('**/api/**', lambda _: None)
    return unexpected


async def verify_pool(browser, context):
    page = await browser.new_page()
    unexpected = await attach(page, context)
    await page.goto(BASE + PAGE, wait_until='domcontentloaded')
    await expect(page.get_by_text('还没有加入模型。', exact=False)).to_be_visible()
    pool = page.locator('.control-panel')
    await pool.get_by_role('button', name='添加', exact=True).click()
    search = pool.get_by_role('searchbox', name='搜索模型')
    await expect(search).to_be_focused()
    await search.fill('找不到的模型')
    await expect(pool.get_by_text('没有匹配的模型')).to_be_visible()
    await expect(pool.get_by_role('button', name='添加', exact=True)).to_be_disabled()
    await search.fill('ALPHA 模拟甲')
    await expect(pool.get_by_role('combobox')).to_have_value('pool-a::alpha')
    await pool.get_by_role('button', name='添加', exact=True).click()
    rows = pool.get_by_role('list', name='已选模型').get_by_role('listitem')
    await expect(rows.first).to_have_attribute('data-model-id', 'pool-a::alpha')
    await expect(rows.first.get_by_text('流式输出')).to_be_visible()

    await pool.get_by_role('button', name='添加', exact=True).click()
    await pool.get_by_role('combobox').select_option('pool-b::beta')
    await pool.get_by_role('button', name='添加', exact=True).click()
    await expect(rows.nth(1).get_by_text('整段返回')).to_be_visible()
    await expect(rows.nth(1).get_by_text('仅文本')).to_be_visible()
    await rows.nth(1).get_by_role('button', name=re.compile('调整.*顺序')).press('ArrowUp')
    await expect(rows.first).to_have_attribute('data-model-id', 'pool-b::beta')

    handle = await rows.first.get_by_role('button', name=re.compile('调整.*顺序')).bounding_box()
    target = await rows.nth(1).bounding_box()
    await page.mouse.move(handle['x'] + handle['width'] / 2, handle['y'] + handle['height'] / 2)
    await page.mouse.down()
    await page.mouse.move(target['x'] + target['width'] / 2, target['y'] + target['height'] / 2, steps=6)
    await page.mouse.up()
    await expect(rows.first).to_have_attribute('data-model-id', 'pool-a::alpha')
    await page.reload(wait_until='domcontentloaded')
    await expect(rows.first).to_have_attribute('data-model-id', 'pool-a::alpha')
    await expect(rows.nth(1)).to_have_attribute('data-model-id', 'pool-b::beta')
    await rows.first.get_by_role('button', name=re.compile('移除.*alpha')).click()
    await expect(rows.first).to_have_attribute('data-model-id', 'pool-b::beta')
    assert not unexpected, unexpected
    await page.close()


async def verify_composer(browser, context):
    calls = []

    async def chat(route, signed_in):
        assert not signed_in
        payload = route.request.post_data_json
        calls.append(payload)
        model = payload['model']
        if model == 'alpha':
            body = '\n'.join(json.dumps(event) for event in [
                {'type': 'delta', 'delta': '模拟流式', 'model': model},
                {'type': 'done', 'content': '模拟流式回复<img src="data:,x" onerror="window.chatInjected = true">', 'model': model},
            ])
            return await route.fulfill(content_type='application/x-ndjson', body=body)
        return await route.fulfill(json={'content': '模拟整段回复', 'model': model})

    page = await browser.new_page()
    unexpected = await attach(page, context, chat=chat)
    legacy = []
    page.on('request', lambda request: legacy.append(request.url)
            if VUE_RUNTIME.search(request.url) and not urlsplit(request.url).path.endswith('.css') else None)
    await page.goto(BASE + PAGE, wait_until='domcontentloaded')
    pool = page.locator('.control-panel')
    await pool.get_by_role('button', name='添加', exact=True).click()
    await pool.get_by_role('button', name='添加', exact=True).click()
    prompt = page.get_by_role('textbox', name='输入问题')
    await prompt.fill('模拟提问')
    await prompt.press('Shift+Enter')
    await expect(prompt).to_have_value('模拟提问\n')
    await prompt.dispatch_event('keydown', {'key': 'Enter', 'isComposing': True})
    assert not calls, calls
    picker = page.locator('.composer-panel input[type=file]')
    await picker.set_input_files([
        {'name': name, 'mimeType': 'text/plain', 'buffer': b'fixture-not-an-image'}
        for name in ('说明甲.txt', '说明乙.txt')
    ])
    await expect(page.get_by_text('说明甲.txt 不是图片，已跳过')).to_be_visible()
    await expect(page.get_by_text('说明乙.txt 不是图片，已跳过')).to_be_visible()
    await picker.set_input_files({
        'name': '模拟附件.png', 'mimeType': 'image/png', 'buffer': b'fixture-image',
    })
    await expect(page.get_by_role('button', name='移除图片 模拟附件.png')).to_be_visible()
    await expect(page.get_by_role('button', name='发送', exact=True)).to_be_enabled()
    await prompt.press('Enter')
    await expect(page.locator('.response-detail-panel')).to_contain_text('模拟流式回复')
    await expect(page.locator('.response-detail-panel img')).not_to_have_attribute('onerror', re.compile('.+'))
    assert await page.evaluate('window.chatInjected !== true')
    assert calls[0]['messages'][-1]['images'][0]['name'] == '模拟附件.png'
    assert calls[0]['messages'][-1]['content'] == '模拟提问'
    await expect(prompt).to_have_value('')
    await expect(page.get_by_role('button', name='移除图片 模拟附件.png')).to_have_count(0)
    await page.get_by_role('button', name='对战', exact=True).click()
    await expect(page.get_by_role('button', name='对战', exact=True)).to_have_attribute('aria-pressed', 'true')
    await expect(page.get_by_text('对战记分')).to_be_visible()
    await pool.get_by_role('button', name=re.compile('移除.*alpha')).click()
    await pool.get_by_role('button', name='添加', exact=True).click()
    await pool.get_by_role('combobox').select_option('pool-b::beta')
    await pool.get_by_role('button', name='添加', exact=True).click()
    await expect(page.get_by_role('button', name='添加图片')).to_be_disabled()
    await prompt.fill('模拟再问')
    await page.get_by_role('button', name='发送', exact=True).click()
    await expect(page.locator('.battle-grid').get_by_text('模拟整段回复', exact=True)).to_be_visible()
    assert [payload['model'] for payload in calls] == ['alpha', 'beta']
    assert not unexpected, unexpected
    assert not legacy, legacy
    await page.close()


async def verify_sessions(browser, context):
    stored = {'active_session_id': None, 'items': []}

    async def chat(route, signed_in):
        assert signed_in
        return await route.fulfill(content_type='application/x-ndjson',
                                   body='{"type":"done","content":"历史回复","model":"alpha"}')

    page = await browser.new_page()
    try:
        await page.add_init_script("localStorage.setItem('token', 'chat-fixture-token')")
        unexpected = await attach(page, context, chat=chat, sessions=stored)
        await page.goto(BASE + PAGE, wait_until='domcontentloaded')
        add = page.locator('.control-panel').get_by_role('button', name='添加', exact=True)
        await add.click()
        await add.click()
        prompt = page.get_by_role('textbox', name='输入问题')
        await prompt.fill('历史提问')
        await page.get_by_role('button', name='发送', exact=True).click()
        await expect(page.locator('.response-detail-panel')).to_contain_text('历史回复')
        await page.get_by_role('button', name='对战', exact=True).click()
        await page.get_by_role('button', name='投给它').click()
        await expect(page.get_by_text('已投票 1 轮')).to_be_visible()
        history = page.locator('.history-panel-card')
        entry = history.locator('.chat-history-card').filter(has_text='历史提问')
        await history.get_by_role('button', name='新建', exact=True).click()
        await expect(page.get_by_text('还没有会话内容。', exact=False)).to_be_visible()

        def draft_saved(response):
            request = response.request
            return (request.method == 'PUT' and urlsplit(response.url).path == '/api/ai-chat/sessions'
                    and any(item.get('draft') == '待恢复草稿' for item in request.post_data_json['items']))

        async with page.expect_response(draft_saved):
            await prompt.fill('待恢复草稿')
        await page.reload(wait_until='domcontentloaded')
        await expect(prompt).to_have_value('待恢复草稿')
        await entry.get_by_role('button', name=re.compile('历史提问')).click()
        await expect(page.locator('.battle-grid')).to_contain_text('历史回复')
        await expect(page.get_by_text('已投票 1 轮')).to_be_visible()
        await entry.get_by_role('button', name='删除').click()
        dialog = page.get_by_role('dialog', name='删除历史会话')
        await dialog.get_by_role('button', name='取消').click()
        await expect(entry).to_be_visible()
        await entry.get_by_role('button', name='删除').click()
        async with page.expect_response(lambda response: urlsplit(response.url).path == '/api/ai-chat/sessions'
                                        and response.request.method == 'PUT'
                                        and all(item['title'] != '历史提问' for item in response.request.post_data_json['items'])):
            await dialog.get_by_role('button', name='删除').click()
        await expect(entry).to_have_count(0)
        await expect(prompt).to_have_value('待恢复草稿')
        assert not unexpected, unexpected
    finally:
        await page.close()


async def verify_access_and_logout(browser, context):
    denied = await browser.new_page()
    workflow_reads = []
    denied.on('request', lambda request: workflow_reads.append(request.url) if '/api/ai-chat/' in request.url else None)
    await attach(denied, context, allowed=False)
    await denied.goto(BASE + PAGE, wait_until='domcontentloaded')
    await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
    assert not workflow_reads, workflow_reads
    await denied.close()

    started, release, aborted = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def chat(route, signed_in):
        assert signed_in, 'old workspace sent a new request after logout'
        started.set()
        await release.wait()
        with suppress(Error):
            await route.fulfill(content_type='application/x-ndjson', body='{"type":"done","content":"迟到回复","model":"alpha"}')

    page = await browser.new_page()
    await page.add_init_script("if (!sessionStorage.getItem('chat-fixture-ready')) { localStorage.setItem('token', 'chat-fixture-token'); sessionStorage.setItem('chat-fixture-ready', '1') }")
    await attach(page, context, chat=chat)
    page.on('requestfailed', lambda request: aborted.set() if '/api/ai-chat/chat-stream' in request.url else None)
    try:
        await page.goto(BASE + PAGE, wait_until='domcontentloaded')
        pool = page.locator('.control-panel')
        await pool.get_by_role('button', name='添加', exact=True).click()
        await pool.get_by_role('button', name='添加', exact=True).click()
        await page.get_by_role('textbox', name='输入问题').fill('账号内提问')
        await expect(page.get_by_role('button', name='发送', exact=True)).to_be_enabled()
        await page.get_by_role('button', name='发送', exact=True).click()
        await asyncio.wait_for(started.wait(), 5)
        await page.get_by_role('button', name='账号：chat-fixture').click()
        await page.get_by_role('menuitem', name='退出登录').click()
        await asyncio.wait_for(aborted.wait(), 5)
        release.set()
        await page.goto(BASE + PAGE, wait_until='domcontentloaded')
        await expect(page.get_by_role('textbox', name='输入问题')).to_be_visible()
        await expect(page.get_by_text('账号内提问', exact=True)).to_have_count(0)
        await expect(page.get_by_text('迟到回复', exact=True)).to_have_count(0)
    finally:
        release.set()
        await page.close()


async def main():
    fixtures = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            setup = await browser.new_page()
            response = await setup.request.get(fixtures + '/api/access/context')
            assert response.ok
            context = await response.json()
            await setup.close()
            await verify_pool(browser, context)
            await verify_composer(browser, context)
            await verify_sessions(browser, context)
            await verify_access_and_logout(browser, context)
            empty = await browser.new_page()
            await attach(empty, context, [])
            await empty.goto(BASE + PAGE, wait_until='domcontentloaded')
            await expect(empty.get_by_text('还没有可用的聊天模型。')).to_be_visible()
            await empty.get_by_role('button', name='前往配置').click()
            await expect(empty).to_have_url(BASE + '/tools/ai-config')
        finally:
            await browser.close()
    print('React AI chat: model pool, composer, replies, history, draft recovery, voting, sanitizer, permission denial and logout passed')


if __name__ == '__main__':
    asyncio.run(main())
