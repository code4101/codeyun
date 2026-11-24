"""Run with uv run python frontend/tests/paperAuthors.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/paper-research/authors'
API = '/api' + PATH
TOKEN = 'paper-authors-fixture-only'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
QUERY = '?q=baseline&q=duplicate&flag&ui=1#profile'


def author(identity, name, verified=False):
    return dict(id=identity, canonical_name_en=name, aliases=['Alias'], pinyin_variants=['Pinyin'],
                zh_name_status='verified' if verified else 'not_found', affiliations=['Fixture University'],
                identity_confidence='high', notes='合成备注', verified_at='2026-11-24', homepage='https://example.com/',
                papers=[dict(paper_id='sample', title='Fixture paper', role_label='第一作者', author_order=1,
                             name_as_published=name, affiliation_as_published='Published University')],
                evidence=[dict(source_type='source', title='Invalid fixture link', url='javascript:alert(1)',
                               quote='合成证据', checked_at='2026-11-24')])


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    authors = [author('林 α', 'Alpha', True), author('beta', 'Beta'), author('gamma', 'Gamma')]
    list_started, release_list = asyncio.Event(), asyncio.Event()
    beta_started, release_beta = asyncio.Event(), asyncio.Event()
    searches = []
    failed_once = False

    async def intercept(page, *, signed_in=True, allowed=True):
        calls, legacy = [], []
        if signed_in:
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            nonlocal failed_once
            url = urlsplit(route.request.url)
            path = url.path
            if path == '/api/access/context':
                subject = {**context['subject'], 'kind': 'user', 'user_id': 17, 'is_authenticated': True} if signed_in else context['subject']
                flat = dict(context['flat_items'])
                key = 'paper-research.papers'
                flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17 if signed_in else None})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'authors-fixture', 'is_superuser': False})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if path != API and not path.startswith(API + '/'):
                return await route.fulfill(status=404, json={})
            calls.append(path)
            if not (signed_in and allowed):
                return await route.fulfill(status=403, json={})
            assert route.request.headers.get('authorization') == f'Bearer {TOKEN}', path
            if path == API:
                params = parse_qs(url.query)
                query, offset = params['q'][0], int(params['offset'][0])
                searches.append((query, offset))
                if query == 'baseline' and offset == 0:
                    list_started.set()
                    await release_list.wait()
                if query == 'retry' and not failed_once:
                    failed_once = True
                    return await route.fulfill(status=502, json={})
                matching = authors if query == 'baseline' else authors[2:]
                return await route.fulfill(json={'items': matching[offset:offset + 1], 'total': len(matching)})
            identity = unquote(path.removeprefix(API + '/'))
            if identity == 'beta' and not beta_started.is_set():
                beta_started.set()
                await release_beta.wait()
            try:
                await route.fulfill(json=next(item for item in authors if item['id'] == identity))
            except PlaywrightError:
                if identity != 'beta' or not release_beta.is_set():
                    raise

        await page.route(BASE + '/api/**', serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            calls, legacy = await intercept(page)
            alpha_url = BASE + PATH + '/' + quote(authors[0]['id']) + QUERY
            await page.goto(alpha_url, wait_until='commit')
            await expect(page.get_by_role('heading', name='Alpha')).to_be_visible(timeout=30000)
            await asyncio.wait_for(list_started.wait(), timeout=10)
            await expect(page.get_by_text('正在检索作者库…')).to_be_visible()
            await expect(page.get_by_role('link', name='Invalid fixture link')).to_have_count(0)
            assert page.url == alpha_url, page.url
            release_list.set()

            directory = page.get_by_role('complementary', name='作者列表')
            beta = directory.get_by_role('link', name=re.compile('^Beta'))
            gamma = directory.get_by_role('link', name=re.compile('^Gamma'))
            await beta.click()
            await asyncio.wait_for(beta_started.wait(), timeout=10)
            await gamma.click()
            await expect(page.get_by_role('heading', name='Gamma')).to_be_visible()
            release_beta.set()
            await expect(page.get_by_role('heading', name='Beta')).to_have_count(0)
            assert page.url.endswith('/gamma' + QUERY), page.url
            assert searches[:3] == [('baseline', 0), ('baseline', 1), ('baseline', 2)], searches
            await page.go_back()
            await expect(page.get_by_role('heading', name='Beta')).to_be_visible()
            await page.get_by_role('button', name='已核实中文名 1').click()
            await expect(page.get_by_role('heading', name='Alpha')).to_be_visible()
            await expect(gamma).to_have_count(0)
            await page.get_by_role('button', name='全部 3').click()

            search = page.get_by_role('searchbox', name='搜索作者')
            await search.fill('retry')
            await search.press('Enter')
            await page.get_by_role('button', name='重试检索').click()
            await expect(page.get_by_role('heading', name='Gamma')).to_be_visible()
            assert page.url.endswith('/gamma?q=retry&flag&ui=1#profile'), page.url
            assert not legacy, legacy
            assert await page.locator('#paper-author-title').evaluate('(n) => n.closest("section").scrollWidth <= n.closest("section").clientWidth + 1')

            # The same React route still receives params from the legacy router after handoff.
            await page.get_by_role('link', name='Fixture paper', exact=True).click()
            await expect(page).to_have_url(re.compile(r'/paper-research/papers/sample$'), timeout=30000)
            await page.go_back()
            await expect(page.get_by_role('heading', name='Gamma')).to_be_visible(timeout=30000)
            assert calls.count(API + '/gamma') >= 2, calls

            for signed_in in (True, False):
                denied = await browser.new_page()
                denied_calls, denied_legacy = await intercept(denied, signed_in=signed_in, allowed=False)
                await denied.goto(alpha_url, wait_until='commit')
                if signed_in:
                    await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                    assert denied.url == alpha_url, denied.url
                else:
                    await expect(denied.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                assert not denied_calls and not denied_legacy, (denied_calls, denied_legacy)
                await denied.close()
        finally:
            release_list.set()
            release_beta.set()
            await browser.close()
    print('author deep links, request isolation, search, back navigation, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
