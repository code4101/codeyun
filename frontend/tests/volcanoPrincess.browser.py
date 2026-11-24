"""Run with uv run python frontend/tests/volcanoPrincess.browser.py [base URL]."""

import asyncio
import io
import json
import os
import re
import sys
import wave
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
ROOT = '/volcano-princess'
API = '/api' + ROOT
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
TOKEN = 'volcano-fixture-token'


def entry(identity, name):
    return dict(path_id=identity, name=name, id=f'clip-{identity}', category='voice_or_effect',
                duration_seconds=8, channels=1, frequency_hz=8000, source_asset='fixture.assets',
                media_bytes=128000, media_sha256='fixture-hash', media_url=f'{API}/media/audio/{identity}')


def fixture_wave():
    data = io.BytesIO()
    with wave.open(data, 'wb') as stream:
        stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        stream.writeframes(bytes(128000))
    return data.getvalue()


def theater():
    def drama(index, name, category):
        return dict(index=index, name=name, category=category, theater_level=2, role='主角', description='测试简介',
                    requirements=[dict(nature='力量', value=10)], charm=3, base_salary=100, fame=5)

    return dict(mechanics=dict(rounds=3, options_per_round=4, energy_cost=2, performance_bgm_name='合成乐曲'),
                line_types=[dict(index=0, name='愤怒'), dict(index=1, name='希望')],
                questions=[dict(index=0, line_type_index=0, line_type='愤怒', line_index=0, content='合成台词甲'),
                           dict(index=1, line_type_index=1, line_type='希望', line_index=0, content='合成台词乙')],
                dramas=[drama(0, '合成剧目甲', '喜剧'), drama(1, '合成剧目乙', '悲剧')], drama_categories=['喜剧', '悲剧'],
                images=[dict(id='one', title='剧院合成场景', description='说明', width=380, height=200, media_url=API + '/theater/images/one')])


