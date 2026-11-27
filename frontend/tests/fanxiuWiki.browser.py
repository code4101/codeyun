"""Exercise native navigation, question editing and lazy catalog against isolated responses."""
import asyncio
import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountWikiCatalog(?:-[^.]+)?\.(?:js|ts)(?:\?|$)')
QUESTION = '/api/fanxiu/lingquan-questions'
ATLAS = '/api/fanxiu/inventory/xianyuan-atlas'
GUIDES = '/api/fanxiu/wiki/guide-videos'
PROFILES = '/api/fanxiu/business-data/player-profiles'
SERVERS = '/api/fanxiu/server-relations'
AUDIO = '/api/fanxiu/resources/wwise/mp3-manifest'
GUIDE_TITLE = '测试筑基攻略'
GIFTED_PERSON = '测试仙缘'
SOURCE = {'source_id': 'sample', 'uploader_name': '样本作者', 'platform': 'bilibili',
          'collections': [{'collection_id': 'intro', 'title': '入门合集', 'url': 'https://example.test/intro',
                           'episode_count': 3}]}
QUESTION_ROW = {'id': 'test-question', 'group_name': '测试分组', 'question': '哪一项属于测试题？',
                'answer': '模拟答案', 'order_index': 4}


async def attach(page, context, allowed=True, signed_in=True, admin=False):
    calls, bridges = [], []
    if signed_in:
        await page.add_init_script("localStorage.setItem('token', 'fixture-wiki-token')")
    page.on('request', lambda request: bridges.append(request.url) if BRIDGE.search(request.url) else None)
    flat = {**context['flat_items']}
    flat['fanxiu.wiki'] = {**flat['fanxiu.wiki'], 'effective_value': allowed, 'visible': allowed}
    user = {'id': 74, 'username': 'fixture-wiki', 'nickname': '图鉴测试账号', 'is_superuser': admin}
    subject = {**context['subject'], 'kind': 'user' if signed_in else 'anonymous',
               'is_authenticated': signed_in, 'user_id': user['id'] if signed_in else None}
    question = dict(QUESTION_ROW)
    sync_started = False

    async def respond(route):
        nonlocal sync_started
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
        if path == PROFILES:
            common = dict(observed_at='2026-11-25 16:00:00', observed_date='2026-11-25', server_name='样本区服',
                          server_order=4, cultivation_level_text='筑基初期')
            rows = [dict(common, name='样本玩家', role_id_text='1001', battle_score=120000),
                    dict(common, name='往期玩家', role_id_text='1001', battle_score=90000,
                         observed_at='2026-11-24 16:00:00', observed_date='2026-11-24'),
                    dict(common, name='样本仙友', role_id_text='1002', battle_score=50000, server_order=2)]
            team = [dict(rows[0], xianlv_team_fight_score_max=180000,
                         xianlv_team_observed_at='2026-11-26 17:00:00')]
            return await route.fulfill(json=dict(count=len(rows), records=rows, daily_records=[],
                                                 xianlv_team_records=team))
        if path == SERVERS:
            return await route.fulfill(json=dict(groups=[dict(key='friendly', label='友好',
                children=[dict(key='realm', label='样本区', servers=[
                    dict(server_id=9001, server_order=4, server_name='样本区服'),
                ])])]))
        if path == AUDIO:
            params = parse_qs(url.query)
            rows = [dict(source_bank='Sample.bnk', kind='bgm', wem_id='410', wem_size='2048', sample_rate='44100',
                         channels='2', duration_seconds='63', encoding='Vorbis', relative_mp3_path='sample/410.mp3',
                         media_url='/api/fanxiu/fixture/audio.mp3', player_url='/api/fanxiu/fixture/player'),
                    dict(source_bank='Menu.bnk', kind='ui', wem_id='420', wem_size='1024', sample_rate='48000',
                         channels='1', duration_seconds='3', encoding='Vorbis', relative_mp3_path='menu/420.mp3',
                         media_url='/api/fanxiu/fixture/audio.mp3')]
            if params.get('query'):
                rows = [row for row in rows if params['query'][0].lower() in row['source_bank'].lower()]
            query_total = len(rows)
            counts = {kind: sum(row['kind'] == kind for row in rows) for kind in ('bgm', 'ui')}
            if params.get('kind'):
                rows = [row for row in rows if row['kind'] == params['kind'][0]]
            return await route.fulfill(json=dict(manifest='fixture', total=2, filtered=len(rows), rows=rows,
                                                 stats=dict(query_total=query_total, query_kinds=counts)))
        if path == '/api/fanxiu/fixture/player':
            return await route.fulfill(content_type='text/html; charset=utf-8', body='<title>独立测试播放器</title>')
        if path == '/api/fanxiu/fixture/audio.mp3':
            return await route.fulfill(content_type='audio/mpeg', body='')
        if path in (ATLAS, ATLAS + '/collect'):
            if request.method == 'POST':
                assert admin
            base_person = dict(reward_kinds=[], rewards=[], gift_options=[], favor_level=1)
            reward = dict(level=4, reward_key=16, item_id=412, name='样本悟境匣', count=2,
                          target_support_mode='自选', optional_items=[dict(item_id=413, name='样本功法')])
            return await route.fulfill(json=dict(
                runtime_updated_at=1794816000, runtime_item_count=2,
                target_gongfa=dict(name='样本功法', upgrade_index=2),
                people=[
                    dict(base_person, npc_id=7, name=GIFTED_PERSON, giftable=True, favor_level=3, gift_option_count=1,
                         target_recommendation_rank=1, target_average_wujing_cost=1200,
                         selectable_rewards=[reward], target_rewards=[reward], selectable_reward_count=1,
                         hobby_groups=[]),
                    dict(base_person, npc_id=8, name='样本敌对', hostile=True, no_gift_description='敌对不可赠'),
                ],
            ))
        if path in (GUIDES, GUIDES + '/sync'):
            if request.method == 'POST':
                assert admin
                sync_started = True
            return await route.fulfill(json=dict(
                status='running' if request.method == 'POST' else 'done' if sync_started else 'idle',
                sources=[SOURCE], total=43, updated_at=1794816000, done_count=2, research_count=1,
                items=[
                    dict(item_id='g1', title=GUIDE_TITLE, uploader_name=SOURCE['uploader_name'], platform='bilibili',
                         source_role='original', description='示例攻略正文', published_at=1794816000,
                         video_id='BVfixture', url='https://example.test/video', is_pinned=True, duration_text='03:15',
                         play_text='1万', download=dict(status='done'),
                         research=dict(status='done', summary='示例研究摘要', media_url='',
                                       document_url='https://example.test/document', transcript_url='https://example.test/transcript',
                                       topics=['准备'], conclusions=['优先检查任务'], timeline=[dict(time=3, label='准备', description='检查物品')],
                                       version_note='样本版本')),
                    dict(item_id='g2', title='测试结丹攻略', uploader_name=SOURCE['uploader_name'], platform='douyin',
                         source_role='guide', description='往期攻略', published_at=1794816200,
                         video_id='g2', url='https://example.test/second'),
                ],
            ))
        return await route.fulfill(status=404, json={})

    await page.route(API, respond)
    await page.route_web_socket('**/api/**', lambda _: None)
    return calls, bridges


