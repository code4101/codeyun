"""Exercise native navigation, question editing and lazy catalog against isolated responses."""
import asyncio
import os
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
CATALOG_WORKSPACE = re.compile(r'/WikiCatalogWorkspace(?:-[^.]+)?\.(?:js|tsx)(?:\?|$)')
QUESTION = '/api/fanxiu/lingquan-questions'
ATLAS = '/api/fanxiu/inventory/xianyuan-atlas'
GUIDES = '/api/fanxiu/wiki/guide-videos'
PROFILES = '/api/fanxiu/business-data/player-profiles'
SERVERS = '/api/fanxiu/server-relations'
AUDIO = '/api/fanxiu/resources/wwise/mp3-manifest'
REWARDS = '/api/fanxiu/resources/doupotd/reward-configs'
REWARD = '/api/fanxiu/resources/doupotd/reward-config'
REWARD_NAME = '样本首通奖励'
ENHANCE_GROUPS = '/api/fanxiu/resources/digitdoor/enhance-groups'
ENHANCE_GROUP = '/api/fanxiu/resources/digitdoor/enhance-group'
WIKI_LINKS = '/api/fanxiu/resources/wiki/link-targets'
LINGJIE_CARDS = '/api/fanxiu/resources/gongfa/lingjie-feature-cards'
LINGJIE_CARD = '/api/fanxiu/resources/gongfa/lingjie-feature-card'
LINGJIE_NAME = '样本灵界功法'
MAIL = '/api/fanxiu/mail-records'
MAIL_SYNC = MAIL + '/sync-runtime'
ITEM_CARDS = '/api/fanxiu/resources/items/cards/by-ids'
ITEM_SEARCH = '/api/fanxiu/resources/items/cards'
ITEM_DETAIL = '/api/fanxiu/resources/items/card'
ITEM_NAME = '样本凌霄灵符'
ITEM_FIXTURES = [
    dict(id=5101, name=ITEM_NAME, quality_name='紫', type_name='材料', sub_type_name='灵符', icon='fixture-char',
         icon_quality='high_reuse', effect_detail_preview='样本详细效果', description_preview='图鉴样本简介',
         terms=['样本灵符'], progression_counts={'star': 1, 'upgrade': 1}),
    dict(id=5102, name='样本丹药', quality_name='蓝', type_name='丹药', icon='fixture-char'),
]
BAG = '/api/fanxiu/business-data/storage-bag'
BAG_SYNC = BAG + '/sync'
BAG_FLOWER = '样本仙花'
BAG_ABSENT = '样本道具包'
BAG_ROWS = [
    dict(base_id=2101, atlas_order=1, num=3, auto_claim=False, note='样本备注', average_yield='灵石 ×2',
         item=dict(name=BAG_FLOWER, quality_name='紫', type_name='材料', icon='fixture-char', description='增加25点友好度')),
    dict(base_id=2102, atlas_order=2, num=0, auto_claim=False, note='',
         item=dict(name=BAG_ABSENT, quality_name='蓝', type_name='礼包')),
    dict(base_id=2103, atlas_order=3, num=1, auto_claim=True, note='',
         item=dict(name='样本魔道令', quality_name='橙', type_name='材料', icon='fixture-char')),
]
MAIL_TITLE = '样本活动奖励'
MAIL_ROWS = [
    dict(id='m1', mail_key='m1', title=MAIL_TITLE, locked=True, create_time_text='2025-11-12 09:30:00',
         payload=dict(mail_content_text='样本邮件正文', mail_rewards=[dict(item_id=2007, amount=2, item_name='样本道具')])),
    dict(id='m2', mail_key='m2', title=MAIL_TITLE, execution_status='claimed', create_time_text='2025-11-11 08:12:00',
         payload=dict(mail_rewards=[dict(item_id=2007, amount=6, item_name='样本道具')])),
    dict(id='m3', mail_key='m3', title='样本未知附件', source='packet_orphan_action', create_time_text='2025-11-10 16:40:00'),
]
LEVELS = '/api/fanxiu/resources/digitdoor/level-configs'
LEVEL = '/api/fanxiu/resources/digitdoor/level-config'
CHARACTERS = '/api/fanxiu/resources/digitdoor/character-cards'
CHARACTER = '/api/fanxiu/resources/digitdoor/character-card'
PARTNERS = '/api/fanxiu/resources/doupotd/partner-cards'
PARTNER = '/api/fanxiu/resources/doupotd/partner-card'
PARTNER_NAME = '样本斗破角色'
PROTOCOL = '/api/fanxiu/resources/protocol-semantics'
ASSETS = '/api/fanxiu/resources/asset/manifest'
ASSET_PREVIEWS = '/api/fanxiu/resources/asset/preview-manifest'
ASSET_IMAGE = '/api/fanxiu/resources/icon?name=fixture-char'
ASSET_NAME = '样本素材归属'
VISUALS = '/api/fanxiu/resources/visual/manifest'
SIMILARITY = '/api/fanxiu/resources/visual/similarity'
VISUAL_NAME = '样本图标'
VISUAL_ROWS = [
    dict(name=VISUAL_NAME, asset_group='icon', category='item_or_ui_icon', source_kind='atlas_sprite',
         media_path='icons/sample.png', source_path='atlas/sample', atlas_key='样本图集', path_id='11', width=40, height=40,
         bytes=1536, media_url=ASSET_IMAGE),
    dict(name='样本切片', asset_group='sprite', category='sprite', source_kind='atlas_sprite',
         media_path='sprites/sample.png', width=64, height=48, media_url=ASSET_IMAGE),
]
ASSET_ROWS = [
    dict(asset_id='semantic:sample', name=ASSET_NAME, asset_group='item', semantic_group='item', semantic_id='sample',
         semantic_summary='样本用途说明', semantic_visual_count=1, semantic_variant_count=2,
         semantic_visual_media_urls=[ASSET_IMAGE], semantic_visual_names='样本业务图', linked_asset_count=2),
    dict(asset_id='mesh/sample', name='样本模型', asset_group='model', source_kind='model', category='demo',
         relative_path='sample/model.asset', bytes=1536, mesh_vertices=20, mesh_faces=8, visible_data_type='mesh_model'),
    dict(asset_id='icon/example', name='样本图集', asset_group='item', source_kind='ui', category='atlas',
         relative_path='sample/atlas.asset', bytes=100),
]
PROTOCOL_NAME = 'SampleOverview'
PROTOCOL_ROWS = [dict(id='1', packet=PROTOCOL_NAME, direction='服务端返回', operation='overview', role='详情',
                      authority_class='server', read_fields='sample_name', handler_names='HandleSample',
                      flow_kind='response', state_sinks='样本状态', semantic_note='样本语义'),
                 dict(id='2', packet='SampleHistory', operation='history', role='列表', msg_fields='sample_history')]
PARTNER_ROWS = [dict(id=621, name=PARTNER_NAME, icon='fixture-char', positioning='远程', skill_name='样本斗技',
                     compose_card_count=1, skill_description_preview='抽取样本道具', terms=['角色词条']),
                dict(id=622, name='样本斗破同伴', icon='missing-char')]
CHARACTER_NAME = '样本数字门角色'
CHARACTER_ROWS = [dict(id=73, name=CHARACTER_NAME, icon='fixture-char', quality_label='上', positioning='输出',
                       skill_name='样本神通', door_effect_count=1, skill_description_preview='使用样本道具', terms=['搜索词条']),
                  dict(id=81, name='样本第二角色', icon='missing-char')]
LEVEL_NAME = '样本试炼关卡'
LEVEL_ROWS = [dict(id=102, name=LEVEL_NAME, stage=1, layer=2, sub_layer=1, door_count=2, reward_preview='样本道具x2'),
              dict(id=205, name='样本下一章', stage=2, layer=5)]
ENHANCE_NAME = '样本强化组'
ENHANCE_ROWS = [dict(id=47, char_id=51, name=ENHANCE_NAME, enhance_count=2, condition_count=1,
                     mutex_count=1, enhance_preview='初阶试炼 / 进阶试炼'),
                dict(char_id=52, name='样本第二组', enhance_count=1)]
REWARD_ROWS = [
    dict(source_table='Level', config_id=410, name=REWARD_NAME, stage=1, layer=3, sub_layer=2,
         reward_count=1, reward_title='首次通关', reward_items='样本仙玉x5', raw_rewards='ITEM:2007:5',
         items=[dict(item_id=2007, item_name='样本仙玉', count=5, quality_name='稀有',
                     reward_result=dict(runtime_reward_type=1, runtime_reward_type_name='Item_Item',
                                        code=2007, amount=5, extra_mark=0, note='omits extraMark'))]),
    dict(source_table='DoupoPreLevelReward', config_id=410, name='样本章节预览', layer=2,
         reward_count=1, reward_items='样本灵石', items=[dict(item_id=2008, item_name='样本灵石', count=2)]),
]
GUIDE_TITLE = '测试筑基攻略'
GIFTED_PERSON = '测试仙缘'
SOURCE = {'source_id': 'sample', 'uploader_name': '样本作者', 'platform': 'bilibili',
          'collections': [{'collection_id': 'intro', 'title': '入门合集', 'url': 'https://example.test/intro',
                           'episode_count': 3}]}
QUESTION_ROW = {'id': 'test-question', 'group_name': '测试分组', 'question': '哪一项属于测试题？',
                'answer': '模拟答案', 'order_index': 4}


