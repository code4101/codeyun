"""Exercise the React Rime route with intercepted permissions and device APIs."""
import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/rime-context'
KEY = 'cluster.rime-context'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
CORPUS = re.compile(r'/(?:CorpusWorkspace|mountCorpus)(?:-[^.]+)?\.(?:tsx?|js)(?:\?|$)')


class Fixture:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.calls = []
        self.chunks = []
        self.device_reads = 0
        self.config = {'max_candidates': 8, 'enable_perf_debug': False, 'commit_capture_mode': 'memory_only'}
        self.weights = {'采用': 3, '才用': 1}
        self.article_text = '原始语料'
        self.article_enabled = True
        self.saved_versions = []
        self.article_failures = 0
        self.article_writing = asyncio.Event()
        self.article_release = asyncio.Event()
        self.article_release.set()
        self.imported = {}
        self.index_rows = None
        self.index_queries = []
        self.index_started = asyncio.Event()
        self.index_release = asyncio.Event()
        self.index_release.set()
        self.article_saved = asyncio.Event()
        self.compare_started = asyncio.Event()
        self.compare_release = asyncio.Event()
        self.compare_release.set()

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'rime-runtime-fixture')")
        await page.route(API, self.serve)
        await page.route_web_socket(API, lambda _: None)
        page.on('request', lambda request: self.chunks.append(request.url) if CORPUS.search(request.url) else None)

    async def serve(self, route):
        path = urlsplit(route.request.url).path
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 49, 'username': 'rime-fixture', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context':
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 49, 'is_superuser': False},
                'effective_keys': [KEY] if self.allowed else [],
                'flat_items': {KEY: {'visible': self.allowed, 'effective_value': self.allowed}},
            })
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': 49})
        if path == '/api/devices/':
            self.device_reads += 1
            return await route.fulfill(json=[
                {'id': 'local-fixture', 'device_id': 'local-host', 'name': '本机', 'mode': 'local'},
                {'id': 'remote-fixture', 'device_id': 'remote-host', 'name': '远程', 'mode': 'remote'},
            ])
        match = re.fullmatch(r'/api/device-entries/([^/]+)/rime/context-prediction/(.*)', path)
        if not match:
            return await route.fulfill(status=404, json={})
        entry, endpoint = match.groups()
        method = route.request.method
        payload = route.request.post_data_json if route.request.post_data else None
        self.calls.append((entry, endpoint, method, payload))
        data = dict(available=True, status='ready', message='', rime_dir=f'C:/{entry}', config=self.config,
                    sections={}, recent_queries=[], runtime={}, files=[])
        if endpoint == 'runtime-config':
            if method == 'PATCH':
                self.config.update(payload['config'])
            return await route.fulfill(json={**data, 'config': self.config, 'missing_keys': [], 'fields': {
                'max_candidates': {'type': 'int', 'label': '候选数量', 'min': 1, 'max': 30},
                'enable_perf_debug': {'type': 'bool', 'label': '开启性能调试'},
                'commit_capture_mode': {'type': 'enum', 'label': '捕捉模式', 'values': ['hook_only', 'memory_only']},
            }})
        if endpoint == 'performance/reset':
            return await route.fulfill(json={**data, 'message': '模拟清零完成', 'status': 'empty'})
        if endpoint == 'performance':
            return await route.fulfill(json={**data, 'sections': {
                'translator_total': {'count': 6, 'total_ms': 18, 'avg_ms': 3, 'max_ms': 6, 'last_ms': 2},
            }})
        if self.index_rows is not None and endpoint in {'tree', 'tree/refresh', 'candidates'}:
            if endpoint == 'tree':
                self.index_queries.append(urlsplit(route.request.url).query)
                self.index_started.set()
                await self.index_release.wait()
            if endpoint == 'candidates':
                original = (payload.get('original_context', payload['context']),
                            payload.get('original_prefix', payload['prefix']),
                            payload.get('original_candidate', payload['candidate']))
                self.index_rows = [row for row in self.index_rows
                                   if (row['context'], row['prefix'], row['candidate']) != original]
                if method == 'PATCH':
                    self.index_rows.append({key: payload[key] for key in ['context', 'prefix', 'candidate', 'weight']})
            return await route.fulfill(json={**data, 'rows': self.index_rows,
                                            'summary': {'row_count': len(self.index_rows), 'context_count': 2,
                                                        'prefix_count': 2, 'candidate_count': len(self.index_rows)}})
        if endpoint == 'tree':
            return await route.fulfill(json={**data, 'available': False, 'message': '模拟预测索引', 'rows': []})
        article = {'id': 'fixture-article', 'title': '测试语料草稿', 'enabled': self.article_enabled, 'source_type': 'imported_article',
                   'source_label': '测试', 'status': 'ready', 'row_count': 1, 'char_count': len(self.article_text),
                   'content_hash': 'fixture', 'extractor_version': 1, 'created_at': 1, 'updated_at': 1, 'processed_at': 1}
        if endpoint == 'articles' and method == 'POST':
            item_id = f'imported-{len(self.imported) + 1}'
            self.imported[item_id] = {**article, 'id': item_id, 'title': payload.get('title') or payload['content'],
                                      'source_type': payload['source_type'], 'enabled': payload['enabled']}
        if endpoint == 'articles/fixture-article' and method == 'PATCH':
            self.article_enabled = payload['enabled']
            article['enabled'] = self.article_enabled
        if endpoint.startswith('articles/imported-') and method == 'DELETE':
            del self.imported[endpoint.split('/')[1]]
        if endpoint == 'articles' or (method in {'PATCH', 'DELETE'} and endpoint.startswith('articles/')):
            return await route.fulfill(json={**data, 'summary': {
                'article_count': 1, 'enabled_count': 1, 'contribution_count': 1,
            }, 'articles': [article, *self.imported.values()]})
        if endpoint == 'articles/fixture-article/content':
            if method != 'GET':
                self.article_writing.set()
                await self.article_release.wait()
                if self.article_failures:
                    self.article_failures -= 1
                    return await route.fulfill(status=400, json={'detail': '模拟保存失败'})
                self.article_text = payload['content']
                self.saved_versions.append(self.article_text)
                self.article_saved.set()
            return await route.fulfill(json={**data, 'article': article, 'content': self.article_text, 'pagination': {
                'page': 1, 'page_size': 2000, 'total': 1, 'total_pages': 1, 'start_index': 1,
                'end_index': 1, 'has_prev': False, 'has_next': False,
            }})
        if endpoint in {'weight-compare', 'weight-compare/adjust'}:
            if endpoint == 'weight-compare':
                self.compare_started.set()
                await self.compare_release.wait()
            if endpoint.endswith('/adjust'):
                self.weights[payload['candidate']] = payload['weight']
            items = [{
                'input': word, 'candidate': word, 'pinyin': 'caiyong', 'default_pinyin': 'caiyong',
                'total_weight': self.weights.get(word, 0), 'exact_prefix_weight': self.weights.get(word, 0),
                'row_count': 1, 'rows': [],
                'prefixes': [{'key': 'caiyong', 'weight': self.weights.get(word, 0), 'row_count': 1}],
                'contexts': [{'key': '__global', 'weight': self.weights.get(word, 0), 'row_count': 1}], 'comments': [],
            } for word in payload['candidates']]
            return await route.fulfill(json={**data, 'source': payload['source'], 'items': items, 'summary': {
                'candidate_count': len(items), 'matched_count': len(items), 'row_count': len(items),
            }})
        return await route.fulfill(status=404, json={})