async def capture_panels(browser, context, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for width in (1366, 420):
        page = await browser.new_page(viewport={'width': width, 'height': 900}, timezone_id='Asia/Shanghai',
                                      service_workers='block')
        try:
            await attach(page, context, admin=True)
            for tab, title in [('xianyuan', GIFTED_PERSON), ('guide_video', GUIDE_TITLE),
                               ('player_profile', '玩家面板'), ('audio', 'Sample / 410')]:
                await page.goto(BASE + f'/fanxiu/wiki?tab={tab}')
                await expect(page.get_by_role('heading', name=title, exact=True)).to_be_visible()
                if tab == 'player_profile':
                    await expect(page.get_by_text('样本玩家', exact=True)).to_be_visible()
                await page.evaluate('document.fonts.ready')
                await page.locator('.wiki-shell').screenshot(path=directory / f'{tab}-{width}.png', animations='disabled')
        finally:
            await page.close()


async def verify_native_panels(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, bridges = await attach(page, context, admin=True)
        await page.goto(BASE + '/fanxiu/wiki?tab=xianyuan&keep=1#panel')
        atlas = page.get_by_role('region', name='仙缘图鉴')
        await expect(atlas.get_by_role('heading', name=GIFTED_PERSON, exact=True)).to_be_visible()
        search = atlas.get_by_role('searchbox', name='搜索人物或储物')
        await search.fill('样本功法')
        await expect(atlas.get_by_role('table', name='可送礼仙缘')).to_contain_text(GIFTED_PERSON)
        await expect(atlas.get_by_role('link', name='样本功法')).to_have_attribute('href', '/fanxiu/wiki?ui=1&tab=item&id=413')
        await search.fill('样本敌对')
        await expect(atlas.get_by_role('heading', name='样本敌对', exact=True)).to_be_visible()
        await expect(atlas.get_by_text('敌对不可赠')).to_be_visible()
        await search.fill('')
        separator = atlas.get_by_role('separator')
        original = int(await separator.get_attribute('aria-valuenow'))
        await separator.press('ArrowDown')
        await expect(separator).to_have_attribute('aria-valuenow', str(original + 16))
        await atlas.get_by_role('button', name='从游戏更新').click()
        await expect(atlas.get_by_role('status')).to_contain_text('已更新 2 位已开放仙缘')

        await page.get_by_role('link', name='攻略视频', exact=True).click()
        await expect(page).to_have_url(re.compile(r'tab=guide_video&keep=1#panel$'))
        guide = page.get_by_role('region', name='攻略视频')
        await expect(guide.get_by_role('heading', name=GUIDE_TITLE)).to_be_visible()
        await expect(guide.get_by_role('heading', name='攻略研究')).to_be_visible()
        await expect(guide.get_by_text('优先检查任务')).to_be_visible()
        await guide.get_by_role('combobox', name='攻略来源').select_option(SOURCE['source_id'])
        await expect(guide.get_by_role('navigation', name='作者合集')).to_contain_text('入门合集')
        keyword = guide.get_by_role('searchbox', name='搜索标题、作者或视频号')
        await keyword.fill('筑基')
        async with page.expect_request(lambda request: urlsplit(request.url).path == GUIDES
                                       and parse_qs(urlsplit(request.url).query).get('query') == ['筑基']):
            await keyword.press('Enter')
        await guide.get_by_role('button', name='下一页').click()
        await expect(guide.get_by_role('button', name=re.compile('当前页 2'))).to_be_visible()
        await guide.get_by_role('row', name=re.compile('测试结丹攻略')).click()
        await expect(guide.get_by_role('heading', name='测试结丹攻略')).to_be_visible()
        await guide.get_by_role('button', name='同步来源').click()
        await expect(guide.get_by_role('status')).to_contain_text('已同步 2 条攻略视频')
        assert any(params.get('page') == ['2'] and params.get('query') == ['筑基'] and params.get('source_id') == ['sample']
                   for method, path, params in calls if method == 'GET' and path == GUIDES), calls
        assert [path for method, path, _ in calls if method == 'POST'] == [ATLAS + '/collect', GUIDES + '/sync'], calls
        assert not bridges, bridges
    finally:
        await page.close()

    page = await browser.new_page(service_workers='block')
    try:
        calls, bridges = await attach(page, context)
        for tab, headline, command in [('xianyuan', GIFTED_PERSON, '从游戏更新'), ('guide_video', GUIDE_TITLE, '同步来源')]:
            await page.goto(BASE + f'/fanxiu/wiki?tab={tab}')
            await expect(page.get_by_role('heading', name=headline, exact=True)).to_be_visible()
            await expect(page.get_by_role('button', name=command)).to_have_count(0)
        assert all(method == 'GET' for method, _, _ in calls) and not bridges, (calls, bridges)
    finally:
        await page.close()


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
            if directory := os.environ.get('CODEYUN_WIKI_PANEL_SCREENSHOTS'):
                await capture_panels(browser, context, Path(directory))
                print('Captured the Wiki atlas and guide video panels at desktop and mobile widths')
                return
            await verify_native_panels(browser, context)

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
            submit = page.get_by_role('button', name='搜索', exact=True)
            await expect(submit).to_be_enabled()
            await submit.focus()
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
            await denied.goto(BASE + '/fanxiu/wiki?tab=guide_video')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert not calls and not bridges, (calls, bridges)
            print('Fanxiu Wiki React quiz, native panels, legacy catalog, navigation and route permissions passed')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