async def attach(page, context, allowed=True, signed_in=True, admin=False, mail_allowed=True, mail_rows=MAIL_ROWS,
                 bag_write=True, item_data=False, item_retry=False, activity_note=False, activity_editable=False,
                 activity_total=1, catalog_filters=False, catalog_rows=False):
    calls, catalog_workspaces = [], []
    if signed_in:
        await page.add_init_script("localStorage.setItem('token', 'fixture-wiki-token')")
    page.on('request', lambda request: catalog_workspaces.append(request.url) if CATALOG_WORKSPACE.search(request.url) else None)
    flat = {**context['flat_items']}
    flat['fanxiu.wiki'] = {**flat['fanxiu.wiki'], 'effective_value': allowed, 'visible': allowed}
    user = {'id': 74, 'username': 'fixture-wiki', 'nickname': '图鉴测试账号', 'is_superuser': admin}
    subject = {**context['subject'], 'kind': 'user' if signed_in else 'anonymous',
               'is_authenticated': signed_in, 'user_id': user['id'] if signed_in else None}
    question = dict(QUESTION_ROW)
    bag_rows = [dict(row) for row in BAG_ROWS]
    sync_started = False
    note = dict(id=7204, version=3, title='样本活动笔记', content='<p>样本活动笔记正文</p>', format_type='html',
                can_edit=activity_editable, created_at=1700000000000, updated_at=1700000000000,
                custom_fields=[['__fanxiu_activity_id', 'string', '5401']])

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
        if activity_note and path in ('/api/notes/query', '/api/notes/7204'):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            body = request.post_data_json if request.method in ('POST', 'PUT') else {}
            calls.append((request.method, path, body))
            if path.endswith('/query'):
                return await route.fulfill(json={'nodes': [{**note, 'content': ''}], 'edges': []})
            if request.method == 'PUT':
                if not activity_editable:
                    return await route.fulfill(status=403, json={'detail': '只读笔记'})
                note.update(body)
                note['version'] += 1
            return await route.fulfill(json=note)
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
        if path == ITEM_SEARCH:
            params = parse_qs(url.query)
            maps = {'quality_name': ['紫', '蓝'], 'type_key': ['material', 'medicine'],
                    'sub_type_key': ['talisman', 'pill'], 'icon_quality': ['high_reuse', 'high_reuse'],
                    'icon_name': ['fixture-char', 'fixture-char'], 'small_icon_quality': ['', ''], 'small_icon_name': ['', '']}
            eligible = [(i, row) for i, row in enumerate(ITEM_FIXTURES) if item_data and
                        params.get('query', [''])[0] in row['name']]
            options, index = {}, {}
            for key, values in maps.items():
                index[key] = {value: [str(row['id']) for i, row in eligible if values[i] == value] for value in dict.fromkeys(values) if value}
                options[key] = [dict(value=value, label={'material': '材料', 'medicine': '丹药', 'talisman': '灵符',
                                                         'high_reuse': '高复用'}.get(value, value), count=len(ids))
                                for value, ids in index[key].items()]
            rows = [row for i, row in eligible if all(not params.get(key) or params[key][0] == values[i] for key, values in maps.items())]
            return await route.fulfill(json=dict(items=rows, total=len(rows), stats={}, catalog_path='sample/items',
                quality_options=options['quality_name'], type_options=options['type_key'], sub_type_options=options['sub_type_key'],
                icon_quality_options=options['icon_quality'], high_reuse_icon_options=options['icon_name'],
                small_icon_quality_options=options['small_icon_quality'], high_reuse_small_icon_options=options['small_icon_name'],
                facet_index=dict(rows=index, object_ids=[str(row['id']) for _, row in eligible])))
        if path == ITEM_DETAIL:
            row = next(row for row in ITEM_FIXTURES if str(row['id']) == parse_qs(url.query)['item_id'][0])
            effects = [dict(kind='sample', title='样本详细效果', description='获得 8 点护盾')]
            if item_retry:
                if sum(path == ITEM_DETAIL for _, path, _ in calls) == 1:
                    effects = []
                else:
                    effects.append(dict(kind='spiritual_body', title='样本灵体',
                                        description='一阶：伤害提升5%\n二阶：伤害提升10%\n三阶：伤害提升15%'))
            return await route.fulfill(json=dict(catalog_path='sample/items', card=dict(
                **row, description='图鉴样本简介', effect_description='恢复 25 点灵力', type='7', sub_type='12',
                icon_source_table='SampleItem', icon_source_field='icon', icon_reuse_count=2, source_row_key='sample-row',
                source_table='SampleItem', effect_details=effects,
                optional_gift_rewards=[dict(id=5102, name='样本丹药', count=2)],
                progression=dict(star=[dict(title='初星', star=1, describe='样本升星效果')],
                                 upgrade=[dict(title='进阶', grade=1, describe='样本强化效果')]),
                first_time_hint=dict(label='样本时间线', date='2025-11-01', time='09:30', confidence='high'))))
        if path == '/api/fanxiu/resources/gongfa/cards':
            facets = dict(quality_family_options=[dict(value='fixture-family', label='样本体系', count=4)],
                          skill_type_options=[dict(value='fixture-skill', label='样本技能', count=2)]) if catalog_filters else {}
            rows = [dict(id=5501, name='样本功法', quality_name='珍品', effect_preview='样本功法预览')] if catalog_rows else []
            return await route.fulfill(json=dict(items=rows, total=len(rows), stats={}, catalog_path='sample/gongfa', **facets))
        if catalog_rows and path == '/api/fanxiu/resources/gongfa/card':
            progression = dict(star=[dict(star=1, title='星级样本', describe='升星样本')],
                               upgrade=[dict(grade=1, title='进阶样本', describe='升级样本')])
            return await route.fulfill(json=dict(card=dict(id=5501, name='样本功法', description='样本功法正文',
                                                quality_name='珍品', terms=['样本术语'], progression=progression,
                                                skills=[dict(id=21, name='样本主技能', describe='技能正文'),
                                                        dict(id=22, name='样本副技能', describe='副技能正文')],
                                                consume_items=[dict(id=5102, name='样本丹药', count=2)]),
                                                catalog_path='sample/gongfa'))
        if catalog_rows and path == '/api/fanxiu/resources/gongfa/homemake-static-detail':
            return await route.fulfill(json=dict(source='样本配置', warnings=['样本警告'], counts=dict(rows=1),
                                                rows=[dict(section='sample', active_state='active', rich_text='功法效果样本')]))
        if catalog_rows and path == '/api/fanxiu/resources/gongfa/homemake-buff-parameter-semantics':
            return await route.fulfill(json=dict(counts=dict(groups=1, candidate_rows=1, unique_buff_ids=1),
                                                items=[dict(group_key='sample', buff_name='样本机制',
                                                            buff_desc='机制内容样本', link_count=0, links=[])]))
        if catalog_rows and path == '/api/fanxiu/resources/gongfa/homemake-xianshu-formula-catalog':
            return await route.fulfill(json=dict(counts=dict(feature_groups=1, rows=1),
                                                groups=[dict(feature_group='sample', side_feature_names='样本公式',
                                                             sample_rendered_plain='公式正文样本')]))
        if catalog_rows and path == '/api/fanxiu/resources/hot-update/gongfa-special-faze-catalog':
            return await route.fulfill(json=dict(selected=dict(group=dict(stage_count=1, faze_count=1, effect_types='7'),
                effect_types=[dict(effect_type='7', tip_texts='特殊法则样本')], stages=[], reasons=[])))
        if activity_note and path in ('/api/fanxiu/resources/activities/cards', '/api/fanxiu/resources/activities/card'):
            card = dict(id=5401, name='样本修行活动', description='样本活动说明')
            if catalog_rows:
                card.update(reward_preview='样本活动预览', first_time_hint=dict(
                    label='开始时间', date=date.today().isoformat(), time='09:30',
                    source='Activity.startTime', kind='activity_start', confidence='high'))
            if path.endswith('/cards'):
                facets = dict(kind_options=[dict(value='fixture-kind', label='样本形态', count=3)],
                              time_options=[dict(value='fixture-time', label='样本时间', count=2)],
                              activity_type_options=[dict(value='fixture-type', label='样本玩法', count=1)]) if catalog_filters else {}
                return await route.fulfill(json=dict(items=[card], total=activity_total, stats={},
                                                    catalog_path='sample/activity', **facets))
            if catalog_rows:
                card.update(description='<color=#af6400>活动详情样本</color>', join_condition_description='完成样本前置任务',
                            end_time='18:00', open_condition='境界条件', source_row_key='sample-activity',
                            reward_sections=[
                                dict(key='sample', title='样本活动奖励', count=1, rows=[
                                    dict(row_key='sample-1', title='样本任务奖励', costs=['灵石 10'],
                                         reward_items=[dict(id=5102, name='样本丹药', count=2)])]),
                                dict(key='rank_reward', title='样本排行档位', count=2, rows=[
                                    dict(row_key='rank-1', rank_start=1, rank_end=1, title='样本第一档',
                                         reward_items=[dict(id=5102, name='样本丹药', count=6)]),
                                    dict(row_key='rank-2', rank_start=2, rank_end=2, title='样本第二档',
                                         reward_items=[dict(id=5102, name='样本丹药', count=2)])])],
                            challenge_sections=[dict(key='sample', title='样本试炼', levels=[
                                dict(level_id=1, name='样本第一关', clear_reward_text='首通样本', find_reward_text='探索样本')])])
            return await route.fulfill(json=dict(card=card, catalog_path='sample/activity'))
        if path in (MAIL, MAIL_SYNC):
            if request.headers.get('authorization') != 'Bearer fixture-wiki-token':
                return await route.fulfill(status=401, json={'detail': '请登录后继续'})
            if not mail_allowed:
                return await route.fulfill(status=403, json={'detail': '没有访问邮件快照的权限'})
            if path == MAIL_SYNC:
                assert request.method == 'POST'
                return await route.fulfill(json=dict(ok=True, complete=True, record_count=len(mail_rows)))
            assert parse_qs(url.query) == dict(limit=['5000'], source=['runtime_memory'], include_absent=['true'])
            return await route.fulfill(json=dict(ok=True, count=len(mail_rows), records=mail_rows))
        if path == ITEM_CARDS:
            return await route.fulfill(json=dict(cards=[dict(id=2007, name='样本道具', icon='fixture-char')]))
        if path == BAG or path.startswith(BAG + '/'):
            if request.headers.get('authorization') != 'Bearer fixture-wiki-token':
                return await route.fulfill(status=401, json={'detail': '请登录后继续'})
            if request.method != 'GET' and not bag_write:
                return await route.fulfill(status=403, json={'detail': '没有修改储物袋的权限'})
            if path in (BAG, BAG_SYNC):
                assert request.method == ('POST' if path == BAG_SYNC else 'GET')
                return await route.fulfill(json=dict(ok=True, state='complete' if path == BAG_SYNC else 'cached',
                    bag=dict(source='storage_bag_runtime_atlas', complete=True, items=bag_rows, atlas_count=len(bag_rows),
                             current_type_count=2, zero_count=sum(row['num'] == 0 for row in bag_rows), stack_count=3)))
            identity, _, field = path.removeprefix(BAG + '/atlas/').partition('/')
            row = next(row for row in bag_rows if row['base_id'] == int(identity))
            if request.method == 'DELETE':
                assert not field and row['num'] == 0
                bag_rows.remove(row)
                return await route.fulfill(json=dict(ok=True, deleted=True, base_id=int(identity), atlas_count=len(bag_rows)))
            assert request.method == 'PUT'
            key = 'auto_claim' if field == 'auto-claim' else 'note'
            assert list(request.post_data_json) == [key]
            row[key] = request.post_data_json[key]
            return await route.fulfill(json=dict(ok=True, base_id=int(identity), **{key: row[key]}))
        if path in (LINGJIE_CARDS, LINGJIE_CARD):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            primary = dict(gongfa_id=701, name=LINGJIE_NAME, icon='fixture-char', quality=6, main_pin_count=3,
                           jie_count=1, star_count=1, main_feature_names='样本主词条')
            if path == LINGJIE_CARDS:
                rows = [primary, *(dict(gongfa_id=number, name=f'样本功法{number}') for number in range(702, 722))]
                matches = [row for row in rows if params.get('query', [''])[0] in row['name']]
                start, size = int(params['offset'][0]), int(params['limit'][0])
                return await route.fulfill(json=dict(items=matches[start:start + size], total=len(matches),
                                                     catalog_path='sample/lingjie', stats={}))
            identity = int(params['gongfa_id'][0])
            if identity != 701:
                return await route.fulfill(json=dict(gongfa_id=identity, name=f'样本功法{identity}'))
            return await route.fulfill(json=dict(
                **primary, description='样本简介', items=[dict(id=2007, name='样本道具', icon='fixture-char')],
                main_features=[dict(id=101, feature_type=1, groups=[301], expanded_groups=[
                    dict(feature_group=301, target_kinds=['main_pin'], sample_names='展开的主词条')])],
                main_pin_rows=[dict(id=900 + pin, pin=pin, name='样本词条', describe=f'伤害提升{pin * 5}%')
                               for pin in range(1, 4)],
                jie_rows=[dict(id=910, name='样本进阶', jie=1, param=[20], describe='样本进阶效果')],
                star_rows=[dict(id=920, name='样本升星', star=1, describe='样本升星效果')],
                runtime_summary=dict(timeline_count=1, careers=['jian'], damage_families=[
                    dict(family_id='sample', hit_count=2, hit_times_ms='500、1500', total_hurt_percent=50,
                         hurt_percents='25、25')], timeline_samples=[dict(timeline_id=971, q_desc='样本时间线')])))
        if path in (VISUALS, SIMILARITY):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            query_rows = [row for row in VISUAL_ROWS if params.get('query', [''])[0] in row['name']]
            if path == SIMILARITY:
                assert request.method == 'POST' and params['max_prefilter'] == ['800'] and 'query' not in params
                assert b'name="image"' in request.post_data_buffer and b'image/png' in request.post_data_buffer
                query_rows = [dict(row, similarity_rank=index, similarity_percent=96.5, phash_distance=2, dhash_distance=5)
                              for index, row in enumerate(reversed(query_rows), start=1)]
            group = params.get('asset_group', [''])[0]
            rows = [row for row in query_rows if not group or row['asset_group'] == group]
            return await route.fulfill(json=dict(rows=rows, total=len(VISUAL_ROWS), filtered=len(rows), stats=dict(
                query_total=len(query_rows), prefiltered=17 if path == SIMILARITY else 0,
                query_asset_groups={key: sum(row['asset_group'] == key for row in query_rows) for key in ('icon', 'sprite')})))
        if path in (ASSETS, ASSET_PREVIEWS):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            if path == ASSETS:
                assert params['catalog_view'] == ['semantic']
                needle = params.get('query', [''])[0]
                group = params.get('asset_group', [''])[0]
                query_rows = [row for row in ASSET_ROWS if needle in row['name']]
                rows = [row for row in query_rows if not group or row['asset_group'] == group]
                return await route.fulfill(json=dict(rows=rows, filtered=len(rows), total=len(ASSET_ROWS), stats=dict(
                    query_total=len(query_rows), query_asset_groups={key: sum(row['asset_group'] == key for row in query_rows)
                                                                    for key in ('item', 'model')})))
            preview = dict(media_path='sample.svg', media_url=ASSET_IMAGE)
            if params['path'] == ['sample/atlas.asset']:
                rows = [dict(preview, name='样本原图', kind='sprite', object_type='Sprite', width=40, height=40, is_original_image=True)]
            else:
                assert params['path'] == ['sample/model.asset']
                rows = [dict(preview, name='样本结构图', kind='summary_svg')]
            return await route.fulfill(json=dict(items=rows))
        if path == PROTOCOL:
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            assert params['limit'] == ['2000'] and params['edge_limit'] == ['3000']
            feature = params['feature'][0]
            rows = PROTOCOL_ROWS if feature == 'bluestarsea' else [dict(id='3', packet='SampleOther', role='详情', operation='overview')]
            filtered = [row for row in rows if params.get('role', [row['role']])[0] == row['role']
                        and params.get('operation', [row['operation']])[0] == row['operation']
                        and params.get('query', [''])[0].lower() in row['packet'].lower()]
            edges = [dict(source_type='packet', source=PROTOCOL_NAME, edge='reads', target_type='field', target='sample_name'),
                     dict(source_type='operation', source='history', edge='records', target_type='field', target='sample_history')]
            return await route.fulfill(json=dict(feature=feature, title='样本协议',
                available_features=[dict(key='bluestarsea', title='BlueStarSea'), dict(key='faze', title='Faze')],
                counts=dict(filtered_rows=len(filtered), by_role={'详情': 1, '列表': 1, '隐藏': 0},
                            by_operation={'overview': 1, 'history': 1}), items=filtered, edges=edges,
                outputs=dict(semantics='sample-semantics.csv', edges='sample-edges.csv')))
        if path == '/api/fanxiu/resources/icon':
            if parse_qs(url.query).get('name') == ['fixture-char']:
                return await route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><path fill="#285a86" d="M0 0h40v40H0z"/><circle cx="20" cy="20" r="12" fill="#f7d28d"/></svg>')
            return await route.fulfill(status=404, body='')
        if path in (PARTNERS, PARTNER):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            if path == PARTNERS:
                needle = params.get('query', [''])[0]
                rows = [row for row in PARTNER_ROWS if needle in row['name']]
                return await route.fulfill(json=dict(items=rows, total=len(rows), stats={}))
            key = params['partner_id'][0]
            if key != '621':
                return await route.fulfill(json=dict(card=PARTNER_ROWS[1] if key == '622' else dict(id=key, name='页外斗破角色')))
            reward = dict(item=dict(name='样本奖励'), count=3)
            entry = dict(card_id=83, title='样本三星卡', chance_text='25%')
            buff = dict(id=582, source_kind='base', type_name='样本增益', semantic_flags=['uses_damage'], damage='18%',
                        trigger_buff_ids=[584], flow=dict(hint='样本派生说明', categories=['add_buff'], function_count=2,
                        flow_step_count=3, key_functions=[dict(name='DoSample', categories=['entry', 'random_gate'])]))
            card = dict(PARTNER_ROWS[0], skill_description_rich='使用<color=#017077>样本道具</color>释放斗技',
                        skills=[dict(id=81, skill_name='样本斗技一', skill_type=2, skill_description='命中2次')],
                        logic_skills=[dict(id=77, damage=100, runtime=dict(timeline_ids=[63], buffs=[buff]))],
                        draw_sources=[dict(id=9, item=dict(name='样本抽卡券', icon='fixture-char'), total_weight=4, entries=[entry], rewards=[reward])],
                        compose_quality_sources=[dict(id=7, quality_name='稀有', entries=[entry])],
                        compose_progress_rewards=[dict(id=2, progress=10, rewards=[reward])],
                        compose_cards=[dict(id=83, title='样本三星卡', quality_name='稀有', star=3, show_item=dict(icon='missing-char'),
                                            attrs=[dict(key='ATTACK', label='攻击', text='攻击 +18')])],
                        strengths=[dict(id=89, level=5, skill_name='样本强化斗技', skill_description='命中增加1次')],
                        level_summary=dict(min_level=1, max_level=60, level_count=60, default_skill=[77]), model=604,
                        unlock_description='通关解锁')
            card.pop('terms')
            return await route.fulfill(json=dict(card=card))
        if path in (CHARACTERS, CHARACTER):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            if path == CHARACTERS:
                needle = params.get('query', [''])[0]
                rows = [row for row in CHARACTER_ROWS if needle in row['name']]
                return await route.fulfill(json=dict(items=rows, total=len(rows), stats={}))
            key = params['character_id'][0]
            if key != '73':
                return await route.fulfill(json=dict(card=CHARACTER_ROWS[1] if key == '81' else dict(id=key, name='页外数字门角色')))
            buff = dict(id=11, damage_text='17%', duration=0, timeline_id=41)
            skill = dict(id=187, skill_name='样本局内技能', skill_icon='missing-char', level_show=3, skill_description='追加2次',
                         runtime=dict(cd_ms=2500, buffs=[buff]), show_condition='等级达到3')
            card = dict(CHARACTER_ROWS[0], skill_description='使用<color=#017077>样本道具</color>强化神通', skills=[skill],
                        door_effects=[dict(id=210, effect_show_plain='样本门效果', show_tips='门效果提示', skills=[skill])],
                        logic_skills=[dict(id=178, buff_ids=[11], buffs=[buff])],
                        skill_enhance_effects=[dict(id=88, ext_penetrate=2, buff=buff)], min_level=1, max_level=60,
                        level_milestones=[dict(level=20, attrs={'ATTACK':18}, default_skill=[187], default_skill_enhance=[88])],
                        level_count=60, model=500)
            card.pop('terms')
            return await route.fulfill(json=dict(card=card))
        if path in (LEVELS, LEVEL):
            params = parse_qs(url.query)
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            if path == LEVELS:
                needle = params.get('query', [''])[0]
                stage = params.get('stage', [''])[0]
                rows = [row for row in LEVEL_ROWS if needle in row['name'] and (not stage or stage == str(row['stage']))]
                return await route.fulfill(json=dict(items=rows, total=len(rows), stats={}, stage_options=[
                    dict(id=1, name='样本第一章', level_count=1), dict(id=2, name='样本第二章', level_count=1)]))
            key = params['level_id'][0]
            if key != '102':
                row = LEVEL_ROWS[1] if key == '205' else dict(id=key, name='页外关卡')
                return await route.fulfill(json=dict(item=row))
            reward = dict(id=511, count=2, item=dict(name='样本道具', quality_name='稀有'),
                          reward_result=dict(runtime_reward_type=1, runtime_reward_type_name='Item_Item', amount=2))
            option = dict(effect_id=12, door_type_label='追加', effect_show='追加一枚', display_text='样本门效果')
            details = dict(LEVEL_ROWS[0], recommend_tips='携带<color=#017077>样本道具</color>进入试炼', reward_show_title='样本通关奖励',
                reward_items=[reward], customized_types=[3], door_type_counts={'3': 2}, monster=[107],
                door_refresh=dict(effect_pools=[dict(customized_type=3, semantic_label='样本门池', effect_count=1,
                                                     effect_options=[option])],
                                  points=[dict(point_id=2, level=102, start_refresh_time=8, side_label='左侧', effect_options=[option])]),
                monster_refresh=dict(monsters=[dict(monster_id=107, name='样本怪物', default_skills=[dict(id=501)])],
                                     points=[dict(id=3, level=102, refresh_wave=1, monster_id=107, monster_name='样本怪物')]))
            return await route.fulfill(json=dict(item=details, stage=dict(id=1, title='样本第一章', reward_items=[reward])))
        if path in (ENHANCE_GROUPS, ENHANCE_GROUP):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            if path == ENHANCE_GROUP:
                group_id = params['group_id'][0]
                if group_id == '47':
                    group = dict(char_id=51, name=ENHANCE_NAME, description='<color=#017077>样本道具</color>增加10点',
                                 enhances=[dict(id=101, name='初阶试炼'),
                                           dict(id=102, name='进阶试炼', quality_label='上', type_label='连击',
                                                description='追加2次', condition_raw='PR / MU / TCLV',
                                                prereqs=[dict(id=101, name='初阶试炼')], mutexes=[dict(id=103, name='互斥强化')],
                                                level_ranges=[dict(min_level=2, max_level=5)],
                                                unlock_show=[dict(id=104, name='后续试炼')])])
                else:
                    group = dict(char_id=group_id, name='样本第二组' if group_id == '52' else '页外强化组')
                return await route.fulfill(json=dict(group=group))
            needle = params.get('query', [''])[0]
            rows = [row for row in ENHANCE_ROWS if needle in row['name']]
            return await route.fulfill(json=dict(items=rows, total=len(rows), stats={}))
        if path == WIKI_LINKS:
            target = dict(alias='样本道具', tab='item', id=511, title='样本道具')
            return await route.fulfill(json=dict(items=[target] if any('样本道具' in value for value in request.post_data_json['texts']) else []))
        if path in (REWARDS, REWARD):
            assert request.headers.get('authorization') == 'Bearer fixture-wiki-token'
            params = parse_qs(url.query)
            if path == REWARD:
                assert params == {'source_table': ['Level'], 'config_id': ['999']}
                return await route.fulfill(json=dict(item=dict(source_table='Level', config_id=999, name='页外奖励')))
            needle = params.get('query', [''])[0]
            rows = [row for row in REWARD_ROWS if needle in (row['name'] + row['reward_items'])]
            if not needle and params.get('offset', ['0'])[0] != '0':
                rows = [dict(source_table='Level', config_id=411, name='样本后续关卡')]
            return await route.fulfill(json=dict(items=rows, total=55 if not needle else len(rows), stats={}))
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
    return calls, catalog_workspaces