def seed_index(fixture):
    fixture.index_rows = [
        {'context': '测试 前文', 'prefix': 'caiyong', 'candidate': '采用', 'weight': 8},
        {'context': '测试 前文', 'prefix': 'caiyong', 'candidate': '才用', 'weight': 3},
        {'context': '__global', 'prefix': 'kaishi', 'candidate': '开始', 'weight': 6},
    ]


async def verify_runtime(browser):
    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    await page.goto(BASE + PATH + '?entry_id=remote-fixture&view=config&preserve=1')
    form = page.get_by_role('table', name='小狼毫运行配置')
    await expect(form).to_be_visible(timeout=25000)
    count = page.get_by_role('spinbutton', name='候选数量')
    await expect(count).to_have_value('8')
    await count.fill('11')
    await page.get_by_role('button', name='恢复', exact=True).click()
    await expect(count).to_have_value('8')
    await count.fill('12')
    await form.get_by_role('combobox', name='捕捉模式').select_option('hook_only')
    await page.get_by_role('button', name='保存配置').click()
    await expect(page.get_by_text('运行配置已保存并已重新部署')).to_be_visible()
    assert fixture.config['max_candidates'] == 12 and fixture.config['commit_capture_mode'] == 'hook_only'
    await page.get_by_role('button', name='性能调试', exact=True).click()
    await expect(page.get_by_role('table', name='小狼毫输入阶段性能统计')).to_be_visible(timeout=15000)
    await expect(page).to_have_url(re.compile(r'entry_id=remote-fixture.*view=perf.*preserve=1'))
    await page.get_by_role('switch', name='调试', exact=True).click()
    await expect(page.get_by_text('性能调试已开启并重新部署')).to_be_visible()
    count_before = sum(call[1] == 'performance' for call in fixture.calls)
    for _ in range(40):
        if sum(call[1] == 'performance' for call in fixture.calls) > count_before:
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError('Enabled performance polling did not refresh')
    await page.get_by_role('button', name='清零', exact=True).click()
    await expect(page.get_by_role('status').filter(has_text='模拟清零完成')).to_be_visible()
    assert not fixture.chunks
    assert {call[0] for call in fixture.calls} == {'remote-fixture'}

    await page.get_by_role('button', name='预测索引', exact=True).click()
    await expect(page.get_by_text('模拟预测索引')).to_be_visible(timeout=15000)
    assert not fixture.chunks
    awaiting = sum(call[1] == 'performance' for call in fixture.calls)
    await page.wait_for_timeout(2800)
    assert sum(call[1] == 'performance' for call in fixture.calls) == awaiting
    await page.close()


