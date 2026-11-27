"""Exercise native navigation, question editing and lazy catalog against isolated responses."""
import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountWikiCatalog(?:-[^.]+)?\.(?:js|ts)(?:\?|$)')
QUESTION = '/api/fanxiu/lingquan-questions'
QUESTION_ROW = {'id': 'test-question', 'group_name': '测试分组', 'question': '哪一项属于测试题？',
                'answer': '模拟答案', 'order_index': 4}


async def attach(page, context, allowed=True, signed_in=True):
    calls, bridges = [], []
    if signed_in:
        await page.add_init_script("localStorage.setItem('token', 'fixture-wiki-token')")
    page.on('request', lambda request: bridges.append(request.url) if BRIDGE.search(request.url) else None)
    flat = {**context['flat_items']}
    flat['fanxiu.wiki'] = {**flat['fanxiu.wiki'], 'effective_value': allowed, 'visible': allowed}
    user = {'id': 74, 'username': 'fixture-wiki', 'nickname': '图鉴测试账号', 'is_superuser': False}
    subject = {**context['subject'], 'kind': 'user' if signed_in else 'anonymous',
               'is_authenticated': signed_in, 'user_id': user['id'] if signed_in else None}
    question = dict(QUESTION_ROW)

    async def respond(route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path
        if path == '/api/access/context':
            return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': subject['user_id']})
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if not path.startswith('/api/fanxiu/'):
            return await route.fulfill(json={})

        calls.append((request.method, path, parse_qs(url.query)))
        if path == QUESTION and request.method == 'GET':
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            return await route.fulfill(json={'items': [question], 'groups': [{'name': question['group_name'], 'count': 1}], 'total': 1})
        if path == QUESTION + '/test-question' and request.method == 'PUT':
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            assert request.post_data_json['order_index'] == 4
            question.update(request.post_data_json)
            return await route.fulfill(json=question)
        if path == '/api/fanxiu/resources/items/cards':
            return await route.fulfill(json={'items': [], 'total': 0, 'stats': {}, 'catalog_path': ''})
        return await route.fulfill(status=404, json={})

    await page.route(API, respond)
    await page.route_web_socket('**/api/**', lambda _: None)
    return calls, bridges


async def main():
    expect.set_options(timeout=20000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            fixture = await browser.new_page()
            fixture_url = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE)
            response = await fixture.request.get(fixture_url + '/api/access/context')
            assert response.ok
            context = await response.json()
            await fixture.close()

            page = await browser.new_page()
            calls, bridges = await attach(page, context)
            await page.goto(BASE + '/fanxiu/wiki?tab=lingquan_quiz&keep=1#panel', wait_until='commit')
            await expect(page.get_by_role('heading', name='凡修图鉴')).to_be_visible()
            await expect(page.get_by_role('link', name='灵泉题库')).to_have_attribute('aria-current', 'page')
            await expect(page.get_by_text('模拟答案', exact=True)).to_be_visible()
            assert not bridges, bridges
            await page.get_by_role('button', name=QUESTION_ROW['question']).click()
            editor = page.get_by_role('dialog')
            await editor.get_by_label('答案').fill('已保存的模拟答案')
            await editor.get_by_role('button', name='保存').click()
            await expect(editor).not_to_be_visible()
            await expect(page.get_by_text('已保存的模拟答案', exact=True)).to_be_visible()
            assert len([call for call in calls if call[0] == 'PUT']) == 1, calls

            await page.get_by_role('link', name='道具', exact=True).click(button='right')
            await expect(page.get_by_role('link', name='独立窗口打开')).to_have_attribute('href', re.compile(r'keep=1.*ui=1#panel$'))
            await page.keyboard.press('Escape')
            await page.get_by_role('link', name='道具', exact=True).click()
            await expect(page).to_have_url(re.compile(r'tab=item&keep=1#panel$'))
            search = page.get_by_role('textbox', name='图鉴搜索')
            await expect(search).to_be_visible()
            assert bridges, 'Empty catalog should mount only after selecting it'
            await search.fill('测试关键词')
            async with page.expect_request(lambda request: urlsplit(request.url).path.endswith('/items/cards')
                                           and parse_qs(urlsplit(request.url).query).get('query') == ['测试关键词']):
                await search.press('Enter')
            await page.wait_for_function("JSON.parse(localStorage.getItem('fanxiu:wiki:search-history') || '{}').item?.includes('测试关键词')")
            assert any(params.get('query') == ['测试关键词'] for _, path, params in calls if path.endswith('/cards')), calls
            await page.get_by_role('button', name='搜索', exact=True).focus()
            await search.focus()
            await expect(page.get_by_role('region', name='最近搜索')).to_be_visible()
            await page.get_by_role('link', name='攻略视频', exact=True).click()
            await expect(page).to_have_url(re.compile(r'tab=guide_video&keep=1#panel$'))
            await page.get_by_role('link', name='道具', exact=True).click()
            await expect(page).to_have_url(re.compile(r'tab=item&keep=1#panel$'))
            assert len(bridges) == 1, bridges
            await page.close()

            guest = await browser.new_page()
            calls, bridges = await attach(guest, context, signed_in=False)
            await guest.goto(BASE + '/fanxiu/wiki?tab=lingquan_quiz')
            await expect(guest.get_by_text('请登录后查看灵泉题库。')).to_be_visible()
            assert not calls and not bridges, (calls, bridges)
            await guest.close()

            denied = await browser.new_page()
            calls, bridges = await attach(denied, context, allowed=False)
            await denied.goto(BASE + '/fanxiu/wiki')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert not calls and not bridges, (calls, bridges)
            print('Fanxiu Wiki React quiz, native navigation and search, catalog loading and route permissions passed')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