async def paste_visual_sample(page):
    await page.evaluate("""() => {
        const clipboardData = new DataTransfer();
        const bytes = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8ZkAAAAASUVORK5CYII='), c => c.charCodeAt(0));
        clipboardData.items.add(new File([bytes], 'fixture.png', {type: 'image/png'}));
        document.activeElement.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData}));
    }""")


async def capture_panels(browser, context, directory):
    directory.mkdir(parents=True, exist_ok=True)
    targets = [('xianyuan', GIFTED_PERSON), ('guide_video', GUIDE_TITLE), ('player_profile', '玩家面板'),
               ('audio', 'Sample / 410'), ('doupotd_reward', REWARD_NAME), ('digitdoor_enhance', ENHANCE_NAME),
               ('digitdoor_level', LEVEL_NAME), ('digitdoor', CHARACTER_NAME), ('doupotd', PARTNER_NAME),
               ('protocol', PROTOCOL_NAME), ('asset', ASSET_NAME), ('visual', VISUAL_NAME), ('mail', None),
               ('storage_bag', '储物袋'), ('item', ITEM_NAME)]
    selected_tabs = os.environ.get('CODEYUN_WIKI_SCREENSHOT_TABS', '').split(',')
    for width in (1366, 420):
        page = await browser.new_page(viewport={'width': width, 'height': 900}, timezone_id='Asia/Shanghai',
                                      service_workers='block')
        try:
            await attach(page, context, admin=True, item_data=True)
            for tab, title in targets:
                if selected_tabs != [''] and tab not in selected_tabs:
                    continue
                await page.goto(BASE + f'/fanxiu/wiki?tab={tab}')
                if title is not None:
                    await expect(page.get_by_role('heading', name=title, exact=True)).to_be_visible()
                if tab == 'mail':
                    await expect(page.get_by_role('button', name=MAIL_TITLE, exact=True)).to_be_visible()
                    await expect(page.get_by_alt_text('样本道具').first).to_have_js_property('complete', True)
                if tab == 'storage_bag':
                    await expect(page.get_by_role('link', name=BAG_FLOWER)).to_be_visible()
                if tab == 'player_profile':
                    await expect(page.get_by_text('样本玩家', exact=True)).to_be_visible()
                if tab in ('digitdoor_enhance', 'digitdoor_level', 'digitdoor', 'doupotd'):
                    await expect(page.get_by_role('link', name='样本道具', exact=True)).to_have_count(1)
                if tab in ('digitdoor', 'doupotd'):
                    await expect(page.locator('.object-detail .object-icon')).to_have_class(re.compile('icon-loaded'))
                await page.evaluate('document.fonts.ready')
                await page.locator('.wiki-shell').screenshot(path=directory / f'{tab}-{width}.png', animations='disabled')
                if tab == 'item':
                    progression = page.locator('.object-section').filter(has=page.get_by_role('heading', name='进阶链'))
                    await progression.screenshot(path=directory / f'{tab}-{width}-progression.png', animations='disabled')
                if tab == 'visual':
                    await paste_visual_sample(page)
                    await expect(page.get_by_role('heading', name='样本切片')).to_be_visible()
                    await expect(page.get_by_text('候选 17', exact=True)).to_be_visible()
                    await page.locator('.wiki-shell').screenshot(path=directory / f'{tab}-{width}-similarity.png', animations='disabled')
                if tab == 'mail':
                    await page.get_by_role('tab', name='标题汇总').click()
                    await expect(page.get_by_role('table').get_by_text('锁定1', exact=True)).to_be_visible()
                    await page.locator('.wiki-shell').screenshot(path=directory / f'{tab}-{width}-summary.png', animations='disabled')
                if tab == 'storage_bag':
                    await page.get_by_role('button', name=re.compile('资源')).click()
                    await expect(page.get_by_text('总友好度', exact=True)).to_be_visible()
                    await page.locator('.wiki-shell').screenshot(path=directory / f'{tab}-{width}-resource.png', animations='disabled')
                if tab == 'asset':
                    await page.get_by_role('button', name=re.compile('样本模型')).click()
                    await expect(page.get_by_role('link', name='打开预览 样本结构图')).to_have_count(1)
                    await page.locator('.wiki-shell').screenshot(path=directory / f'{tab}-{width}-derived.png', animations='disabled')
                if tab in ('digitdoor_level', 'digitdoor', 'doupotd'):
                    detail = page.locator('.object-detail')
                    headings = {'digitdoor_level': ('门效果池', '怪物波次'), 'digitdoor': ('局内技能', '技能逻辑'),
                                'doupotd': ('技能逻辑', '来源与概率', '卡牌档位')}[tab]
                    for name in headings:
                        await detail.get_by_role('heading', name=name, exact=True).evaluate(
                            '(heading) => heading.closest("section").scrollIntoView({block:"start"})')
                        await detail.screenshot(path=directory / f'{tab}-{width}-{name}.png', animations='disabled')
        finally:
            await page.close()


