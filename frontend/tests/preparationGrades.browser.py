"""Run with uv run python frontend/tests/preparationGrades.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
TOKEN = 'preparation-fixture-only'
FEATURE = '/api/notes-preparation'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
COVERAGE = dict(graphs=1, note_scanned=2, automatic_excluded=0, note_scan_complete=True, errors=[])


def packet(identity, evidence_ids, snapshot='s1', confidence='explicit'):
    return dict(id=identity, title=f'测试包 {identity}', intent=f'意图 {identity}', confidence=confidence,
                evidence_ids=evidence_ids, snapshot_id=snapshot, research='合成研究 <img src=x>', questions=['问题'],
                dependencies=['依赖'], references=['https://example.com/', 'javascript:alert(1)'], decision='pending',
                human_note='', created_at=1700000000, stale=False, session_id='synthetic', model='fixture', history=[])


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    started, release = asyncio.Event(), asyncio.Event()
    requests, reviews, snapshots = [], [], []
    a = packet('A', ['a'])
    b = packet('B', ['b'], snapshot='s2')
    b['history'] = [dict(research='旧研究', created_at=1600000000, snapshot_id='s2', evidence_ids=['old'])]
    c = packet('C', [], snapshot='s3', confidence='uncertain')

    async def intercept(page, *, signed_in=False, allowed=True):
        paths, legacy = [], []
        if signed_in:
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            path = url.path
            if path == '/api/access/context':
                subject = {**context['subject'], 'kind': 'user', 'user_id': 17, 'is_authenticated': True} if signed_in else context['subject']
                flat = dict(context['flat_items'])
                for key in ('notes.preparation', 'zaohua.grades'):
                    flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17 if signed_in else None})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'preparation-fixture', 'is_superuser': False})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if not path.startswith(FEATURE):
                return await route.fulfill(status=404, json={})
            paths.append(path)
            if not (allowed and signed_in):
                return await route.fulfill(status=403, json={})
            assert route.request.headers.get('authorization') == f'Bearer {TOKEN}', path
            requests.append((route.request.method, path))
            if path == FEATURE:
                return await route.fulfill(json={'snapshot': None, 'packets': [a, b, c], 'runs': []})
            if path == FEATURE + '/packets/B':
                assert route.request.method == 'PATCH'
                reviews.append(route.request.post_data_json)
                b.update(reviews[-1])
                return await route.fulfill(json=b)
            if path == FEATURE + '/export':
                return await route.fulfill(body=b'fixture-zip', content_type='application/zip')
            assert path.startswith(FEATURE + '/snapshots/'), path
            sid = path.rsplit('/', 1)[1]
            params = parse_qs(url.query, keep_blank_values=True)
            assert 'evidence_ids' in params
            ids = params['evidence_ids']
            snapshots.append((sid, ids))
            if sid == 's1':
                started.set()
                await release.wait()
            if sid == 's2' and ids == ['b'] and snapshots.count(('s2', ['b'])) == 1:
                return await route.fulfill(status=503, json={})
            sources = [dict(id=identity, kind='pg', title=f'证据 {identity}', text='合成原文', context=['关联概念'],
                            url='/notes/project-graph?doc=fixture', hash='dummy', provenance='fixture', revision=1)
                       for identity in [*ids, 'unrelated'] if identity]
            try:
                await route.fulfill(json=dict(id=sid, created_at=1700000000, coverage=COVERAGE, sources=sources))
            except PlaywrightError:
                if sid != 's1' or not release.is_set():
                    raise

        await page.route(BASE + '/api/**', serve)
        return paths, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            _, legacy = await intercept(page, signed_in=True)
            await page.goto(BASE + '/notes/preparation?ui=1', wait_until='commit')
            await expect(page.get_by_role('heading', name='待办筹备库')).to_be_visible(timeout=30000)
            await asyncio.wait_for(started.wait(), timeout=10)
            await page.get_by_role('button', name=re.compile('^测试包 B')).click()
            await expect(page.get_by_role('heading', name='测试包 B')).to_be_visible()
            await expect(page.get_by_role('button', name='下载这份包')).to_be_disabled()
            await page.get_by_role('button', name='重试读取快照').click()
            await expect(page.get_by_text('证据 b · 概念图', exact=True)).to_be_visible()
            release.set()
            await expect(page.get_by_text('证据 a · 概念图', exact=True)).to_have_count(0)
            await expect(page.get_by_text('证据 unrelated · 概念图', exact=True)).to_have_count(0)
            await expect(page.locator('.preparation-detail img')).to_have_count(0)
            await expect(page.get_by_role('link', name='javascript:alert(1)')).to_have_count(0)

            await page.get_by_role('combobox', name='查看标签', exact=True).select_option('interested')
            await page.get_by_role('textbox', name='给自己的备注').fill('合成备注')
            await page.get_by_role('button', name='保存查看标签').click()
            await expect(page.get_by_text('已保存查看标签')).to_be_visible()
            assert reviews == [{'decision': 'interested', 'human_note': '合成备注'}], reviews

            async with page.expect_download() as json_download:
                await page.get_by_role('button', name='下载这份包').click()
            saved = await json_download.value
            assert saved.suggested_filename == 'preparation-B.json'
            content = json.loads((await saved.path()).read_text(encoding='utf-8'))
            assert content['packet']['decision'] == 'interested'
            assert [source['id'] for source in content['evidence_snapshots']['s2']['sources']] == ['b', 'old']
            async with page.expect_download() as zip_download:
                await page.get_by_role('button', name='下载全部数据包').click()
            assert (await zip_download.value).suggested_filename == 'note-preparation.zip'

            await page.get_by_role('combobox', name='意图筛选').select_option('uncertain')
            await page.get_by_role('button', name=re.compile('^测试包 C')).click()
            await expect(page.get_by_role('button', name='下载这份包')).to_be_enabled()
            assert ('s3', ['']) in snapshots, snapshots
            assert not legacy, legacy

            anonymous = await browser.new_page(viewport={'width': 390, 'height': 780})
            paths, legacy = await intercept(anonymous)
            await anonymous.goto(BASE + '/zaohua/grades?ui=1', wait_until='commit')
            table = anonymous.get_by_role('table', name='造化仙缘 · 品阶对照')
            await expect(table.get_by_role('row')).to_have_count(6, timeout=30000)
            await expect(table.get_by_role('rowheader', name='13–15')).to_be_visible()
            region = anonymous.get_by_role('region', name='品阶对照表')
            assert await region.evaluate('(node) => node.scrollWidth - node.querySelector("table").offsetWidth >= node.clientWidth * .2 - 1')
            assert not paths and not legacy, (paths, legacy)
            await anonymous.goto(BASE + '/notes/preparation', wait_until='commit')
            await expect(anonymous).to_have_url(re.compile(r'/login(?:\?|$)'), timeout=30000)
            assert not paths, paths

            for path in ('/notes/preparation', '/zaohua/grades'):
                denied = await browser.new_page()
                denied_paths, denied_legacy = await intercept(denied, signed_in=True, allowed=False)
                await denied.goto(BASE + path, wait_until='commit')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                assert not denied_paths and not denied_legacy, (denied_paths, denied_legacy)
                await denied.close()
        finally:
            release.set()
            await browser.close()
    print('preparation review, export, evidence isolation, grades, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
