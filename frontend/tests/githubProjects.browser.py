"""Run with uv run python frontend/tests/githubProjects.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/notes/github-projects'
API = '/api/github-projects'
TOKEN = 'github-projects-fixture-only'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def project(identity, name, stars=0, **fields):
    return dict(id=identity, github_repo_id=1000 + identity, full_name=name, html_url=f'https://github.com/{name}',
                default_branch='main', description='合成项目', language='TypeScript', stars=stars,
                created_at_github='2025-01-01T12:00:00Z', pushed_at='2026-01-01T12:00:00Z', updated_at='',
                topics=['demo'], source_refs=[], update_notes=[], needs_review=True, analysis_note='', archived=False) | fields


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    list_started, finish_list = asyncio.Event(), asyncio.Event()
    patch_started, finish_patch = asyncio.Event(), asyncio.Event()
    items = {
        1: project(1, 'fixture/alpha', 1500, analysis_note='初始 A'),
        2: project(2, 'fixture/beta', 30, analysis_note='初始 B'),
    }
    posted, patched = [], []

    async def intercept(page, *, signed_in=True, enabled=True):
        calls, legacy = [], []
        if signed_in:
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            path = url.path
            if path == '/api/access/context':
                subject = {**context['subject'], 'kind': 'user', 'user_id': 17, 'is_authenticated': True} if signed_in else context['subject']
                flat = dict(context['flat_items'])
                key = 'notes.github-projects'
                flat[key] = {**flat[key], 'effective_value': enabled, 'visible': enabled}
                return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17 if signed_in else None})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'github-projects-fixture', 'is_superuser': False})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if not path.startswith(API):
                return await route.fulfill(status=404, json={})
            calls.append((route.request.method, path))
            if not (signed_in and enabled):
                return await route.fulfill(status=403, json={})
            assert route.request.headers.get('authorization') == f'Bearer {TOKEN}', path
            if path == API:
                params = parse_qs(url.query)
                q = params.get('q', [''])[0]
                needs_review = params.get('needs_review', [None])[0]
                if q == 'slow':
                    list_started.set()
                    await finish_list.wait()
                    matching = [items[1]]
                else:
                    matching = [item for item in items.values() if q in item['full_name']
                                and (needs_review is None or item['needs_review'] == (needs_review == 'true'))]
                try:
                    return await route.fulfill(json={'items': matching, 'total': len(matching)})
                except PlaywrightError:
                    if q != 'slow' or not finish_list.is_set():
                        raise
                return None
            if path == API + '/upsert':
                assert route.request.method == 'POST'
                payload = route.request.post_data_json
                posted.append(payload)
                identity = len(items) + 1
                items[identity] = project(identity, payload['full_name'], payload.get('stars', 0),
                                          github_repo_id=payload['github_repo_id'])
                return await route.fulfill(json={'item': items[identity], 'created': True, 'changed': False})
            assert route.request.method == 'PATCH', path
            identity = int(path.rsplit('/', 1)[1])
            updated = route.request.post_data_json
            patched.append((identity, updated))
            patch_started.set()
            await finish_patch.wait()
            items[identity].update(updated)
            return await route.fulfill(json=items[identity])

        await page.route(BASE + '/api/**', serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            _, legacy = await intercept(page)
            await page.goto(BASE + PATH + '?ui=1', wait_until='commit')
            await expect(page.get_by_role('heading', name='GitHub 项目池')).to_be_visible(timeout=30000)
            table = page.get_by_role('table', name='已收录的 GitHub 项目')
            rows = table.locator('tbody tr')
            await expect(rows).to_have_count(2)
            stars = table.get_by_role('button', name='Stars')
            await stars.click()
            await expect(rows.first).to_contain_text('fixture/beta')
            await stars.click()
            await expect(rows.first).to_contain_text('fixture/alpha')
            await stars.click()

            search = page.get_by_role('searchbox', name='搜索项目')
            await search.fill('slow')
            await search.press('Enter')
            await asyncio.wait_for(list_started.wait(), timeout=10)
            await search.fill('beta')
            await search.press('Enter')
            await expect(rows).to_have_count(1)
            await expect(rows.first).to_contain_text('fixture/beta')
            finish_list.set()
            await expect(page.get_by_role('region', name='GitHub 项目列表')).to_have_attribute('aria-busy', 'false')
            await expect(rows.first).to_contain_text('fixture/beta')
            await search.clear()
            await search.press('Enter')
            await expect(rows).to_have_count(2)

            alpha = table.get_by_role('button', name='fixture/alpha')
            beta = table.get_by_role('button', name='fixture/beta')
            await alpha.press('Enter')
            note = page.get_by_role('textbox', name='分析备注')
            await note.fill('合成分析 A')
            await page.get_by_role('button', name='标记已分析').click()
            await asyncio.wait_for(patch_started.wait(), timeout=10)
            await beta.click()
            await expect(note).to_have_value('初始 B')
            finish_patch.set()
            await expect(page.get_by_text('已保存并标记已分析')).to_be_visible()
            await expect(note).to_have_value('初始 B')
            assert patched == [(1, {'analysis_note': '合成分析 A', 'needs_review': False})], patched
            await page.get_by_role('combobox', name='分析状态').select_option('done')
            await expect(rows).to_have_count(1)
            await expect(rows.first).to_contain_text('fixture/alpha')
            await expect(note).to_have_value('合成分析 A')
            await page.get_by_role('combobox', name='分析状态').select_option('all')
            await expect(rows).to_have_count(2)

            add = page.get_by_role('textbox', name='添加项目')
            await add.fill('invalid')
            await add.press('Enter')
            await expect(page.get_by_role('alert')).to_contain_text('GitHub API JSON')
            assert not posted
            await add.fill('900 fixture/compact')
            await add.press('Enter')
            await expect(page.get_by_role('heading', name='fixture/compact')).to_be_visible()
            assert posted[-1]['github_repo_id'] == 900
            await add.fill(json.dumps({'id': 901, 'full_name': 'fixture/json', 'stargazers_count': 44, 'topics': ['docs']}))
            await add.press('Enter')
            await expect(page.get_by_role('heading', name='fixture/json')).to_be_visible()
            assert posted[-1]['topics'] == ['docs'] and posted[-1]['stars'] == 44, posted
            region = page.get_by_role('region', name='GitHub 项目列表')
            assert await region.evaluate('(n) => n.scrollWidth - n.querySelector("table").offsetWidth >= n.clientWidth * .2 - 1')
            assert not legacy, legacy

            for signed_in in (True, False):
                blocked = await browser.new_page()
                calls, legacy = await intercept(blocked, signed_in=signed_in, enabled=False)
                await blocked.goto(BASE + PATH, wait_until='commit')
                if signed_in:
                    await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                else:
                    await expect(blocked.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                assert not calls and not legacy, (calls, legacy)
                await blocked.close()
        finally:
            finish_list.set()
            finish_patch.set()
            await browser.close()
    print('GitHub project import, review, filters, stale responses, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