async def verify_native_panels(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context, admin=True)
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
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()

    page = await browser.new_page(service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        for tab, headline, command in [('xianyuan', GIFTED_PERSON, '从游戏更新'), ('guide_video', GUIDE_TITLE, '同步来源')]:
            await page.goto(BASE + f'/fanxiu/wiki?tab={tab}')
            await expect(page.get_by_role('heading', name=headline, exact=True)).to_be_visible()
            await expect(page.get_by_role('button', name=command)).to_have_count(0)
        assert all(method == 'GET' for method, _, _ in calls) and not catalog_workspaces, (calls, catalog_workspaces)
    finally:
        await page.close()


async def verify_native_profile_audio(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.clock.install()
        await page.goto(BASE + '/fanxiu/wiki?tab=player_profile')
        profile = page.get_by_role('region', name='玩家面板')
        ranks = profile.get_by_role('table', name='玩家排名')
        await expect(ranks.get_by_role('row').nth(1)).to_contain_text('样本玩家')
        await expect(ranks.get_by_role('row').nth(1)).to_contain_text('18万')
        await expect(ranks.get_by_text('往期玩家')).to_have_count(0)
        await expect(profile.get_by_role('region', name='区服关系')).to_contain_text('样本区服')
        await ranks.get_by_role('button', name=re.compile('^战力')).click()
        await expect(ranks.get_by_role('row').nth(1)).to_contain_text('样本仙友')
        await expect(ranks.get_by_role('row').nth(1).get_by_role('cell').first).to_have_text('2')
        search = page.get_by_role('textbox', name='图鉴搜索')
        await search.fill('样本玩家 1001')
        await expect(ranks.get_by_role('row')).to_have_count(2)
        await search.press('Enter')
        await page.wait_for_function("JSON.parse(localStorage.getItem('fanxiu:wiki:search-history') || '{}').player_profile?.includes('样本玩家 1001')")
        async with page.expect_request(lambda request: urlsplit(request.url).path == PROFILES):
            await page.clock.fast_forward(15000)
        await page.get_by_role('link', name='仙缘', exact=True).click()
        await expect(page.get_by_role('heading', name=GIFTED_PERSON, exact=True)).to_be_visible()
        previous_profile_reads = sum(path == PROFILES for _, path, _ in calls)
        await page.clock.fast_forward(15000)
        assert sum(path == PROFILES for _, path, _ in calls) == previous_profile_reads, calls

        await page.goto(BASE + '/fanxiu/wiki?tab=audio&id=menu%2F420.mp3&keep=1#panel')
        audio = page.get_by_role('region', name='音乐图鉴')
        await expect(audio.get_by_role('heading', name='Menu / 420')).to_be_visible()
        await expect(audio.locator('audio')).to_have_attribute('src', '/api/fanxiu/fixture/audio.mp3')
        await page.evaluate("""() => {
          window.testOpen = [];
          window.open = (...args) => { window.testOpen.push(args); return null; };
        }""")
        await audio.get_by_role('button', name=re.compile('独立播放')).click()
        assert await page.evaluate("window.testOpen[0][0].startsWith('blob:')"), calls
        assert 'menu/420.mp3' in await page.evaluate("async () => (await fetch(window.testOpen[0][0])).text()")
        await audio.get_by_role('button', name='Sample / 410').click()
        await expect(audio.get_by_role('heading', name='Sample / 410')).to_be_visible()
        await expect(page).to_have_url(re.compile(r'id=sample%2F410.mp3.*keep=1#panel$'))
        await audio.get_by_role('button', name=re.compile('独立播放')).click()
        assert urlsplit(await page.evaluate('window.testOpen[1][0]')).path == '/api/fanxiu/fixture/player'
        await audio.get_by_role('button', name=re.compile('^UI ')).click()
        await expect(audio.get_by_role('heading', name='Menu / 420')).to_be_visible()
        await audio.get_by_role('textbox', name='图鉴搜索').fill('Menu')
        async with page.expect_request(lambda request: urlsplit(request.url).path == AUDIO
                                       and parse_qs(urlsplit(request.url).query).get('query') == ['Menu']):
            await audio.get_by_role('textbox', name='图鉴搜索').press('Enter')
        assert all(method == 'GET' for method, _, _ in calls) and not catalog_workspaces, (calls, catalog_workspaces)
    finally:
        await page.close()


async def verify_doupo_rewards(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=doupotd_reward&id=999&keep=1#panel')
        rewards = page.get_by_role('region', name='斗破奖励图鉴')
        await expect(rewards.get_by_role('heading', name='页外奖励')).to_be_visible()
        await rewards.get_by_role('button', name=re.compile(REWARD_NAME)).click()
        await expect(rewards.get_by_role('heading', name=REWARD_NAME)).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['Level:410']
        await expect(rewards.get_by_text('未写 extraMark，客户端按 0 处理')).to_be_visible()
        await expect(rewards.get_by_text('extraMark 0', exact=True)).to_be_visible()
        await rewards.get_by_role('button', name=re.compile('样本章节预览')).click()
        await expect(rewards.get_by_role('heading', name='样本章节预览')).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['DoupoPreLevelReward:410']
        await rewards.get_by_role('button', name='下一页').click()
        await expect(rewards.get_by_role('heading', name='样本后续关卡')).to_be_visible()
        assert any(path == REWARDS and params.get('offset') == ['50'] for _, path, params in calls)
        await rewards.get_by_role('combobox', name='每页条数').select_option('20')
        await expect(rewards.get_by_role('heading', name=REWARD_NAME)).to_be_visible()
        assert any(path == REWARDS and params.get('limit') == ['20'] for _, path, params in calls)
        search = rewards.get_by_role('textbox', name='图鉴搜索')
        await search.fill('样本灵石')
        await search.press('Enter')
        await expect(rewards.get_by_role('heading', name='样本章节预览')).to_be_visible()
        await page.wait_for_function("JSON.parse(localStorage.getItem('fanxiu:wiki:search-history') || '{}').doupotd_reward?.includes('样本灵石')")
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        await page.goto(BASE + '/fanxiu/wiki?tab=doupotd_reward&q=不存在')
        await expect(rewards.get_by_text('没有匹配斗破奖励')).to_be_visible()
        await expect(rewards.get_by_text('未选择斗破奖励')).to_be_visible()
        await expect(search).to_have_value('不存在')
        assert sum(path == REWARD for _, path, _ in calls) == 1 and not catalog_workspaces, (calls, catalog_workspaces)
    finally:
        await page.close()


async def verify_digit_door_enhancements(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=digitdoor_enhance&id=999&keep=1#panel')
        catalog = page.get_by_role('region', name='数字门强化图鉴')
        await expect(catalog.get_by_role('heading', name='页外强化组')).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(ENHANCE_NAME)).click()
        await expect(catalog.get_by_role('heading', name=ENHANCE_NAME)).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['47']
        assert any(path == ENHANCE_GROUP and params['group_id'] == ['47'] for _, path, params in calls)
        await expect(catalog.locator('.detail-meta')).to_contain_text('Group 51')
        await expect(catalog.get_by_text('前置 初阶试炼(101) · 等级 Lv2-5 · 互斥 互斥强化(103)', exact=True)).to_be_visible()
        await expect(catalog.get_by_text('后续 后续试炼(104)', exact=True)).to_be_visible()
        link = catalog.get_by_role('link', name='样本道具', exact=True)
        await expect(link).to_have_attribute('href', '/fanxiu-resource/item/511')
        await link.hover()
        await expect(catalog.locator('.fanxiu-resource-preview')).to_contain_text('样本道具')
        await catalog.get_by_role('button', name=re.compile('样本第二组')).click()
        await expect(catalog.get_by_role('heading', name='样本第二组')).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['52']
        await catalog.get_by_role('button', name=re.compile(ENHANCE_NAME)).click()
        await expect(catalog.get_by_role('heading', name=ENHANCE_NAME)).to_be_visible()
        assert sum(path == ENHANCE_GROUP and params['group_id'] == ['47'] for _, path, params in calls) == 1
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('样本第二组')
        await search.press('Enter')
        await expect(catalog.get_by_role('heading', name='样本第二组')).to_be_visible()
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        assert any(path == ENHANCE_GROUPS and params.get('query') == ['样本第二组'] for _, path, params in calls)
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_digit_door_levels(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=digitdoor_level&id=999&keep=1#panel')
        catalog = page.get_by_role('region', name='数字门关卡图鉴')
        await expect(catalog.get_by_role('heading', name='页外关卡')).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(LEVEL_NAME)).click()
        await expect(catalog.get_by_role('heading', name=LEVEL_NAME)).to_be_visible()
        for heading in ('通关奖励', '章节预览奖励', '刷门配置', '门效果池', '刷门时间轴', '怪物波次', '配置字段'):
            await expect(catalog.get_by_role('heading', name=heading, exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('amount 2', exact=True)).to_have_count(2)
        await expect(catalog.get_by_text('8s', exact=True)).to_have_count(1)
        await expect(catalog.get_by_role('link', name='样本道具', exact=True)).to_have_attribute('href', '/fanxiu-resource/item/511')
        stage = catalog.get_by_role('combobox', name='章节', exact=True)
        await stage.select_option('2')
        await expect(catalog.get_by_role('heading', name='样本下一章')).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['205']
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('试炼')
        await search.press('Enter')
        await expect(catalog.get_by_text('没有匹配数字门关卡')).to_be_visible()
        assert any(path == LEVELS and params.get('query') == ['试炼'] and params.get('stage') == ['2']
                   for _, path, params in calls)
        await page.get_by_role('link', name='数字门强化', exact=True).click()
        await expect(page.get_by_role('heading', name=ENHANCE_NAME)).to_be_visible()
        await page.get_by_role('link', name='数字门关卡', exact=True).click()
        await expect(stage).to_have_value('2')
        await page.reload()
        await expect(stage).to_have_value('2')
        await expect(catalog.get_by_role('heading', name='样本下一章')).to_be_visible()
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_digit_door_characters(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=digitdoor&id=999&keep=1#panel')
        catalog = page.get_by_role('region', name='数字门角色图鉴')
        await expect(catalog.get_by_role('heading', name='页外数字门角色')).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(CHARACTER_NAME)).click()
        await expect(catalog.get_by_role('heading', name=CHARACTER_NAME)).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['73']
        await expect(catalog.locator('.object-detail .object-icon')).to_have_class(re.compile('icon-loaded'))
        await expect(catalog.get_by_text('搜索词条', exact=True)).to_be_visible()
        for heading in ('局内技能', '门效果', '技能逻辑', '强化效果', '等级节点', '配置摘要'):
            await expect(catalog.get_by_role('heading', name=heading, exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('3级 · CD 2.5s', exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('样本局内技能 · 3级 · CD 2.5s', exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('时长 0', exact=True)).to_have_count(3)
        await expect(catalog.get_by_text('穿透 +2', exact=True)).to_have_count(1)
        await expect(catalog.get_by_role('link', name='样本道具', exact=True)).to_have_attribute('href', '/fanxiu-resource/item/511')
        await catalog.get_by_role('button', name=re.compile('样本第二角色')).click()
        await expect(catalog.get_by_role('heading', name='样本第二角色')).to_be_visible()
        portrait = catalog.locator('.object-detail .object-icon')
        await expect(portrait.locator('img')).to_have_count(0)
        await expect(portrait.get_by_text('样', exact=True)).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(CHARACTER_NAME)).click()
        await expect(catalog.get_by_role('heading', name=CHARACTER_NAME)).to_be_visible()
        assert sum(path == CHARACTER and params.get('character_id') == ['73'] for _, path, params in calls) == 1
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('第二')
        await search.press('Enter')
        await expect(catalog.get_by_role('heading', name='样本第二角色')).to_be_visible()
        assert any(path == CHARACTERS and params.get('query') == ['第二'] for _, path, params in calls)
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        await page.get_by_role('link', name='数字门关卡', exact=True).click()
        await expect(page.get_by_role('heading', name=LEVEL_NAME)).to_be_visible()
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_doupo_characters(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=doupotd&id=999&keep=1#panel')
        catalog = page.get_by_role('region', name='斗破角色图鉴')
        await expect(catalog.get_by_role('heading', name='页外斗破角色')).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(PARTNER_NAME)).click()
        await expect(catalog.get_by_role('heading', name=PARTNER_NAME)).to_be_visible()
        assert parse_qs(urlsplit(page.url).query)['id'] == ['621']
        await expect(catalog.get_by_text('角色词条', exact=True)).to_be_visible()
        for heading in ('局内技能', '技能逻辑', '来源与概率', '卡牌档位', '角色强化', '配置摘要'):
            await expect(catalog.get_by_role('heading', name=heading, exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('DoSample · 概率', exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('派生 584', exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('样本三星卡 25%', exact=True)).to_have_count(2)
        await expect(catalog.get_by_text('攻击 +18', exact=True)).to_have_count(1)
        await expect(catalog.get_by_text('通关解锁', exact=True)).to_have_count(1)
        await expect(catalog.get_by_role('link', name='样本道具', exact=True)).to_have_attribute('href', '/fanxiu-resource/item/511')
        await catalog.get_by_role('button', name=re.compile('样本斗破同伴')).click()
        await expect(catalog.get_by_role('heading', name='样本斗破同伴')).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(PARTNER_NAME)).click()
        await expect(catalog.get_by_role('heading', name=PARTNER_NAME)).to_be_visible()
        assert sum(path == PARTNER and params.get('partner_id') == ['621'] for _, path, params in calls) == 1
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('同伴')
        await search.press('Enter')
        await expect(catalog.get_by_role('heading', name='样本斗破同伴')).to_be_visible()
        assert any(path == PARTNERS and params.get('query') == ['同伴'] for _, path, params in calls)
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        await page.get_by_role('link', name='斗破奖励', exact=True).click()
        await expect(page.get_by_role('heading', name=REWARD_NAME)).to_be_visible()
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_protocol_catalog(browser, context):
    page = await browser.new_page(viewport={'width': 420, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=protocol&id=SampleHistory&keep=1#panel')
        catalog = page.get_by_role('region', name='协议图鉴')
        detail = catalog.get_by_label('协议详情')
        await expect(detail.get_by_role('heading', name='SampleHistory')).to_be_in_viewport()
        await expect(detail.get_by_role('heading', name='相关边 1')).to_have_count(1)
        await expect(detail.get_by_text('operation:history -> field:sample_history', exact=True)).to_have_count(1)
        await catalog.get_by_role('button', name=re.compile(PROTOCOL_NAME)).click()
        await expect(detail.get_by_role('heading', name=PROTOCOL_NAME)).to_be_visible()
        await expect(detail.get_by_text('样本语义', exact=True)).to_have_count(1)
        assert parse_qs(urlsplit(page.url).query)['id'] == [PROTOCOL_NAME]
        await detail.get_by_text('来源', exact=True).click()
        await expect(detail.get_by_text('sample-edges.csv', exact=True)).to_be_visible()
        roles = catalog.get_by_role('group', name='角色')
        ops = catalog.get_by_role('group', name='操作')
        await expect(roles.get_by_role('button', name=re.compile('隐藏'))).to_have_count(0)
        await roles.get_by_role('button', name=re.compile('列表')).click()
        await expect(detail.get_by_role('heading', name='SampleHistory')).to_be_visible()
        async with page.expect_request(lambda req: urlsplit(req.url).path == PROTOCOL
                                       and parse_qs(urlsplit(req.url).query).get('operation') == ['history']):
            await ops.get_by_role('button', name=re.compile('history')).click()
        await expect(ops.get_by_role('button', name=re.compile('history'))).to_have_attribute('aria-pressed', 'true')
        await catalog.get_by_role('button', name='Faze', exact=True).click()
        await expect(detail.get_by_role('heading', name='SampleOther')).to_be_visible()
        await expect(roles.get_by_role('button', name='全部')).to_have_attribute('aria-pressed', 'true')
        await expect(ops.get_by_role('button', name='全部')).to_have_attribute('aria-pressed', 'true')
        assert any(path == PROTOCOL and values.get('role') == ['列表'] and values.get('operation') == ['history']
                   for _, path, values in calls)
        await page.get_by_role('link', name='斗破奖励', exact=True).click()
        await expect(page.get_by_role('heading', name=REWARD_NAME)).to_be_visible()
        assert not catalog_workspaces, catalog_workspaces
        await page.get_by_role('link', name='道具', exact=True).click()
        await expect(page.get_by_role('textbox', name='图鉴搜索')).to_be_visible()
        await page.get_by_role('link', name='逆向资料', exact=True).click()
        await page.get_by_role('link', name='协议', exact=True).click()
        await expect(detail.get_by_role('heading', name='SampleOther')).to_be_visible()
        await expect(catalog.get_by_role('button', name='Faze', exact=True)).to_have_attribute('aria-pressed', 'true')
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('no result')
        await search.press('Enter')
        await expect(catalog.get_by_text('没有匹配协议')).to_be_visible()
        assert any(path == PROTOCOL and values.get('query') == ['no result'] for _, path, values in calls)
        assert 'id' not in parse_qs(urlsplit(page.url).query)
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
    finally:
        await page.close()


async def verify_static_asset_catalog(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=asset&id=mesh%2Fsample&keep=1#panel')
        catalog = page.get_by_role('region', name='素材图鉴')
        detail = catalog.get_by_label('配置详情')
        await expect(detail.get_by_role('heading', name='样本模型')).to_be_visible()
        await expect(detail.get_by_role('link', name='打开预览 样本结构图')).to_have_attribute('href', ASSET_IMAGE)
        await expect(detail.get_by_text('顶点 20 / 面 8')).to_have_count(1)
        await expect(detail.get_by_text(re.compile('对象摘要示意'))).to_have_count(1)
        await catalog.get_by_role('button', name=re.compile('样本图集')).click()
        await expect(detail.get_by_role('heading', name='原始图片')).to_have_count(1)
        await expect(detail.get_by_role('link', name='打开图片 样本原图')).to_have_attribute('target', '_blank')
        await catalog.get_by_role('button', name=re.compile(ASSET_NAME)).click()
        await expect(detail.get_by_role('heading', name='语义归属')).to_have_count(1)
        await expect(detail.get_by_role('link', name='打开图片 样本业务图')).to_have_attribute('href', ASSET_IMAGE)
        previews = [params.get('path') for _, path, params in calls if path == ASSET_PREVIEWS]
        assert previews == [['sample/model.asset'], ['sample/atlas.asset']], previews
        group = catalog.get_by_role('group', name='类型')
        await expect(group.get_by_role('button', name=re.compile('功能'))).to_be_disabled()
        async with page.expect_request(lambda req: urlsplit(req.url).path == ASSETS
                                       and parse_qs(urlsplit(req.url).query).get('asset_group') == ['model']):
            await group.get_by_role('button', name=re.compile('模型')).click()
        await expect(detail.get_by_role('heading', name='样本模型')).to_be_visible()
        await expect(page).to_have_url(re.compile(r'id=mesh%2Fsample'))
        assert parse_qs(urlsplit(page.url).query)['id'] == ['mesh/sample']
        async with page.expect_request(lambda req: urlsplit(req.url).path == ASSETS
                                       and parse_qs(urlsplit(req.url).query).get('limit') == ['20']):
            await catalog.get_by_role('combobox', name='每页条数').select_option('20')
        await expect(detail.get_by_role('heading', name='样本模型')).to_be_visible()
        assert any(path == ASSETS and params.get('limit') == ['20'] for _, path, params in calls)
        await page.reload()
        await expect(group.get_by_role('button', name=re.compile('模型'))).to_have_attribute('aria-pressed', 'true')
        await expect(detail.get_by_role('heading', name='样本模型')).to_be_visible()
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('无匹配')
        await search.press('Enter')
        await expect(catalog.get_by_text('没有匹配素材')).to_be_visible()
        assert 'id' not in parse_qs(urlsplit(page.url).query)
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_activity_note(browser, context, *, editable=False, screenshot=None):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, _ = await attach(page, context, activity_note=True, activity_editable=editable)
        await page.goto(BASE + '/fanxiu/wiki?tab=activity&id=5401')
        await expect(page.get_by_role('heading', name='样本修行活动', exact=True)).to_be_visible()
        await expect(page.get_by_role('link', name='文档 7204')).to_have_attribute('href', '/doc/7204')
        await expect(page.get_by_text('样本活动笔记正文', exact=True)).to_be_visible()
        panel = page.locator('.activity-note-section')
        content = panel.locator('[contenteditable=true]').last
        if editable:
            await expect(content).to_be_visible()
        else:
            await expect(content).to_have_count(0)
        if screenshot is not None:
            await panel.screenshot(path=screenshot, animations='disabled')
        if editable:
            await panel.get_by_role('button', name='权重：0', exact=True).press('Enter')
            weight = panel.get_by_role('textbox', name='权重', exact=True)
            await weight.fill('12')
            async with page.expect_response(lambda response: response.url.endswith('/api/notes/7204')
                                            and response.request.method == 'PUT') as saving:
                await weight.press('Enter')
            assert (await saving.value).ok
            assert any(method == 'PUT' and body.get('weight') == 12 for method, _, body in calls), calls
            await page.reload()
            await expect(panel.get_by_role('button', name='权重：12', exact=True)).to_be_visible()
            body = panel.locator('[data-slate-editor][contenteditable=true]')
            await body.press('End')
            async with page.expect_response(lambda response: response.url.endswith('/api/notes/7204')
                                            and response.request.method == 'PUT') as saving:
                await asyncio.wait_for(page.keyboard.insert_text('追加正文'), timeout=5)
            assert (await saving.value).ok
            assert any(method == 'PUT' and '样本活动笔记正文追加正文' in data.get('content', '')
                       for method, _, data in calls), calls
            await page.reload()
            await expect(panel.get_by_text('样本活动笔记正文追加正文', exact=True)).to_be_visible()
        queries = [body for method, path, body in calls if method == 'POST' and path == '/api/notes/query']
        assert any(any(rule.get('field') == 'custom_fields.__fanxiu_activity_id' and rule.get('value') == '5401'
                       for rule in body['rules']) for body in queries), queries
        await page.get_by_role('tab', name='文档', exact=True).click()
        await expect(page.locator('.activity-document-row').filter(has_text='样本修行活动')).to_be_visible()
        assert any(method == 'GET' and path == '/api/notes/7204' for method, path, _ in calls), calls
        await page.get_by_role('link', name='道具', exact=True).click()
        await expect(page.get_by_role('region', name='道具图鉴')).to_be_visible()
        await expect(page.get_by_text('样本活动笔记正文', exact=True)).to_have_count(0)
        if not editable:
            assert not any(method == 'PUT' for method, _, _ in calls)
    finally:
        await page.close()


async def verify_activity_pagination(browser, context, *, screenshot=None):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    path = '/api/fanxiu/resources/activities/cards'
    try:
        calls, _ = await attach(page, context, activity_note=True, activity_total=135)
        await page.goto(BASE + '/fanxiu/wiki?tab=activity')
        pager = page.locator('.object-pagination')
        status = pager.locator('.pagination-status')
        await expect(status).to_have_text(re.compile(r'1\s*/3'))
        if screenshot is not None:
            await pager.screenshot(path=screenshot, animations='disabled')

        def request_matches(response, offset, limit):
            url = urlsplit(response.url)
            query = parse_qs(url.query)
            return url.path == path and query.get('offset') == [str(offset)] and query.get('limit') == [str(limit)]

        async with page.expect_response(lambda response: request_matches(response, 50, 50)):
            await pager.get_by_role('button', name='下一页').click()
        await expect(status).to_have_text(re.compile(r'2\s*/3'))
        await status.press('Enter')
        page_field = pager.get_by_role('textbox', name='当前页，共 3 页')
        await expect(page_field).to_be_focused()
        await page_field.fill('1')
        await page_field.press('Escape')
        await expect(status).to_have_text(re.compile(r'2\s*/3'))
        await status.dblclick()
        await page_field.fill('999')
        async with page.expect_response(lambda response: request_matches(response, 100, 50)):
            await page_field.press('Enter')
        await expect(pager.get_by_role('button', name='下一页')).to_be_disabled()
        await expect(status).to_have_text(re.compile(r'3\s*/3'))

        async with page.expect_response(lambda response: request_matches(response, 0, 20)):
            await pager.get_by_role('combobox', name='每页条数').select_option('20')
        await expect(status).to_have_text(re.compile(r'1\s*/7'))
        assert [(query.get('offset'), query.get('limit')) for method, url, query in calls
                if method == 'GET' and url == path] == [
                    (['0'], ['50']), (['50'], ['50']), (['100'], ['50']), (['0'], ['20']),
                ], calls
    finally:
        await page.close()


async def verify_catalog_filters(browser, context, *, screenshots=None, phase='after'):
    for tab, changes in (
        ('activity', [('样本形态', 'kind_key', 'fixture-kind'), ('样本时间', 'time_kind', 'fixture-time'),
                      ('样本玩法', 'activity_type', 'fixture-type')]),
        ('gongfa', [('样本体系', 'quality_family_name', 'fixture-family'), ('样本技能', 'skill_type_name', 'fixture-skill')]),
    ):
        page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
        try:
            calls, _ = await attach(page, context, activity_note=True, catalog_filters=True)
            await page.goto(BASE + f'/fanxiu/wiki?tab={tab}&keep=1#panel')
            panel = page.locator('.wiki-catalog-filters' if phase == 'after' else '.facet-panel')
            await expect(panel.get_by_role('button', name=re.compile(changes[-1][0]))).to_be_visible()
            if screenshots is not None:
                await panel.screenshot(path=screenshots / f'{phase}-{tab}.png', animations='disabled')
            path = f'/api/fanxiu/resources/{"activities" if tab == "activity" else "gongfa"}/cards'
            for label, key, value in changes:
                option = panel.get_by_role('button', name=re.compile(label))
                async with page.expect_response(lambda response: urlsplit(response.url).path == path
                                                and parse_qs(urlsplit(response.url).query).get(key) == [value]) as search:
                    await option.click()
                assert (await search.value).ok
                await expect(option).to_have_class(re.compile(r'\bactive\b'))
            if tab == 'activity':
                async with page.expect_response(lambda response: urlsplit(response.url).path == path
                                                and parse_qs(urlsplit(response.url).query).get('server_scope') == ['current']):
                    await panel.get_by_role('combobox').select_option('current')
                await panel.get_by_role('tab', name='文档', exact=True).click()
                await expect(panel.get_by_role('tab', name='文档', exact=True)).to_have_attribute('aria-selected', 'true')
                await expect(panel.get_by_role('button', name=re.compile('隐藏时间超过30天'))).to_be_visible()
                await expect(panel.get_by_role('button', name=re.compile('样本形态'))).to_have_count(0)
            await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
            assert all(method == 'GET' for method, url, _ in calls if url == path), calls
        finally:
            await page.close()


async def verify_catalog_sidebar(browser, context, *, screenshots=None, phase='after'):
    for width in (1366, 420) if screenshots is not None else (1366,):
        for tab, name, object_id in (('gongfa', '样本功法', 5501), ('activity', '样本修行活动', 5401)):
            page = await browser.new_page(viewport={'width': width, 'height': 900}, service_workers='block')
            try:
                await attach(page, context, activity_note=True, catalog_rows=True)
                await page.goto(BASE + f'/fanxiu/wiki?tab={tab}&keep=1#panel')
                sidebar = page.locator('.fanxiu-wiki-page .object-list')
                row = sidebar.get_by_role('button', name=re.compile(name))
                await expect(row).to_have_class(re.compile(r'\bselected\b'))
                await expect(page.get_by_role('heading', name=name, exact=True)).to_be_visible()
                if phase == 'after':
                    await expect(sidebar.locator('.wiki-catalog-scroll > .object-row')).to_have_count(1)
                if screenshots is not None:
                    await sidebar.screenshot(path=screenshots / f'{phase}-{tab}-{width}.png', animations='disabled')
                if tab == 'gongfa':
                    await row.click(button='right')
                    await expect(page.get_by_role('button', name='在独立页面打开')).to_be_visible()
                    await page.keyboard.press('Escape')
                    await expect(page.get_by_role('button', name='在独立页面打开')).to_be_hidden()
                    continue
                await page.get_by_role('tab', name='文档', exact=True).click()
                document = sidebar.locator('.activity-document-row')
                await expect(document.get_by_role('link', name='打开独立文档')).to_have_attribute('href', '/doc/7204')
                await document.press('Space')
                await expect(document).to_have_class(re.compile(r'\bselected\b'))
                if screenshots is not None:
                    await sidebar.screenshot(path=screenshots / f'{phase}-document-{width}.png', animations='disabled')
                await page.get_by_role('tab', name='日程', exact=True).click()
                timeline = sidebar.locator('.activity-period-scroll')
                await expect(timeline.get_by_role('button', name=re.compile(name))).to_have_count(1)
                await expect(timeline.locator('.activity-period-day.today')).to_have_count(1)
                await expect(timeline.locator('.activity-period-block .activity-period-segment')).not_to_have_count(0)
                await page.wait_for_function('(element) => element.scrollLeft > 0', arg=await timeline.element_handle())
                if screenshots is not None:
                    await page.mouse.move(0, 0)
                    await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
                    await sidebar.screenshot(path=screenshots / f'{phase}-period-{width}.png', animations='disabled')
                assert parse_qs(urlsplit(page.url).query)['id'] == [str(object_id)]
                await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
            finally:
                await page.close()


async def verify_activity_detail(browser, context, *, screenshots=None, phase='after'):
    for width in (1366, 420) if screenshots is not None else (1366,):
        page = await browser.new_page(viewport={'width': width, 'height': 900}, service_workers='block')
        try:
            await attach(page, context, activity_note=True, catalog_rows=True)
            await page.goto(BASE + '/fanxiu/wiki?tab=activity&id=5401', wait_until='commit')
            detail = page.locator('.fanxiu-wiki-page .object-detail')
            if phase == 'after':
                await expect(detail.locator('.wiki-activity-detail')).to_have_count(1)
            await expect(detail.get_by_role('heading', name='样本修行活动')).to_be_visible()
            await expect(detail.get_by_text('活动详情样本', exact=True)).to_be_visible()
            await expect(detail.get_by_text('完成样本前置任务', exact=True)).to_be_visible()
            await expect(detail.get_by_text('境界条件', exact=True)).to_be_visible()
            await expect(detail.get_by_text('样本活动笔记正文', exact=True)).to_be_visible()
            await expect(detail.get_by_role('link', name='样本丹药 x2')).to_have_attribute('href', '/fanxiu-resource/item/5102')
            delta = detail.get_by_role('link', name='样本丹药 +4', exact=True)
            await expect(delta).to_have_class(re.compile(r'activity-rank-delta-chip positive'))
            await expect(delta).to_have_attribute('href', '/fanxiu-resource/item/5102')
            assert await delta.get_attribute('data-fanxiu-resource-link') is None
            await detail.get_by_text('关卡明细', exact=True).click()
            await expect(detail.get_by_text('样本第一关', exact=True)).to_be_visible()
            await expect(detail.get_by_text('首通样本', exact=True)).to_be_visible()
            await detail.get_by_text('来源', exact=True).click()
            await expect(detail.get_by_text('sample-activity', exact=True)).to_be_visible()
            if screenshots is not None:
                await page.mouse.move(0, 0)
                await page.evaluate('() => document.fonts.ready')
                await page.add_style_tag(content='.fanxiu-wiki-page .object-detail { height: auto !important;'
                                         ' max-height: none !important; overflow: visible !important; }')
                for part, selector in (('head', '.detail-head'), ('note', '.activity-note-section'),
                                       ('intro', '.intro-section'), ('challenge', '.activity-challenge-section'),
                                       ('reward', '.object-section:has(.activity-reward-list)'),
                                       ('rank', '.object-section:has(.activity-rank-delta-table)'), ('source', '.source-details')):
                    await detail.locator(selector).screenshot(path=screenshots / f'{phase}-{part}-{width}.png',
                                                              animations='disabled')
        finally:
            await page.close()


async def verify_gongfa_detail(browser, context, *, screenshots=None, phase='after'):
    for width in (1366, 420) if screenshots is not None else (1366,):
        page = await browser.new_page(viewport={'width': width, 'height': 900}, service_workers='block')
        try:
            await attach(page, context, catalog_rows=True)
            await page.goto(BASE + '/fanxiu/wiki?tab=gongfa&id=5501&keep=1#panel', wait_until='commit')
            detail = page.locator('.fanxiu-wiki-page .object-detail')
            if phase == 'after':
                await expect(detail.locator('.wiki-gongfa-detail')).to_have_count(1)
            for text in ('样本功法正文', '特殊法则样本', '功法效果样本', '公式正文样本', '技能正文', '副技能正文'):
                await expect(detail.get_by_text(text, exact=True)).to_be_visible()
            await expect(detail.get_by_role('link', name='样本丹药 x2')).to_have_attribute('href', '/fanxiu-resource/item/5102')
            await detail.get_by_text('升级 1', exact=True).click()
            await expect(detail.get_by_text('升级样本', exact=True)).to_be_visible()
            await detail.get_by_text('升星 1', exact=True).click()
            await expect(detail.get_by_text('升星样本', exact=True)).to_be_visible()
            overview = page.locator('.homemake-overview')
            search = overview.get_by_placeholder('筛机制 / 功法 / 技能')
            await expect(overview.get_by_text('机制内容样本', exact=True)).to_be_visible()
            await search.fill('不匹配')
            await expect(overview.get_by_text('没有匹配机制', exact=True)).to_be_visible()
            await search.fill('')
            await expect(overview.get_by_text('机制内容样本', exact=True)).to_be_visible()
            await detail.get_by_text('配置来源', exact=True).click()
            await expect(detail.get_by_text('sample/gongfa', exact=True)).to_be_visible()
            if screenshots is not None:
                await page.mouse.move(0, 0)
                await page.evaluate('() => document.fonts.ready')
                await page.add_style_tag(content='.fanxiu-wiki-page .object-detail { height:auto!important;'
                                         'max-height:none!important;overflow:visible!important; }')
                for part, selector in (('head', '.detail-head'), ('intro', '.intro-section'),
                                       ('static', '.homemake-static-section'), ('formula', '.homemake-formula-section'),
                                       ('buff', '.homemake-buff-section'), ('special', '.special-faze-section'),
                                       ('progression', '.object-section:has(.progression-list)'),
                                       ('source', '.source-details')):
                    await detail.locator(selector).screenshot(path=screenshots / f'{phase}-{part}-{width}.png', animations='disabled')
                await overview.screenshot(path=screenshots / f'{phase}-overview-{width}.png', animations='disabled')
            await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        finally:
            await page.close()


async def verify_item_catalog(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context, item_data=True, item_retry=True)
        await page.goto(BASE + '/fanxiu/wiki?tab=item&id=5101&type_key=material&sub_type_key=talisman&keep=1#panel')
        catalog = page.get_by_role('region', name='道具图鉴')
        detail = catalog.get_by_label('配置详情')
        await expect(detail.get_by_role('heading', name=ITEM_NAME)).to_be_visible()
        await expect(detail.get_by_text('样本详细效果', exact=True)).to_be_visible()
        await expect(detail.get_by_text('图鉴样本简介')).to_be_visible()
        await expect(detail.get_by_text('样本时间线', exact=False)).to_be_visible()
        await expect(detail.get_by_role('link', name='样本丹药 x2')).to_have_attribute('href', '/fanxiu-resource/item/5102')
        await expect(detail.get_by_text('SampleItem.icon', exact=True)).to_be_visible()
        await expect(detail.locator('.item-effect-formula-row')).to_have_count(1)
        assert sum(path == ITEM_DETAIL for _, path, _ in calls) == 2, calls
        await detail.get_by_role('tab', name='升级 1').click()
        await expect(detail.get_by_text('样本强化效果')).to_be_visible()
        await detail.get_by_text('来源', exact=True).click()
        await expect(detail.get_by_text('sample/items', exact=True)).to_be_visible()
        types = catalog.get_by_role('group', name='类型', exact=True)
        async with page.expect_request(lambda req: urlsplit(req.url).path == ITEM_SEARCH
                                       and 'sub_type_key' not in parse_qs(urlsplit(req.url).query, keep_blank_values=False)):
            await types.get_by_role('button', name='全部', exact=True).click()
        await expect(types.get_by_role('button', name=re.compile('丹药'))).to_be_visible()
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        assert 'sub_type_key' not in parse_qs(urlsplit(page.url).query)
        icons = catalog.get_by_role('group', name='图标', exact=True)
        await icons.get_by_role('button', name=re.compile('高复用')).click()
        icon_group = catalog.get_by_role('group', name='图标组', exact=True)
        await icon_group.get_by_role('button', name=re.compile('fixture-char')).click()
        await expect(page).to_have_url(re.compile(r'icon_name=fixture-char'))
        async with page.expect_request(lambda req: urlsplit(req.url).path == ITEM_SEARCH
                                       and parse_qs(urlsplit(req.url).query).get('sort_order') == ['asc']):
            await catalog.get_by_role('button', name='默认', exact=True).click()
        row = catalog.get_by_label('道具列表').get_by_role('button', name=re.compile('样本丹药'))
        await row.click(button='right')
        await expect(page.get_by_role('link', name='独立窗口打开')).to_have_attribute('href', '/fanxiu-resource/item/5102')
        await page.keyboard.press('Escape')
        await row.click()
        await expect(detail.get_by_role('heading', name='样本丹药')).to_be_visible()
        await expect(detail.get_by_role('tab', name='升级 1')).to_have_attribute('aria-selected', 'true')
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_storage_bag_catalog(browser, context):
    url = BASE + '/fanxiu/wiki?tab=storage_bag&keep=1#panel'
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        await page.clock.install()
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(url)
        catalog = page.get_by_role('region', name='储物袋图鉴')
        table = catalog.get_by_role('table')
        await expect(table.locator('tbody tr')).to_have_count(3)
        await expect(table.get_by_role('link', name=BAG_FLOWER)).to_have_attribute('href', '/fanxiu-resource/item/2101')
        await expect(table.get_by_role('button', name='从图鉴删除 ' + BAG_FLOWER)).to_have_count(0)
        groups = catalog.get_by_role('group', name='大类')
        await groups.get_by_role('button', name=re.compile('资源')).click()
        await expect(table.locator('tbody tr')).to_have_count(1)
        total = catalog.locator('.storage-bag-extension')
        await expect(total).to_contain_text('总友好度')
        await expect(total.get_by_text('75', exact=True)).to_be_visible()
        await page.reload()
        await expect(groups.get_by_role('button', name=re.compile('资源'))).to_have_attribute('aria-pressed', 'true')
        await expect(table.locator('tbody tr')).to_have_count(1)
        await groups.get_by_role('button', name='大类', exact=True).click()
        await table.get_by_role('button', name='数量', exact=True).click()
        await expect(table.locator('tbody tr').first).to_contain_text(BAG_FLOWER)
        note = table.get_by_role('textbox', name=BAG_FLOWER + '备注')
        await note.fill('  样本新备注  ')
        async with page.expect_response(lambda reply: urlsplit(reply.url).path == BAG and reply.request.method == 'GET'):
            await page.clock.fast_forward(15_100)
        await expect(note).to_have_value('  样本新备注  ')
        async with page.expect_request(lambda req: urlsplit(req.url).path == BAG + '/atlas/2101/note') as saved:
            await note.press('Tab')
        assert (await saved.value).post_data_json == {'note': '样本新备注'}
        await expect(note).to_have_value('样本新备注')
        await expect(note).to_be_enabled()
        claim = table.get_by_role('checkbox', name=BAG_FLOWER + '自动领取')
        async with page.expect_request(lambda req: urlsplit(req.url).path == BAG + '/atlas/2101/auto-claim') as toggled:
            await claim.check()
        assert (await toggled.value).post_data_json == {'auto_claim': True}
        await expect(claim).to_be_checked()
        await expect(claim).to_be_enabled()
        delete = table.get_by_role('button', name='从图鉴删除 ' + BAG_ABSENT)
        await delete.click()
        dialog = catalog.get_by_role('dialog', name='删除图鉴条目')
        await dialog.get_by_role('button', name='取消').click()
        await expect(dialog).to_have_count(0)
        assert not any(method in ('DELETE', 'POST') for method, _, _ in calls)
        await delete.click()
        await dialog.get_by_role('button', name='删除').click()
        await expect(table.get_by_role('link', name=BAG_ABSENT)).to_have_count(0)
        assert sum(method == 'DELETE' for method, _, _ in calls) == 1
        await catalog.get_by_role('button', name='从游戏同步').click()
        await expect(catalog.get_by_role('status').filter(has_text='储物袋已从游戏显式同步')).to_be_visible()
        assert sum(path == BAG_SYNC for _, path, _ in calls) == 1
        await expect(note).to_have_value('样本新备注')
        await expect(claim).to_be_checked()
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('样本新备注')
        await expect(table.locator('tbody tr')).to_have_count(1)
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()
    for signed_in in (True, False):
        page = await browser.new_page(service_workers='block')
        try:
            calls, catalog_workspaces = await attach(page, context, signed_in=signed_in, bag_write=False)
            await page.goto(url)
            catalog = page.get_by_role('region', name='储物袋图鉴')
            sync = catalog.get_by_role('button', name='从游戏同步')
            if signed_in:
                claim = catalog.get_by_role('checkbox', name=BAG_FLOWER + '自动领取')
                await expect(claim).to_be_enabled()
                await claim.click()
                await expect(catalog.get_by_role('alert')).to_have_text('没有修改储物袋的权限')
                await expect(claim).not_to_be_checked()
                await expect(claim).to_be_disabled()
                await expect(catalog.get_by_role('link', name=BAG_FLOWER)).to_be_visible()
                bag_calls = [(method, path) for method, path, _ in calls if path.startswith(BAG)]
                assert bag_calls == [('GET', BAG), ('PUT', BAG + '/atlas/2101/auto-claim')], bag_calls
            else:
                await expect(catalog.get_by_role('alert')).to_have_text('请登录后查看储物袋')
                await expect(catalog.get_by_role('table')).to_have_count(0)
                assert not calls
            await expect(sync).to_be_disabled()
            assert not catalog_workspaces
        finally:
            await page.close()


async def verify_mail_catalog(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        url = BASE + '/fanxiu/wiki?tab=mail&keep=1#panel'
        await page.goto(url)
        catalog = page.get_by_role('region', name='邮件图鉴')
        table = catalog.get_by_role('table')
        await expect(table.locator('tbody tr')).to_have_count(3)
        await expect(table.get_by_text('有附件，Runtime 明细待补齐')).to_be_visible()
        await expect(table.get_by_role('link', name='样本道具 x2')).to_have_attribute('href', '/fanxiu-resource/item/2007')
        await catalog.get_by_role('button', name=MAIL_TITLE, exact=True).click()
        body = catalog.get_by_role('dialog', name=MAIL_TITLE)
        await expect(body.get_by_text('样本邮件正文')).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(body).to_have_count(0)
        await catalog.get_by_role('button', name='查看邮件领取规则').click()
        await expect(catalog.get_by_role('heading', name='自动领取规则')).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(catalog.get_by_role('heading', name='自动领取规则')).not_to_be_visible()
        await catalog.get_by_role('button', name='时间 ↓').click()
        await expect(table.locator('tbody tr').first).to_contain_text('样本未知附件')
        await catalog.get_by_role('tab', name='标题汇总').click()
        await expect(table.get_by_text('锁定1', exact=True)).to_be_visible()
        await expect(table.get_by_text('已领1', exact=True)).to_be_visible()
        await expect(table.get_by_role('link', name=re.compile('平均 4'))).to_have_count(1)
        await catalog.locator('.mail-status-filter-processed').click()
        await expect(table.get_by_text('已领1', exact=True)).to_have_count(0)
        await catalog.get_by_role('tab', name='邮件清单').click()
        await expect(table.locator('tbody tr')).to_have_count(3)
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('样本邮件正文')
        await expect(table.locator('tbody tr')).to_have_count(1)
        await search.fill('')
        await expect(table.locator('tbody tr')).to_have_count(3)
        assert not any(method == 'POST' for method, _, _ in calls), calls
        await catalog.get_by_role('button', name='从游戏更新').click()
        await expect(catalog.get_by_role('status').filter(has_text='已从游戏模型更新 3 封邮件')).to_be_visible()
        assert sum(path == MAIL_SYNC for _, path, _ in calls) == 1
        assert sum(path == MAIL for _, path, _ in calls) == 2
        await page.reload()
        await catalog.get_by_role('tab', name='标题汇总').click()
        await expect(catalog.locator('.mail-status-filter-processed')).to_have_attribute('aria-pressed', 'false')
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()
    page = await browser.new_page(service_workers='block')
    try:
        rows = [dict(id=f'p{number}', mail_key=f'p{number}', title=f'样本分页{number}') for number in range(1, 22)]
        calls, catalog_workspaces = await attach(page, context, mail_rows=rows)
        await page.goto(url)
        catalog = page.get_by_role('region', name='邮件图鉴')
        await expect(catalog.get_by_role('table').locator('tbody tr')).to_have_count(20)
        await catalog.get_by_role('button', name='下一页').click()
        await expect(catalog.get_by_role('button', name='当前页 2，共 2 页')).to_be_visible()
        await expect(catalog.get_by_role('table').locator('tbody tr')).to_have_count(1)
        await expect(catalog.get_by_role('table').get_by_text('样本分页1', exact=True)).to_be_visible()
        assert [(method, path) for method, path, _ in calls] == [('GET', MAIL)]
        assert not catalog_workspaces
    finally:
        await page.close()
    for signed_in, message in ((False, '请登录后查看邮件记录'), (True, '没有访问邮件快照的权限')):
        page = await browser.new_page(service_workers='block')
        try:
            calls, catalog_workspaces = await attach(page, context, signed_in=signed_in, mail_allowed=False)
            await page.goto(url)
            catalog = page.get_by_role('region', name='邮件图鉴')
            await expect(catalog.get_by_role('alert')).to_have_text(message)
            await expect(catalog.get_by_role('button', name='从游戏更新')).to_be_disabled()
            await expect(catalog.get_by_role('table')).to_have_count(0)
            assert [(method, path) for method, path, _ in calls] == ([('GET', MAIL)] if signed_in else [])
            assert not catalog_workspaces
        finally:
            await page.close()


async def verify_lingjie_catalog(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        _calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=lingjie&id=701&keep=1#panel')
        catalog = page.get_by_role('region', name='灵界词条图鉴')
        detail = catalog.get_by_label('配置详情')
        await expect(detail.get_by_role('heading', name=LINGJIE_NAME)).to_be_visible()
        await expect(detail.get_by_role('link', name='样本道具')).to_have_attribute('href', '/fanxiu-resource/item/2007')
        await expect(detail.get_by_text('展开的主词条')).to_be_visible()
        await expect(detail.get_by_role('heading', name='主词条品阶')).to_be_visible()
        await expect(detail.locator('.progression-item.merged')).to_have_count(1)
        await expect(detail.get_by_text('样本进阶效果')).to_be_visible()
        await expect(detail.get_by_text('样本升星效果')).to_be_visible()
        await expect(detail.get_by_text('500ms、1.5s')).to_be_visible()
        await expect(detail.get_by_text('25% × 2')).to_be_visible()
        await detail.get_by_text('来源', exact=True).click()
        await expect(detail.get_by_text('sample/lingjie')).to_be_visible()
        await catalog.get_by_role('button', name=re.compile(LINGJIE_NAME)).click(button='right')
        await expect(page.get_by_role('link', name='独立窗口打开')).to_have_attribute('href', '/fanxiu-resource/lingjie/701')
        await page.keyboard.press('Escape')
        await expect(page.get_by_role('link', name='独立窗口打开')).to_have_count(0)
        await catalog.get_by_role('combobox', name='每页条数').select_option('20')
        async with page.expect_request(lambda req: urlsplit(req.url).path == LINGJIE_CARDS
                                       and parse_qs(urlsplit(req.url).query).get('offset') == ['20']):
            await catalog.get_by_role('button', name='下一页').click()
        await expect(detail.get_by_role('heading', name='样本功法721')).to_be_visible()
        await expect(page).to_have_url(re.compile(r'keep=1.*id=721.*#panel$'))
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill(LINGJIE_NAME)
        await search.press('Enter')
        await expect(detail.get_by_role('heading', name=LINGJIE_NAME)).to_be_visible()
        assert not catalog_workspaces, catalog_workspaces
    finally:
        await page.close()


async def verify_visual_catalog(browser, context):
    page = await browser.new_page(viewport={'width': 1366, 'height': 900}, service_workers='block')
    try:
        calls, catalog_workspaces = await attach(page, context)
        await page.goto(BASE + '/fanxiu/wiki?tab=visual&id=sprites%2Fsample.png&keep=1#panel')
        catalog = page.get_by_role('region', name='图片图鉴')
        detail = catalog.get_by_label('配置详情')
        await expect(detail.get_by_role('heading', name='样本切片')).to_be_visible()
        await expect(detail.get_by_text('sprites/sample.png', exact=True)).to_be_visible()
        await paste_visual_sample(page)
        await expect(catalog.get_by_text('候选 17')).to_be_visible()
        await expect(catalog.get_by_text('#1', exact=True)).to_be_visible()
        await expect(detail.get_by_text('96.5%', exact=True)).to_be_visible()
        await expect(detail.get_by_text('p2 / d5', exact=True)).to_be_visible()
        await catalog.get_by_role('button', name='放大搜索图片').click()
        preview = page.get_by_role('dialog', name=re.compile('剪贴板截图'))
        await expect(preview).to_be_visible()
        await preview.get_by_role('button', name='放大', exact=True).click()
        await page.keyboard.press('Escape')
        await expect(preview).not_to_be_visible()
        group = catalog.get_by_role('group', name='类型')
        async with page.expect_request(lambda req: req.method == 'POST' and urlsplit(req.url).path == SIMILARITY
                                       and parse_qs(urlsplit(req.url).query).get('asset_group') == ['icon']):
            await group.get_by_role('button', name=re.compile('图标')).click()
        await expect(detail.get_by_role('heading', name=VISUAL_NAME)).to_be_visible()
        async with page.expect_request(lambda req: req.method == 'POST' and urlsplit(req.url).path == SIMILARITY
                                       and parse_qs(urlsplit(req.url).query).get('limit') == ['20']):
            await catalog.get_by_role('combobox', name='每页条数').select_option('20')
        async with page.expect_request(lambda req: req.method == 'GET' and urlsplit(req.url).path == VISUALS):
            await catalog.get_by_role('button', name='恢复文本搜索').click()
        await expect(catalog.get_by_text('候选 17')).to_have_count(0)
        await paste_visual_sample(page)
        await expect(catalog.get_by_text('候选 17')).to_be_visible()
        search = catalog.get_by_role('textbox', name='图鉴搜索')
        await search.fill('无匹配')
        await search.press('Enter')
        await expect(catalog.get_by_text('没有匹配图片')).to_be_visible()
        await expect(page).to_have_url(re.compile(r'keep=1.*#panel$'))
        assert any(path == VISUALS and params.get('query') == ['无匹配'] for _, path, params in calls)
        assert not catalog_workspaces, catalog_workspaces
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
                print('Captured native Wiki panels at desktop and mobile widths')
                return
            await verify_native_panels(browser, context)
            await verify_native_profile_audio(browser, context)
            await verify_doupo_rewards(browser, context)
            await verify_digit_door_enhancements(browser, context)
            await verify_digit_door_levels(browser, context)
            await verify_digit_door_characters(browser, context)
            await verify_doupo_characters(browser, context)
            await verify_protocol_catalog(browser, context)
            await verify_static_asset_catalog(browser, context)
            await verify_visual_catalog(browser, context)
            await verify_lingjie_catalog(browser, context)
            await verify_mail_catalog(browser, context)
            await verify_storage_bag_catalog(browser, context)
            await verify_item_catalog(browser, context)
            await verify_activity_note(browser, context)
            await verify_activity_note(browser, context, editable=True)
            await verify_activity_pagination(browser, context)
            await verify_catalog_filters(browser, context)
            await verify_catalog_sidebar(browser, context)
            await verify_activity_detail(browser, context)
            await verify_gongfa_detail(browser, context)

            page = await browser.new_page()
            calls, catalog_workspaces = await attach(page, context)
            await page.goto(BASE + '/fanxiu/wiki?tab=lingquan_quiz&keep=1#panel', wait_until='commit')
            await expect(page.get_by_role('heading', name='凡修图鉴')).to_be_visible()
            await expect(page.get_by_role('link', name='灵泉题库')).to_have_attribute('aria-current', 'page')
            await expect(page.get_by_text('模拟答案', exact=True)).to_be_visible()
            assert not catalog_workspaces, catalog_workspaces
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
            assert not catalog_workspaces, catalog_workspaces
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
            assert not catalog_workspaces, catalog_workspaces
            await page.get_by_role('link', name='功法', exact=True).click()
            await expect(page.get_by_role('textbox', name='图鉴搜索')).to_have_attribute('placeholder', re.compile('功法'))
            assert len(catalog_workspaces) == 1, catalog_workspaces
            await page.close()

            guest = await browser.new_page()
            calls, catalog_workspaces = await attach(guest, context, signed_in=False)
            await guest.goto(BASE + '/fanxiu/wiki?tab=lingquan_quiz')
            await expect(guest.get_by_text('请登录后查看灵泉题库。')).to_be_visible()
            assert not calls and not catalog_workspaces, (calls, catalog_workspaces)
            await guest.close()

            denied = await browser.new_page()
            calls, catalog_workspaces = await attach(denied, context, allowed=False)
            for tab in ('guide_video', 'player_profile', 'audio', 'doupotd_reward', 'digitdoor_enhance', 'digitdoor_level',
                        'digitdoor', 'doupotd', 'protocol', 'asset', 'visual', 'lingjie', 'mail', 'storage_bag', 'item',
                        'activity', 'gongfa'):
                await denied.goto(BASE + f'/fanxiu/wiki?tab={tab}')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert not calls and not catalog_workspaces, (calls, catalog_workspaces)
            print('Fanxiu Wiki React quiz, native panels, catalog workspace, navigation and route permissions passed')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
