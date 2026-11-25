"""Run with uv run python frontend/tests/gameCatalogs.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
GUIDE = '/guigubahuang/guide'
WIKI = '/mystia/wiki'
MYSTIA = '/api/mystia/'
ASSET = MYSTIA + 'asset/sample.svg'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def guide():
    def attribute(identity, name, field):
        return dict(id=identity, name=name, color='#85a170', modifier={'dp_max': field}, levels=[f'{name}一', f'{name}二', f'{name}三'])

    def shrine(identity, name, region, effect):
        return dict(id=identity, name=name, region=region, kind='防御', unlock='完成供奉', immortals=['测试仙人'],
                    rewards=[dict(name='测试仙法', cost=2, effect=effect)])

    return dict(source=dict(build_id='fixture-build', verified_at='2026-11-24'),
                wudao=dict(rules=['组合规则'], base_field=dict(dp_max=10, monthly_dp=3, charge_seconds=1, dp_cost=2,
                    duration_seconds=3, cooldown_seconds=4, range=5), attributes=[attribute('fire', '火', 1), attribute('earth', '土', 2), attribute('wood', '木', 3)]),
                xian_ci=dict(rules=['仙祠规则'], shrines=[shrine('nili', '合成仙祠甲', '山谷', '增加防御'), shrine('other', '合成仙祠乙', '山顶', '提升恢复')]))


def wiki_items():
    icon = dict(path='sample.svg', name='像素样例', url=ASSET, width=16, height=16)
    return {
        'foods': [dict(id=1, name='虚构菜品', tags=['鲜味'], level=2, cook_time=8, ingredients=['葱'], assets=dict(icon=icon))],
        'audio': [dict(id=2, name='虚构音频', url=MYSTIA + 'asset/sample.mp3', bytes=1200, group='效果音', format='mp3')],
        'images': [dict(id=3, **icon)],
        'special_guests': [dict(id=4, name='虚构稀客', description_parts=['两行\\n描述'], assets=dict(portraits=[icon]),
            spells=[dict(name='虚构符卡', type_label='奖励', description='加倍')],
            food_tag_requests=[dict(tag='鲜味', weight=3, line='我想吃鲜味'), dict(tag='空条目', weight=2, line='')],
            beverage_tag_requests=[dict(tag='清甜', weight=1, line='想喝清甜')], requests=[dict(level=1, kind_label='委托', lines=['第一条', '第二条'])],
            conversations=['闲聊内容'], evaluations={'exgood': '很好'})],
        'locations': [dict(id=5, name='虚构地点', map_label='区域一', normal_guests=[dict(name='普通测试客', weight=2, probability=.25)],
            special_guests=[dict(name='特殊测试客', probability=.5, only_spawn_after_unlocking=True)])],
    }


async def main():
    origin = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(origin + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    items = wiki_items()
    old_list_started, finish_old_list = asyncio.Event(), asyncio.Event()

    async def mock(page, allowed=True):
        calls, legacy = [], []
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            path = url.path
            if path == '/api/access/context':
                flat = dict(context['flat_items'])
                for key in ('guigubahuang.guide', 'mystia.wiki'):
                    flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': None})
            if path != '/api' + GUIDE and not path.startswith(MYSTIA):
                return await route.fulfill(status=404, json={})
            args = {key: values[0] for key, values in parse_qs(url.query).items()}
            calls.append((path, args))
            if not allowed:
                return await route.fulfill(status=403, json={})
            if path == '/api' + GUIDE:
                if sum(p == path for p, _ in calls) == 1:
                    return await route.fulfill(status=503, json={'detail': '攻略暂时不可用'})
                return await route.fulfill(json=guide())
            if path == ASSET:
                return await route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"/>')
            if path == MYSTIA + 'asset/sample.mp3':
                return await route.fulfill(content_type='audio/mpeg', body=b'ID3')
            kind = path.rsplit('/', 1)[-1]
            if kind == 'foods' and args.get('q') == 'slow':
                old_list_started.set()
                await finish_old_list.wait()
                try:
                    return await route.fulfill(json=dict(items=[dict(id=9, name='过期菜品')], page=1, page_size=50, total=1))
                except PlaywrightError:
                    return None
            return await route.fulfill(json=dict(items=items.get(kind, []), page=int(args['page']), page_size=int(args['page_size']), total=80))

        await page.route(re.compile(re.escape(BASE) + r'/api/'), serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1100, 'height': 900})
            calls, legacy = await mock(page)
            await page.add_init_script("""if (!sessionStorage.getItem('game-fixture')) {
                localStorage.setItem('guigubahuang:guide:tab', 'xian-ci');
                localStorage.setItem('guigubahuang:guide:souls', JSON.stringify(Array(3).fill(['火','土','木'])));
                localStorage.setItem('mystia:wiki:list-pane-height', '310');
                sessionStorage.setItem('game-fixture', '1');
            }""")
            await page.goto(BASE + GUIDE + '?ui=1', wait_until='commit')
            await expect(page.get_by_role('alert')).to_contain_text('攻略暂时不可用', timeout=30000)
            await page.get_by_role('button', name='重试', exact=True).click()
            await expect(page.get_by_role('heading', name='合成仙祠甲')).to_be_visible()
            await page.get_by_role('combobox', name='地区').select_option('山顶')
            await expect(page.get_by_role('heading', name='合成仙祠乙')).to_be_visible()
            search_shrine = page.get_by_role('searchbox', name='搜索仙祠、仙人、仙法或效果')
            await search_shrine.fill('提升恢复')
            await expect(page.get_by_role('cell', name='提升恢复')).to_be_visible()
            await page.get_by_role('button', name='悟道', exact=True).click()
            await expect(page.get_by_text('道力 25', exact=True)).to_be_visible()
            await page.get_by_role('combobox', name='道魂1主属性').select_option('土')
            await expect(page.get_by_role('combobox', name='道魂1副属性1')).to_have_value('火')
            await expect(page.get_by_text('道力 24', exact=True)).to_be_visible()
            await expect(page.get_by_text('火二重', exact=True)).to_be_visible()
            await page.get_by_role('table', name='属性与领域效果').get_by_role('button', name='木', exact=True).press('Enter')
            await expect(page.get_by_role('heading', name='木领域')).to_be_visible()
            await page.get_by_role('button', name='仙祠', exact=True).click()
            await expect(search_shrine).to_have_value('提升恢复')
            await page.get_by_role('button', name='悟道', exact=True).click()
            await page.reload(wait_until='commit')
            await expect(page.get_by_role('combobox', name='道魂1主属性')).to_have_value('土', timeout=30000)

            await page.goto(BASE + WIKI + '?ui=1', wait_until='commit')
            detail = page.get_by_role('region', name='图鉴详情')
            await expect(detail.get_by_role('heading', name='虚构菜品')).to_be_visible(timeout=30000)
            await expect(detail.get_by_role('img', name='虚构菜品')).to_be_visible()
            separator = page.get_by_role('separator', name='调整图鉴列表高度')
            await expect(separator).to_have_attribute('aria-valuenow', '310')
            await separator.press('ArrowUp')
            await expect(separator).to_have_attribute('aria-valuenow', '294')
            search = page.get_by_role('searchbox', name='搜索名称、描述、标签、素材')
            await search.fill('slow')
            await asyncio.wait_for(old_list_started.wait(), timeout=10)
            await page.get_by_role('button', name='音频素材', exact=True).click()
            await expect(detail.get_by_role('heading', name='虚构音频')).to_be_visible()
            finish_old_list.set()
            await expect(detail.get_by_role('heading', name='过期菜品')).to_have_count(0)
            await expect(detail.locator('audio')).to_have_attribute('src', MYSTIA + 'asset/sample.mp3')
            audio = page.get_by_role('table', name='音频素材列表')
            sort = audio.get_by_role('button', name='大小', exact=True)
            for order in ('ascending', 'descending', None):
                await sort.click()
                cell = audio.get_by_role('columnheader', name='大小')
                if order:
                    await expect(cell).to_have_attribute('aria-sort', order)
                else:
                    await expect(cell).not_to_have_attribute('aria-sort', re.compile('.+'))
            await page.get_by_role('combobox', name='每页条数').select_option('20')
            await page.get_by_role('button', name='下一页').click()
            await expect(page.get_by_role('button', name='当前页 2，共 4 页')).to_be_visible()
            assert [args for path, args in calls if path == MYSTIA + 'catalog/audio'][-1] == {'page': '2', 'page_size': '20', 'q': 'slow'}

            await page.get_by_role('button', name='稀客', exact=True).click()
            await expect(detail.get_by_role('heading', name='虚构稀客')).to_be_visible()
            await expect(detail.get_by_role('table', name='符卡').get_by_text('虚构符卡')).to_be_visible()
            await expect(detail.get_by_role('table', name='下单请求').get_by_text('x3')).to_be_visible()
            await expect(detail.get_by_role('table', name='下单请求').get_by_text('空条目')).to_have_count(0)
            await expect(detail.get_by_role('table', name='饮品点单请求').get_by_text('想喝清甜')).to_be_visible()
            await expect(detail.get_by_role('table', name='好感请求')).to_be_visible()
            await expect(detail.get_by_text('很好')).to_be_visible()
            await page.get_by_role('button', name='地点', exact=True).click()
            await expect(detail.get_by_role('table', name='普通客人').get_by_text('25%')).to_be_visible()
            await expect(detail.get_by_role('table', name='稀客').get_by_text('解锁后')).to_be_visible()
            await page.get_by_role('button', name='图片素材', exact=True).click()
            image = detail.get_by_role('img', name='像素样例')
            await expect(image).to_be_visible()
            assert await image.evaluate('img => img.style.width') == '64px'
            await page.reload(wait_until='commit')
            await expect(separator).to_have_attribute('aria-valuenow', '294', timeout=30000)
            assert not legacy, legacy

            denied = await browser.new_page()
            denied_calls, denied_legacy = await mock(denied, False)
            for path in (GUIDE, WIKI):
                await denied.goto(BASE + path, wait_until='commit')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_legacy, (denied_calls, denied_legacy)
        finally:
            finish_old_list.set()
            await browser.close()
    print('game guide planner and shrine filters, wiki catalog and details, stale requests and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
