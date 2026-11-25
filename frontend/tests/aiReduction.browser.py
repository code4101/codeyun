"""Run against Vite or the published site using synthetic documents and model responses."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/tools/ai-reduction?ui=2'
API = '/api/reduction-documents'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def document(identity, title, status='uploaded'):
    return {'id': str(identity), 'title': title, 'status': status, 'original_filename': f'doc-{identity}.txt',
            'source_char_count': 33, 'size_bytes': 33, 'latest_summary': '', 'run_count': int(status == 'indexed')}


def run(identity, status, summary=''):
    return {'id': f'run-{identity}', 'document_id': str(identity), 'status': status, 'top_summary': summary,
            'provider': 'ollama', 'model': 'qwen3.5:4b-instruct', 'completed_chunk_count': 2,
            'source_unit_count': 3, 'estimated_level_count': 2, 'current_level_index': 0, 'current_level_chunk_count': 4,
            'current_level_completed_chunk_count': 2, 'level_count': 2, 'node_count': 6}


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    docs = {1: document(1, '第一份资料'), 2: document(2, '第二份资料', 'indexed')}
    runs = {2: run(2, 'completed', '第二份的既有摘要')}
    slow, release_slow = asyncio.Event(), asyncio.Event()
    indexed, release_index = asyncio.Event(), asyncio.Event()
    hold_list, pending_list, release_list = asyncio.Event(), asyncio.Event(), asyncio.Event()
    query_payloads, aborted, requests = [], [], []

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await page.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()

            async def policy(target, allowed):
                items = dict(context['flat_items'])
                items['ai-tools'] = {**items['ai-tools'], 'effective_value': True, 'visible': True}
                items['tools.ai-reduction'] = {**items['tools.ai-reduction'], 'effective_value': allowed, 'visible': allowed}
                subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 7}
                await target.add_init_script("localStorage.setItem('token','reduction-fixture');")
                await target.route_web_socket('**/api/access/context/events', lambda _: None)
                await target.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
                await target.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 7}))
                await target.route('**/api/auth/me', lambda route: route.fulfill(json={'id': 7, 'username': 'reduction-fixture', 'is_superuser': False}))
                await target.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))

            await policy(page, True)
            await page.route('**/api/ai-chat/providers', lambda route: route.fulfill(json={'default_provider': 'ollama', 'items': [
                {'id': 'ollama', 'label': '本地模型', 'base_url': 'http://default.invalid', 'default_model': 'qwen3.5:4b', 'models': ['qwen3.5:4b']},
            ]}))
            await page.route('**/api/ai-chat/saved-configs', lambda route: route.fulfill(json={'signed_in': True, 'items': [
                {'provider': 'ollama', 'base_url': 'http://configured.invalid', 'preferred_models': ['qwen3.5:4b'], 'has_api_key': True},
            ]}))

            async def service(route):
                path = urlsplit(route.request.url).path.removeprefix(API)
                if not path:
                    if hold_list.is_set():
                        pending_list.set()
                        await release_list.wait()
                    try:
                        return await route.fulfill(json={'items': list(docs.values())})
                    except Error:
                        if not hold_list.is_set():
                            raise
                        return
                if path == '/upload':
                    assert route.request.method == 'POST' and 'multipart/form-data' in route.request.headers['content-type']
                    docs[3] = document(3, '上传的资料')
                    return await route.fulfill(json=docs[3])
                identity = int(path.split('/')[1])
                if path.endswith('/index'):
                    assert route.request.post_data_json == {'provider': 'ollama', 'base_url': 'http://configured.invalid', 'model': 'qwen3.5:4b-instruct'}
                    runs[identity] = run(identity, 'running')
                    indexed.set()
                    await release_index.wait()
                    runs[identity] = run(identity, 'completed', '归纳后的摘要')
                    docs[identity] = document(identity, '第一份资料', 'indexed')
                    return await route.fulfill(json={'document': docs[identity], 'run': runs[identity],
                        'result': {'topic': '归纳主题', 'summary': '归纳后的摘要', 'keywords': ['例子'], 'possible_questions': ['示例问题']},
                        'reduction': {'run_id': 'run-1', 'level_count': 2, 'node_count': 6}})
                if path.endswith('/query'):
                    query_payloads.append(route.request.post_data_json)
                    return await route.fulfill(json={'query_id': 'q', 'document_id': str(identity), 'run_id': 'run-1', 'answer': '示例回答',
                        'summary': '问答摘要', 'matched_nodes': [{'node_id': 'one', 'topic': '命中示例', 'summary': '节点正文', 'score': .9}],
                        'follow_up_questions': ['继续问']})
                if route.request.method == 'DELETE':
                    del docs[identity]
                    return await route.fulfill(json={'ok': True, 'document_id': str(identity)})
                if identity == 1 and not slow.is_set():
                    slow.set()
                    await release_slow.wait()
                latest = runs.get(identity)
                try:
                    return await route.fulfill(json={'document': docs[identity], 'latest_run': latest,
                        'active_run': latest if latest and latest['status'] == 'completed' else None})
                except Error:
                    if identity != 1:
                        raise

            await page.route(re.compile(re.escape(BASE + API) + r'(?:/.*)?$'), service)
            page.on('requestfailed', lambda request: aborted.append(request.url))
            page.on('request', lambda request: requests.append(request.url))
            await page.goto(BASE + PATH, wait_until='commit')
            await verify_workspace(page, slow, release_slow, indexed, release_index, query_payloads, aborted)
            assert not any(LEGACY.search(url) for url in requests)
            await page.set_viewport_size({'width':1280, 'height':850})
            refresh = page.get_by_role('button', name='刷新', exact=True)
            await expect(refresh).to_be_enabled()
            hold_list.set()
            await refresh.click()
            await asyncio.wait_for(pending_list.wait(), timeout=8)
            await page.get_by_role('button', name='账号：reduction-fixture').click()
            await page.get_by_role('menuitem', name='退出登录').click()
            await expect(page.locator('.ai-reduction-page')).to_have_count(0)
            release_list.set()
            await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
            assert any(url.endswith(API) for url in aborted)

            denied = await browser.new_page()
            protected = []
            denied.on('request', lambda request: protected.append(request.url) if API in request.url or '/api/ai-chat/' in request.url else None)
            await policy(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not protected
        finally:
            release_slow.set()
            release_index.set()
            release_list.set()
            await browser.close()
    print('AI reduction upload, indexing, questions, deletion, stale document isolation and permissions passed')


async def verify_workspace(page, slow, release_slow, indexed, release_index, query_payloads, aborted):
    await expect(page.get_by_role('heading', name='AI归纳')).to_be_visible(timeout=25000)
    await asyncio.wait_for(slow.wait(), timeout=12)
    directory = page.get_by_role('region', name='文档列表')
    active = page.get_by_role('region', name='当前文档')
    summary = page.get_by_role('region', name='全局摘要')
    await directory.get_by_role('button', name=re.compile(r'^第二份资料')).click()
    await expect(summary.get_by_text('第二份的既有摘要')).to_be_visible()
    release_slow.set()
    await expect(active.get_by_role('heading', name='第二份资料')).to_be_visible()
    assert any(url.endswith(API + '/1') for url in aborted)

    await directory.get_by_role('button', name=re.compile(r'^第一份资料')).click()
    await expect(page.get_by_role('combobox', name='模型', exact=True)).to_have_value('qwen3.5:4b-instruct')
    await page.get_by_role('button', name='开始归纳').click()
    await asyncio.wait_for(indexed.wait(), timeout=8)
    progress = active.get_by_role('progressbar', name='本层归纳进度')
    await expect(progress).to_have_attribute('value', '2', timeout=8000)
    release_index.set()
    await expect(summary.get_by_text('归纳后的摘要')).to_be_visible()
    await expect(summary.get_by_role('heading', name='归纳主题')).to_be_visible()
    await summary.get_by_role('button', name='示例问题').click()
    question = page.get_by_role('textbox', name='问题', exact=True)
    await expect(question).to_have_value('示例问题')
    await page.get_by_role('button', name='提问', exact=True).click()
    await expect(page.get_by_text('示例回答', exact=True)).to_be_visible()
    assert query_payloads[-1] == {'provider': 'ollama', 'base_url': 'http://configured.invalid',
        'model': 'qwen3.5:4b-instruct', 'query': '示例问题', 'run_id': 'run-1'}
    await page.get_by_role('button', name='继续问').click()
    await expect(question).to_have_value('继续问')

    await page.locator('input[type=file]').set_input_files({'name':'fixture.txt', 'mimeType':'text/plain', 'buffer':b'fixture text'})
    await expect(active.get_by_role('heading', name='上传的资料')).to_be_visible()
    await expect(page.get_by_text('示例回答', exact=True)).to_have_count(0)
    await expect(question).to_have_value('')
    await page.set_viewport_size({'width':390,'height':780})
    assert await page.locator('.ai-reduction-page').evaluate('el => el.scrollWidth <= el.clientWidth')
    title = directory.get_by_role('button', name=re.compile(r'^上传的资料')).locator('strong')
    assert await title.evaluate('el => el.clientWidth >= 85 && el.getBoundingClientRect().height < 55')
    delete = directory.get_by_role('button', name='删除 上传的资料')
    await delete.click()
    dialog = page.get_by_role('dialog', name='删除文本资产')
    await expect(dialog.get_by_role('button', name='取消')).to_be_focused()
    await page.keyboard.press('Escape')
    await expect(delete).to_be_visible()
    await delete.click()
    await dialog.get_by_role('button', name='删除', exact=True).click()
    await expect(delete).to_have_count(0)


if __name__ == '__main__':
    asyncio.run(main())