async def verify_prediction_index(browser):
    page = await browser.new_page()
    fixture = Fixture()
    seed_index(fixture)
    await fixture.attach(page)
    scripts = []
    page.on('request', lambda request: scripts.append(urlsplit(request.url).path) if request.resource_type == 'script' else None)
    try:
        await page.goto(BASE + PATH + '?entry_id=remote-fixture&view=index', wait_until='commit')
        table = page.get_by_role('table', name='预测候选词')
        await expect(table).to_be_visible(timeout=25000)
        assert not fixture.chunks
        assert not [path for path in scripts if not path.endswith('.css')
                    and re.search(r'(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus', path, re.I)], scripts
        await expect(table.get_by_role('button', name='删除候选词')).to_have_count(0)
        search = page.get_by_role('searchbox', name='筛选')
        await search.fill('才用')
        await expect(table.get_by_text('采用', exact=True)).to_have_count(0)
        await expect(table.get_by_text('才用', exact=True)).to_be_visible()
        await page.get_by_role('group', name='索引查看方式').get_by_role('button', name='明细').click()
        await table.get_by_role('row').filter(has_text='才用').dblclick()
        edit = page.get_by_role('dialog', name='修改候选词')
        await expect(edit).to_be_visible()
        await edit.get_by_role('textbox', name='候选词').fill('新候选')
        await edit.get_by_role('spinbutton', name='权重').fill('0')
        await edit.get_by_role('button', name='保存').click()
        await expect(edit.get_by_role('alert')).to_have_text('权重必须大于 0')
        assert not any(call[2] == 'PATCH' for call in fixture.calls)
        await edit.get_by_role('spinbutton', name='权重').fill('4')
        await edit.get_by_role('button', name='保存').click()
        await expect(edit).to_have_count(0)
        await expect(page.get_by_role('status').filter(has_text='候选词已修改')).to_be_visible()
        await search.fill('新候选')
        await expect(table.get_by_text('新候选', exact=True)).to_be_visible()
        patch = next(call for call in fixture.calls if call[2] == 'PATCH')
        assert patch == ('remote-fixture', 'candidates', 'PATCH', {
            'original_context': '测试 前文', 'original_prefix': 'caiyong', 'original_candidate': '才用',
            'context': '测试 前文', 'prefix': 'caiyong', 'candidate': '新候选', 'weight': 4,
        })
        await table.get_by_role('button', name='删除候选词').click()
        delete = page.get_by_role('dialog', name='删除候选词')
        await delete.get_by_role('button', name='取消').click()
        assert not any(call[2] == 'DELETE' for call in fixture.calls)
        await table.get_by_role('button', name='删除候选词').click()
        await delete.get_by_role('button', name='删除', exact=True).click()
        await expect(page.get_by_role('status').filter(has_text='候选词已删除')).to_be_visible()
        assert not any(row['candidate'] == '新候选' for row in fixture.index_rows)
        await expect(page.get_by_text('没有匹配项')).to_be_visible()
        await search.fill('')
        await page.get_by_role('button', name='更新预测索引').click()
        await expect(page.get_by_role('status').filter(has_text='预测索引已更新')).to_be_visible()

        fixture.index_started.clear()
        fixture.index_release.clear()
        await page.get_by_role('combobox', name='索引').select_option('hot')
        await asyncio.wait_for(fixture.index_started.wait(), timeout=10)
        async with page.expect_event('requestfailed', predicate=lambda request: '/tree?' in request.url):
            await page.get_by_role('button', name='权重对比', exact=True).click()
        fixture.index_release.set()
        await page.get_by_role('button', name='预测索引', exact=True).click()
        await expect(page.get_by_role('combobox', name='索引')).to_have_value('hot')
        await expect(table).to_be_visible()
        assert 'source=hot' in fixture.index_queries[-1]
        assert {call[0] for call in fixture.calls} == {'remote-fixture'}
        assert not fixture.chunks
    finally:
        fixture.index_release.set()
        await page.close()