async def main():
    origin = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(origin + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    clips = [entry(11, '测试音频甲'), entry(12, '测试音频乙')]
    extras = [entry(identity, f'目录素材 {identity}') for identity in range(51, 73)]
    delayed, release = asyncio.Event(), asyncio.Event()
    wav = fixture_wave()

    async def mock(page, allowed=True, signed_in=False):
        calls, legacy = [], []
        if signed_in:
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            if url.path == '/api/access/context':
                flat = dict(context['flat_items'])
                subject = {**context['subject'], 'kind': 'user', 'user_id': 17, 'is_authenticated': True} if signed_in else context['subject']
                for key in ('volcano-princess.audio', 'volcano-princess.theater'):
                    flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
            if url.path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17 if signed_in else None})
            if url.path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'volcano-fixture', 'is_superuser': False})
            if url.path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if not url.path.startswith(API + '/'):
                return await route.fulfill(status=404, json={})
            args = {key: values[0] for key, values in parse_qs(url.query).items()}
            calls.append((url.path, args))
            if not allowed or (signed_in and route.request.headers.get('authorization') != f'Bearer {TOKEN}'):
                return await route.fulfill(status=403, json={})
            if url.path == API + '/audio':
                page_number = int(args['page'])
                items = clips[1:] if args.get('q') else extras[:1] if page_number == 2 else clips + extras
                return await route.fulfill(json=dict(items=items, page=page_number, page_size=int(args['page_size']), total=73))
            if url.path == API + '/audio/31':
                delayed.set()
                await release.wait()
                try:
                    return await route.fulfill(json=entry(31, '失效详情'))
                except PlaywrightError:
                    return None
            if url.path == API + '/theater':
                if not signed_in and sum(path == url.path for path, _ in calls) == 1:
                    return await route.fulfill(status=503, json={'detail': '剧院暂时不可用'})
                return await route.fulfill(json=theater())
            if url.path == API + '/theater/images/one':
                return await route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="380" height="200"/>')
            if url.path.startswith(API + '/media/audio/'):
                return await route.fulfill(content_type='audio/wav', body=wav)
            return await route.fulfill(status=404, json={})

        await page.route(re.compile(re.escape(BASE) + r'/api/'), serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1180, 'height': 900})
            calls, legacy = await mock(page)
            await page.add_init_script("""if (!sessionStorage.getItem('fixture')) {
                localStorage.setItem('volcano-princess:audio:list-pane-height', '300');
                sessionStorage.setItem('fixture', '1');
            }""")
            await page.goto(BASE + ROOT + '/audio?id=31&ui=1&keep=yes#clip', wait_until='commit')
            await asyncio.wait_for(delayed.wait(), timeout=25)
            await expect(page.get_by_role('heading', name='火山的女儿 · 音频图鉴')).to_be_visible()
            table = page.get_by_role('table', name='音频列表')
            await table.get_by_role('button', name='播放 测试音频乙').click()
            await expect(page.get_by_role('heading', name='测试音频乙')).to_be_visible()
            await expect(table.get_by_role('button', name='暂停 测试音频乙')).to_be_visible()
            release.set()
            await expect(page.get_by_role('heading', name='失效详情')).to_have_count(0)
            assert all(key in page.url for key in ('id=12', 'ui=1', 'keep=yes', '#clip')), page.url
            source = page.get_by_role('region', name='音频详情')
            await source.get_by_text('逆向来源').click()
            await expect(source.get_by_text('fixture.assets')).to_be_visible()

            separator = page.get_by_role('separator', name='调整音频列表高度')
            await expect(separator).to_have_attribute('aria-valuenow', '300')
            await separator.press('ArrowUp')
            await expect(separator).to_have_attribute('aria-valuenow', '284')
            region = page.get_by_role('region', name='音频列表')
            check_tail = '''el => {
                const body = el.firstElementChild;
                return Math.abs((el.scrollHeight - body.scrollHeight) - el.clientHeight * .2) <= 2;
            }'''
            assert await region.evaluate(check_tail)

            await page.get_by_role('button', name='下一页').click()
            await expect(table.get_by_role('button', name='目录素材 51', exact=True)).to_be_visible()
            await expect(page.get_by_role('heading', name='测试音频乙')).to_be_visible()
            assert await region.evaluate('el => el.scrollHeight === el.clientHeight')
            await page.get_by_role('combobox', name='每页条数').select_option('20')
            await table.get_by_role('button', name='时长').click()
            await expect(table.get_by_role('columnheader', name='时长')).to_have_attribute('aria-sort', 'ascending')
            await table.get_by_role('button', name='时长').click()
            await page.get_by_role('searchbox', name='搜索名称或对象 ID').fill('音频乙')
            await expect(table.get_by_role('button', name='测试音频乙', exact=True)).to_be_visible()
            await expect(table.get_by_role('button', name='测试音频甲', exact=True)).to_have_count(0)
            await page.get_by_role('combobox', name='音频分类').select_option('voice_or_effect')
            await expect(table.get_by_role('button', name='测试音频乙', exact=True)).to_be_visible()
            last = [args for path, args in calls if path == API + '/audio'][-1]
            assert last == {'page': '1', 'page_size': '20', 'sort_by': 'duration', 'sort_order': 'desc',
                            'q': '音频乙', 'category': 'voice_or_effect'}, calls
            await page.reload(wait_until='commit')
            await expect(separator).to_have_attribute('aria-valuenow', '284', timeout=30000)
            await page.goto(BASE + ROOT + '/audio?id=99&ui=1', wait_until='commit')
            await expect(page.get_by_role('heading', name='测试音频甲')).to_be_visible(timeout=30000)
            assert 'id=11' in page.url, page.url

            await page.set_viewport_size({'width': 390, 'height': 780})
            await page.goto(BASE + ROOT + '/theater?view=dramas&ui=1&keep=yes#stage', wait_until='commit')
            await expect(page.get_by_text('剧院暂时不可用')).to_be_visible(timeout=30000)
            await page.get_by_role('button', name='重试', exact=True).click()
            dramas = page.get_by_role('table', name='剧目列表')
            await expect(dramas.get_by_role('cell', name='合成剧目甲')).to_be_visible()
            await page.get_by_role('combobox', name='剧目类型').select_option('悲剧')
            await expect(dramas.get_by_role('cell', name='合成剧目甲')).to_have_count(0)
            assert await page.get_by_role('region', name='剧目资料').evaluate('''el => {
                const body = el.firstElementChild;
                return Math.abs((el.scrollWidth - body.scrollWidth) - el.clientWidth * .2) <= 2;
            }''')
            await page.get_by_role('button', name='台词题库').click()
            await expect(page.get_by_role('heading', name='希望')).to_be_visible()
            await page.get_by_role('searchbox', name='搜索台词或情绪').fill('愤怒')
            await expect(page.get_by_role('heading', name='希望')).to_have_count(0)
            await page.get_by_role('button', name='场景素材').click()
            image = page.get_by_role('img', name='剧院合成场景')
            await expect(image).to_be_visible()
            assert await image.evaluate('el => el.getBoundingClientRect().width <= 390')
            assert all(key in page.url for key in ('view=scenes', 'ui=1', 'keep=yes', '#stage')), page.url
            assert not legacy, legacy

            denied = await browser.new_page()
            denied_calls, denied_legacy = await mock(denied, False)
            for feature in ('/audio', '/theater'):
                await denied.goto(BASE + ROOT + feature, wait_until='commit')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_legacy, (denied_calls, denied_legacy)

            account = await browser.new_page()
            account_calls, account_legacy = await mock(account, signed_in=True)
            await account.goto(BASE + ROOT + '/audio?id=12&ui=1', wait_until='commit')
            player = account.locator('.audio-player')
            await expect(player).to_have_attribute('src', re.compile('^blob:'), timeout=30000)
            await account.get_by_role('button', name='播放 测试音频乙').click()
            await expect(account.get_by_role('button', name='暂停 测试音频乙')).to_be_visible()
            await account.goto(BASE + ROOT + '/theater?view=scenes&ui=1', wait_until='commit')
            await expect(account.get_by_role('img', name='剧院合成场景')).to_have_attribute('src', re.compile('^blob:'), timeout=30000)
            await account.wait_for_function('document.querySelector(".scene-figure img")?.naturalWidth > 0')
            assert not account_legacy and any(path == API + '/media/audio/12' for path, _ in account_calls)
        finally:
            release.set()
            await browser.close()
    print('volcano audio playback, stale detail, pagination, resize, theater deep links, filtering and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