async def verify_weight_compare(browser):
    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    scripts = []
    page.on('request', lambda request: scripts.append(urlsplit(request.url).path) if request.resource_type == 'script' else None)
    try:
        await page.goto(BASE + PATH + '?entry_id=remote-fixture&view=weight', wait_until='commit')
        table = page.get_by_role('table', name='候选词权重对比')
        await expect(table).to_be_visible(timeout=25000)
        assert not fixture.chunks
        assert not [path for path in scripts if not path.endswith('.css')
                    and re.search(r'(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus', path, re.I)], scripts
        assert fixture.calls[-1] == ('remote-fixture', 'weight-compare', 'POST',
                                       {'candidates': ['采用', '才用'], 'source': 'snapshot', 'limit': 20})
        await expect(table.get_by_text('[起始] 3')).to_be_visible()
        inputs = page.get_by_role('textbox', name='候选词')
        await inputs.fill('才用，采用、才用')
        await inputs.press('Control+Enter')
        await expect(table.get_by_role('row').nth(1).get_by_text('才用', exact=True)).to_be_visible()
        assert fixture.calls[-1][3]['candidates'] == ['才用', '采用']
        await page.get_by_role('combobox', name='索引来源').select_option('hot')
        await expect(page.get_by_role('button', name='对比', exact=True)).to_be_enabled()
        assert fixture.calls[-1][3]['source'] == 'hot'
        row = table.get_by_role('row').filter(has_text='才用')
        await row.get_by_role('button', name='提高全局手动权重').click()
        await expect(page.get_by_role('status').filter(has_text='才用 已升权到 2')).to_be_visible()
        assert fixture.calls[-1] == ('remote-fixture', 'weight-compare/adjust', 'POST', {
            'prefix': 'caiyong', 'candidate': '才用', 'weight': 2, 'source': 'hot',
            'candidates': ['才用', '采用'], 'limit': 20,
        })

        fixture.compare_started.clear()
        fixture.compare_release.clear()
        await page.get_by_role('button', name='对比', exact=True).click()
        await asyncio.wait_for(fixture.compare_started.wait(), timeout=10)
        async with page.expect_event('requestfailed', predicate=lambda request: request.url.endswith('/weight-compare')):
            await page.get_by_role('button', name='预测索引').click()
        fixture.compare_release.set()
        await expect(page.get_by_text('模拟预测索引')).to_be_visible(timeout=15000)
        await page.get_by_role('button', name='权重对比', exact=True).click()
        await expect(inputs).to_have_value('才用，采用、才用')
        await expect(page.get_by_role('combobox', name='索引来源')).to_have_value('hot')
        await expect(table).to_be_visible()
        assert {call[0] for call in fixture.calls} == {'remote-fixture'}

        await page.get_by_role('button', name='语料管理', exact=True).click()
        await page.get_by_text('测试语料草稿', exact=True).click()
        editor = page.locator('.article-content-editor textarea')
        await expect(editor).to_have_value('原始语料')
        await editor.fill('切页时保存的语料草稿')
        await page.get_by_role('button', name='权重对比', exact=True).click()
        await expect(table).to_be_visible()
        await page.get_by_role('button', name='语料管理', exact=True).click()
        await expect(editor).to_have_value('切页时保存的语料草稿')
        await asyncio.wait_for(fixture.article_saved.wait(), timeout=10)
        assert fixture.article_text == '切页时保存的语料草稿'
    finally:
        fixture.compare_release.set()
        await page.close()


async def verify_permissions(browser):
    page = await browser.new_page()
    fixture = Fixture(allowed=False)
    await fixture.attach(page)
    await page.goto(BASE + PATH)
    await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=20000)
    assert not fixture.device_reads and not fixture.calls and not fixture.chunks
    await page.close()

    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    await page.goto(BASE + PATH + '?view=weight&entry_id=outside')
    await expect(page.get_by_role('alert').filter(has_text='无法访问指定设备')).to_be_visible(timeout=20000)
    assert fixture.device_reads and not fixture.calls
    await page.close()


async def verify_corpus(browser):
    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    scripts = []
    page.on('request', lambda request: scripts.append(urlsplit(request.url).path) if request.resource_type == 'script' else None)
    try:
        await page.goto(BASE + PATH + '?entry_id=remote-fixture', wait_until='commit')
        table = page.get_by_role('table', name='语料文件清单')
        await expect(table).to_be_visible(timeout=25000)
        assert fixture.chunks and all('mountCorpus' not in path for path in fixture.chunks)
        assert not [path for path in scripts if not path.endswith('.css')
                    and re.search(r'(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus', path, re.I)], scripts
        await table.get_by_text('测试语料草稿', exact=True).click()
        editor = page.get_by_role('textbox', name='语料正文')
        await expect(editor).to_have_value('原始语料')

        fixture.article_failures = 1
        await editor.fill('保留失败后的草稿')
        await expect(page.get_by_role('alert').filter(has_text='模拟保存失败')).to_be_visible()
        await expect(editor).to_have_value('保留失败后的草稿')
        await page.get_by_role('button', name='重试保存').click()
        await expect(page.get_by_role('status').filter(has_text='已保存')).to_be_visible()
        assert fixture.article_text == '保留失败后的草稿'

        fixture.article_writing.clear()
        fixture.article_release.clear()
        await editor.fill('先发送的旧稿')
        await asyncio.wait_for(fixture.article_writing.wait(), timeout=10)
        await editor.fill('保存中继续编辑的新稿')
        fixture.article_release.set()
        await expect(page.get_by_role('status').filter(has_text='已保存')).to_be_visible()
        await expect(editor).to_have_value('保存中继续编辑的新稿')
        assert fixture.saved_versions[-2:] == ['先发送的旧稿', '保存中继续编辑的新稿']

        switch = table.get_by_role('switch', name='启用测试语料草稿')
        await switch.click()
        await expect(switch).to_have_attribute('aria-checked', 'false')
        await page.get_by_role('button', name='导入自定义短语', exact=True).click()
        importer = page.get_by_role('dialog', name='导入自定义短语')
        await importer.get_by_role('textbox', name='标题').fill('测试自定义短语')
        await importer.get_by_role('textbox', name='短语').fill('候选短语\tcaiyong\t8')
        await importer.get_by_role('button', name='导入自定义短语', exact=True).click()
        await expect(importer).to_have_count(0)
        imported = table.get_by_role('row').filter(has_text='测试自定义短语')
        await expect(imported).to_be_visible()
        await imported.get_by_role('button', name='删除').click()
        confirmation = page.get_by_role('dialog', name='删除自定义短语')
        await confirmation.get_by_role('button', name='取消').click()
        assert not any(call[2] == 'DELETE' for call in fixture.calls)
        await imported.get_by_role('button', name='删除').click()
        await confirmation.get_by_role('button', name='删除', exact=True).click()
        await expect(imported).to_have_count(0)
        assert {call[0] for call in fixture.calls} == {'remote-fixture'}
    finally:
        fixture.article_release.set()
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        await verify_runtime(browser)
        await verify_prediction_index(browser)
        await verify_weight_compare(browser)
        await verify_corpus(browser)
        await verify_permissions(browser)
        await browser.close()
    print('Rime prediction, weights, runtime, corpus autosave and mutations, and device authorization passed')


if __name__ == '__main__':
    asyncio.run(main())
