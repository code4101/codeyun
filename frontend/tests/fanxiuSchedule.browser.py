"""Verify schedule routing and ranking panels without contacting Fanxiu APIs."""

import asyncio
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/schedule'
SCHEDULE = '/api/fanxiu/schedule/rankings'
EXCHANGE = '/api/fanxiu/activity-list/exchange-events'
KEY = 'fanxiu.schedule'
EXCHANGE_LABELS = {
    'yunmeng-trial': '云梦试剑',
    'xianyuan-duokui': '仙缘夺魁',
    'xutian-palace': '虚天殿',
    'magic-invasion': '魔道入侵',
    'beast-abyss': '兽渊探秘',
    'tiandi-yiju': '天地弈局',
}
RESOURCE_LABELS = {
    'shequn-lingchong': '社团灵宠',
    'lianti-faxiang': '炼体法相',
    'dandao-wending': '丹道问鼎',
    'yuanding-sansheng': '缘定三生',
    'lingchong-jingwu': '灵宠竞武',
    'lingzhuang-huadao': '灵装化道',
    'yaochi-flower-festival': '瑶池花会',
}
PET = '/api/fanxiu/activity-list/lingchong-jingwu'
MARRIAGE = '/api/fanxiu/activity-list/yuanding-sansheng'
ARMOR = '/api/fanxiu/activity-list/lingzhuang-huadao'
FLOWERS = '/api/fanxiu/activity-list/yaochi-flower-festival'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY_SHELL = re.compile(r'/(?:startMainApp|mountLegacyApp|vue-route-registry)[-./]')
VUE_MODULE = re.compile(r'/(?:vue(?:-router)?|pinia|app-shared)[-./]|mountRankingActivity')


def player(name, **options):
    return dict(id=name, name=name, rank=1, score=52000, has_player=True, server_name='样本位面',
                club_name='样本宗门', is_self=False, **options)


def activity(activity_id, label, *, key_points=None):
    detail = dict(id=activity_id, label=label, captured_at='2026-11-20T08:00:00+08:00', shop_items=[],
                  start_date='2026-11-19', end_date='2026-11-20', instance_data={})
    if key_points is not None:
        detail['instance_data']['peakrace_total'] = {'key_points': key_points}
    return detail


def snapshot(detail, *history):
    return dict(activities=[detail, *history], selected_activity=detail)


def exchange_activity(activity_id, label):
    return dict(
        activity(activity_id, label), currency_name='灵玉', current_currency=320, cumulative_currency=570,
        currency_fact_fresh=True, budget_ready=False, budget_block_reason='交易记录待更新',
        shop_snapshot_captured_at='2026-11-20T08:00:00+08:00', shop_refresh_status='retained',
        shop_refresh_reason='运行态页面未加载',
        exchange_plan=dict(priority_order_ids=['优先兑换'], priority_group_goods_ids={'优先兑换': [10, 11]}),
        shop_items=[
            dict(id='g10', goods_id=10, name='样本宝盒', goods_num=2, locked=True, token_cost=100,
                 original_price=120, purchase_limit=3, purchased_count=1, row_total_tokens=200,
                 cumulative_tokens=200, remaining_challenges=2),
            dict(id='g11', goods_id=11, name='样本灵丹', goods_num=1, locked=False, token_cost=75,
                 purchase_limit=2, purchased_count=0),
            dict(id='g12', goods_id=12, name='样本玄灵丹', goods_num=1, locked=False, token_cost=10,
                 purchase_limit=-1, purchased_count=0),
        ],
    )


class ScheduleFixture:
    def __init__(self, *, allowed=True, fail_schedule=False, username=None, admin=False, stale=False,
                 resource_failure=None, chart_activity=None):
        self.allowed = allowed
        self.fail_schedule = fail_schedule
        self.username = username
        self.admin = admin
        self.stale = stale
        self.resource_failure = resource_failure
        self.chart_activity = chart_activity
        self.collected = False
        self.refresh_requested = asyncio.Event()
        self.allow_refresh = asyncio.Event()
        if not self.admin:
            self.allow_refresh.set()
        self.calls = []
        self.scripts = []
        self.errors = []

    async def attach(self, page):
        if self.username:
            await page.add_init_script("localStorage.setItem('token', 'schedule-fixture')")
            await page.clock.set_fixed_time(datetime.fromisoformat('2026-11-20T08:30:00+08:00'))
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.on('request', lambda request: self.scripts.append(urlsplit(request.url).path)
                if request.resource_type == 'script' else None)

    async def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path
        params = parse_qs(url.query)
        if path == '/api/auth/me':
            return await route.fulfill(json=dict(id=12, username=self.username, is_superuser=self.admin))
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'schedule-fixture', 'user_id': 12 if self.username else None})
        if path == '/api/access/context':
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision='schedule-fixture',
                subject=dict(kind='user' if self.username else 'anonymous', is_authenticated=bool(self.username),
                             is_superuser=self.admin, user_id=12 if self.username else None, username=self.username),
                items=[], overrides={},
                effective_keys=[KEY] if self.allowed else [],
                flat_items={KEY: dict(effective_value=self.allowed, visible=self.allowed)},
            ))

        self.calls.append((request.method, path, params))
        if path.startswith(ARMOR) and path.endswith(('/strengthening', '/strengthening/collect')):
            if request.method == 'POST':
                assert self.admin and request.post_data_json == {}, self.calls
            return await route.fulfill(json=dict(
                captured_at='2026-11-20T08:00:00+08:00', complete=self.resource_failure != 'strengthening',
                rows=[dict(part='头冠', initial=dict(material_name='样本玄铁', material_count=36,
                                                     equipment_level=9, equipped=True),
                           dongxuan=dict(equipped=False))],
                equipment_current=24, equipment_tasks=[
                    dict(task_id=1, order=1, target=20, talent_pill_count=2),
                    dict(task_id=2, order=2, target=60, talent_pill_count=3)],
                score_current=56, score_round=1, score_rounds=[dict(round=1, target=50), dict(round=2, target=100)],
            ))
        if path.startswith(ARMOR) and path.endswith(('/relationship-samples', '/relationship-samples/record')):
            if request.method == 'POST':
                assert self.admin and request.post_data is None, self.calls
            return await route.fulfill(json=dict(
                samples=[dict(x=20, values=dict(task_score=40)), dict(x=30, values=dict(task_score=60))],
            ))
        if path.startswith(FLOWERS) and path.endswith(('/resources', '/resources/collect')):
            if request.method == 'POST':
                assert self.admin and request.post_data_json == {}, self.calls
            return await route.fulfill(json=dict(
                captured_at='2026-11-20T08:00:00+08:00', total_friendship=300,
                items=[dict(item_id=420, name='样本兰花', count=1, friendship=200, total_friendship=200),
                       dict(item_id=421, name='样本梅花', count=10, friendship=10, total_friendship=100),
                       dict(item_id=422, name='空库存', count=0, friendship=6, total_friendship=0)],
            ))
        if path.startswith(f'{PET}/') and path.endswith(('/resources', '/resources/collect')):
            if request.method == 'POST':
                assert self.admin or self.username == '凡修手游', self.calls
                assert request.post_data_json == {}
            return await route.fulfill(json=dict(
                captured_at='2026-11-20T08:00:00+08:00', complete=False, reason='饲灵丸尚未完整读取',
                total_count=8, items=[dict(item_id=123, name='样本饲灵丸', count=8,
                                          aptitude_gain_by_pet_type={1: 5, 2: 8},
                                          aptitude_gain_by_gift_id={2: 10, 5: 6})],
            ))
        if path.endswith('/tasks') and path.startswith((f'{PET}/', f'{MARRIAGE}/', f'{FLOWERS}/')) and request.method == 'GET':
            return await route.fulfill(json=dict(
                captured_at='2026-11-20T08:00:00+08:00', complete=False, reason='测试任务尚未完整读取',
                items=[dict(task_id=1, order=1, target=10000, progress=30000, must_get=True, talent_pill_count=2),
                       dict(task_id=2, order=2, target=80000, progress=30000, must_get=False, talent_pill_count=3)],
            ))
        for resource_type in (key for key in RESOURCE_LABELS if key != 'shequn-lingchong'):
            if path == f'{EXCHANGE}/{resource_type}/{resource_type}/collect' and request.method == 'POST':
                assert self.admin or self.username == '凡修手游', self.calls
                assert request.post_data_json == {}
                self.collected = True
                return await route.fulfill(json=dict(activity(resource_type, RESOURCE_LABELS[resource_type]), cross_count=2))
        if path == f'{EXCHANGE}/xutian-palace/xutian-palace/collect' and request.method == 'POST':
            assert self.admin or self.username == '凡修手游', self.calls
            assert request.post_data_json == {}
            detail = exchange_activity('xutian-palace', '虚天殿 · 第一轮')
            detail.update(current_currency=450, captured_at='2026-11-20T08:29:00+08:00', shop_refresh_status='updated')
            self.collected = True
            return await route.fulfill(json=detail)
        if request.method != 'GET':
            return await route.abort()
        if path == SCHEDULE:
            if self.fail_schedule:
                return await route.fulfill(status=503, json={'detail': '日程暂不可用'})
            return await route.fulfill(json=dict(
                business_date='2026-11-20',
                gameplay_rank=dict(activity_type='shengxian-hui', snapshot=snapshot(
                    activity('ascending', '升仙会 · 当前期'), activity('previous', '升仙会 · 往期'),
                )),
                resource_rank=dict(activity_type='peakrace', snapshot=snapshot(activity(
                    'peak-final', '天道巅峰 · 总榜 · 当前期', key_points=[player(
                        '巅峰榜首', reward_counts={'52': 12, '9070096': 7}, talent_pill_count=3,
                    )],
                ))),
            ))
        if path == f'{EXCHANGE}/xiling-zhengwu':
            return await route.fulfill(json=snapshot(activity('xiling', '洗灵证武 · 第一轮')))
        activity_type = path.removeprefix(f'{EXCHANGE}/')
        if activity_type in RESOURCE_LABELS:
            label = RESOURCE_LABELS[activity_type]
            current = dict(activity(activity_type, f'{label} · 当前期'), cross_count=2)
            history = dict(activity(f'{activity_type}-history', f'{label} · 往期'), cross_count=1)
            history.update(start_date='2026-11-17', end_date='2026-11-18')
            if self.stale:
                current['captured_at'] = '2026-11-20T07:00:00+08:00'
            return await route.fulfill(json=dict(
                activities=[current, history],
                selected_activity=history if params.get('activity_id') == [history['id']] else current,
            ))
        if path.startswith(EXCHANGE) and path.endswith('/tasks'):
            _, resource_type, activity_id, _ = path.rsplit('/', 3)
            if resource_type in RESOURCE_LABELS:
                if self.resource_failure == 'tasks':
                    return await route.fulfill(status=503, json={'detail': '任务快照不可用'})
                return await route.fulfill(json=dict(
                    captured_at='2026-11-20T09:00:00+08:00', complete=False, reason='测试任务尚未完整读取',
                    items=[dict(task_id=1, order=1, target=10000, progress=30000, finished=True, must_get=True),
                           dict(task_id=2, order=2, target=80000, progress=30000, finished=False, must_get=True)]
                    if not activity_id.endswith('-history') else [],
                ))
        if activity_type in EXCHANGE_LABELS:
            label = EXCHANGE_LABELS[activity_type]
            current = exchange_activity('tiandi' if activity_type == 'tiandi-yiju' else activity_type, f'{label} · 第一轮')
            if self.stale:
                current['captured_at'] = '2026-11-20T07:00:00+08:00'
            history = exchange_activity('exchange-history', f'{label} · 往期')
            history.update(start_date='2026-11-17', end_date='2026-11-18')
            return await route.fulfill(json=dict(
                activities=[current, history],
                selected_activity=history if params.get('activity_id') == [history['id']] else current,
            ))
        if path.endswith('/rankings') and path.startswith(EXCHANGE):
            _, ranking_type, activity_id, _ = path.rsplit('/', 3)
            if activity_id == 'xutian-palace' and self.collected:
                self.refresh_requested.set()
                await self.allow_refresh.wait()
            scope = params['ranking_scope'][0]
            page = int(params['page'][0])
            if activity_id in {'ascending', 'previous'}:
                name = '往期首位' if activity_id == 'previous' else f'升仙榜第{page}页'
            elif activity_id == 'xiling':
                name = '洗灵个人' if scope == 'personal' else '洗灵位面'
            elif activity_id == 'tiandi':
                name = '弈局个人' if scope == 'personal' else '弈局宗门'
            elif ranking_type in RESOURCE_LABELS:
                if self.resource_failure == 'rankings':
                    return await route.fulfill(status=503, json={'detail': '榜单快照不可用'})
                name = f'{RESOURCE_LABELS[ranking_type]}第{page}页'
                if activity_id.endswith('-history'):
                    name = f'往期{name}'
                if self.collected:
                    name = f'已更新{name}'
                if scope == 'plane':
                    name = f'{RESOURCE_LABELS[ranking_type]}分组'
            elif activity_id in EXCHANGE_LABELS or activity_id == 'exchange-history':
                name = f'活动个人第{page}页' if scope == 'personal' else f'活动分榜 {scope}'
                if activity_id == 'exchange-history':
                    name = f'往期{name}'
            else:
                return await route.abort()
            row = player(name)
            if ranking_type in ('lianti-faxiang', 'dandao-wending', 'yuanding-sansheng', 'yaochi-flower-festival'):
                row['is_self'] = True
            if scope != 'personal' and ranking_type != 'shequn-lingchong':
                row['server_name'] = name
            return await route.fulfill(json=dict(
                items=[row], entries=[row], total=42, entry_total=42, loaded_entry_count=1,
                last_captured_at='2026-11-20T09:00:00+08:00', page=page, page_size=20,
            ))
        return await route.abort()


async def verify_native(page, fixture):
    await page.goto(BASE + PATH)
    gameplay = page.get_by_role('region', name='玩法榜')
    resource = page.get_by_role('region', name='资源榜')
    await expect(gameplay.get_by_role('combobox', name='选择玩法榜活动类型')).to_have_value('shengxian-hui')
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('升仙榜第1页')
    await expect(gameplay.get_by_role('columnheader', name='天资丹')).to_have_count(0)
    await expect(resource.get_by_role('table', name='个人榜')).to_contain_text('巅峰榜首')
    await expect(resource.get_by_role('columnheader', name='天衍古髓')).to_be_visible()
    await expect(resource.get_by_role('cell', name='12', exact=True)).to_be_visible()

    await gameplay.get_by_role('button', name='下一页').click()
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('升仙榜第2页')
    await gameplay.get_by_role('combobox', name='选择升仙会活动').select_option('previous')
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('往期首位')
    assert all('/shengxian-hui/' in path or path == SCHEDULE for _, path, _ in fixture.calls), fixture.calls

    await resource.get_by_role('combobox', name='选择资源榜活动类型').select_option('xiling-zhengwu')
    await expect(page).to_have_url(BASE + PATH + '?resource=xiling-zhengwu')
    await expect(resource.get_by_role('table', name='个人榜')).to_contain_text('洗灵个人')
    await expect(resource.get_by_role('table', name='位面排名')).to_contain_text('洗灵位面')
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('往期首位')
    assert sum(path == SCHEDULE for _, path, _ in fixture.calls) == 1, fixture.calls
    assert not [script for script in fixture.scripts if VUE_MODULE.search(script)], fixture.scripts


async def verify_legacy_link(page, fixture):
    await page.goto(BASE + '/fanxiu/activity-list/top-activity?activity=tiandi-yiju&resource=xiling-zhengwu&fixture=keep#ranks')
    await expect(page).to_have_url(BASE + PATH + '?activity=tiandi-yiju&resource=xiling-zhengwu&fixture=keep#ranks')
    await expect(page.get_by_role('combobox', name='选择玩法榜活动类型')).to_have_value('tiandi-yiju')
    await expect(page.get_by_role('heading', name='宗门/位面排名')).to_be_visible()
    await expect(page.get_by_text('弈局宗门', exact=True)).to_be_visible()
    await expect(page.get_by_role('button', name='从游戏更新')).to_have_count(0)
    assert any(params.get('ranking_scope') == ['alliance'] for _, _, params in fixture.calls), fixture.calls

    await page.get_by_role('combobox', name='选择玩法榜活动类型').select_option('shengxian-hui')
    await expect(page).to_have_url(BASE + PATH + '?activity=tiandi-yiju&resource=xiling-zhengwu&fixture=keep&gameplay=shengxian-hui#ranks')
    await expect(page.get_by_text('升仙榜第1页', exact=True)).to_be_visible()
    await expect(page.get_by_text('弈局宗门', exact=True)).to_have_count(0)


async def verify_exchange(page, fixture):
    await page.goto(BASE + PATH + '?gameplay=xutian-palace')
    gameplay = page.get_by_role('region', name='玩法榜')
    shop = gameplay.get_by_role('table', name='兑换宝阁')
    await expect(shop.get_by_text('优先兑换', exact=True)).to_have_attribute('rowspan', '2')
    await expect(shop.get_by_text('不需要领', exact=True)).to_be_visible()
    await expect(shop.get_by_text('锁定', exact=True)).to_have_count(2)
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('活动个人第1页')
    help_button = gameplay.get_by_role('button', name='查看兑换规则')
    await help_button.click()
    await expect(page.get_by_role('region', name='兑换规则')).to_contain_text('跨周预留')
    await page.keyboard.press('Escape')
    await expect(page.get_by_role('region', name='兑换规则')).to_be_hidden()
    await gameplay.get_by_role('button', name='下一页').click()
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('活动个人第2页')
    await gameplay.get_by_role('combobox', name='选择历史活动').select_option('exchange-history')
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('往期活动个人第2页')
    assert any(params.get('activity_id') == ['exchange-history'] for _, _, params in fixture.calls), fixture.calls

    for activity_type, scope, title in [
        ('yunmeng-trial', 'plane', '位面排名'), ('xianyuan-duokui', 'plane', '位面排名'),
        ('magic-invasion', 'plane', '位面排名'), ('beast-abyss', 'team', '团队排名'),
        ('tiandi-yiju', 'alliance', '宗门/位面排名'),
    ]:
        await gameplay.get_by_role('combobox', name='选择玩法榜活动类型').select_option(activity_type)
        await expect(gameplay.get_by_role('table', name=title)).to_contain_text(
            '弈局宗门' if scope == 'alliance' else f'活动分榜 {scope}',
        )
        assert any(path.startswith(f'{EXCHANGE}/{activity_type}/') and params.get('ranking_scope') == [scope]
                   for _, path, params in fixture.calls), fixture.calls
    assert not [script for script in fixture.scripts if VUE_MODULE.search(script)], fixture.scripts


async def verify_exchange_permissions(page, fixture):
    await page.goto(BASE + PATH + '?gameplay=xutian-palace')
    gameplay = page.get_by_role('region', name='玩法榜')
    collect = gameplay.get_by_role('button', name='从游戏更新')
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('活动个人第1页')
    if not fixture.admin and fixture.username != '凡修手游':
        await expect(collect).to_have_count(0)
        assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
        return

    await expect(collect).to_be_visible()
    if not fixture.stale:
        assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
        await collect.click()
        try:
            await asyncio.wait_for(fixture.refresh_requested.wait(), timeout=5)
            await expect(collect).to_be_disabled()
            await expect(gameplay.get_by_text('已从游戏更新', exact=True)).to_have_count(0)
        finally:
            fixture.allow_refresh.set()
        await expect(gameplay.get_by_role('status')).to_contain_text('已从游戏更新')
    await expect(gameplay.get_by_text('当前兑币 450', exact=False)).to_be_visible()
    await expect(collect).to_be_enabled()
    assert [path for method, path, _ in fixture.calls if method == 'POST'] == [
        f'{EXCHANGE}/xutian-palace/xutian-palace/collect',
    ], fixture.calls
    await gameplay.get_by_role('combobox', name='选择历史活动').select_option('exchange-history')
    await expect(gameplay.get_by_role('table', name='个人榜')).to_contain_text('往期活动个人第1页')
    await expect(collect).to_have_count(0)


async def verify_resource_rankings(page, fixture):
    await page.goto(BASE + PATH + '?resource=shequn-lingchong')
    resource = page.get_by_role('region', name='资源榜')
    selector = resource.get_by_role('combobox', name='选择资源榜活动类型')
    club = resource.get_by_role('table', name='社团榜')
    await expect(club).to_contain_text('社团灵宠第1页')
    await expect(club.get_by_role('columnheader', name='资质积分')).to_be_visible()
    await resource.get_by_role('button', name='下一页').click()
    await expect(club).to_contain_text('社团灵宠第2页')
    await resource.get_by_role('combobox', name='选择社团灵宠活动').select_option('shequn-lingchong-history')
    await expect(club).to_contain_text('往期社团灵宠第1页')
    club_calls = [params['ranking_scope'] for _, path, params in fixture.calls
                  if path.startswith(f'{EXCHANGE}/shequn-lingchong/') and path.endswith('/rankings')]
    assert club_calls == [['alliance']] * 3, fixture.calls
    for activity_type, task_label, next_label in [
        ('lianti-faxiang', '淬体任务', '距下一必拿档还差 2.8万'),
        ('dandao-wending', '熟练度任务', '距下一档还差 2.8万'),
    ]:
        await selector.select_option(activity_type)
        await expect(resource.get_by_role('table', name=task_label)).to_contain_text('未达成')
        await expect(resource.get_by_text(next_label, exact=False)).to_be_visible()
        await expect(resource.get_by_role('alert')).to_contain_text('测试任务尚未完整读取')
        await expect(resource.get_by_role('button', name='从游戏更新')).to_have_count(0)
        await resource.get_by_role('combobox', name='选择历史活动').select_option(f'{activity_type}-history')
        await expect(resource.get_by_role('table', name='个人榜')).to_contain_text(f'往期{RESOURCE_LABELS[activity_type]}第1页')
        assert any(path == f'{EXCHANGE}/{activity_type}/{activity_type}-history/tasks' for _, path, _ in fixture.calls)
    assert not [script for script in fixture.scripts if VUE_MODULE.search(script)], fixture.scripts


async def verify_resource_partial_failure(page, fixture):
    await page.goto(BASE + PATH + '?resource=dandao-wending')
    resource = page.get_by_role('region', name='资源榜')
    if fixture.resource_failure == 'tasks':
        await expect(resource.get_by_role('alert')).to_have_text('任务快照不可用')
        await expect(resource.get_by_role('table', name='个人榜')).to_contain_text('丹道问鼎第1页')
    else:
        await expect(resource.get_by_text('榜单快照不可用', exact=True)).to_be_visible()
        await expect(resource.get_by_role('table', name='熟练度任务')).to_contain_text('必拿')
        await expect(resource.get_by_text('当前炼丹熟练度 3万', exact=False)).to_be_visible()


async def verify_resource_permissions(page, fixture):
    activity_type = 'dandao-wending' if fixture.stale else 'lianti-faxiang'
    label = RESOURCE_LABELS[activity_type]
    await page.goto(BASE + PATH + f'?resource={activity_type}')
    resource = page.get_by_role('region', name='资源榜')
    collect = resource.get_by_role('button', name='从游戏更新')
    rankings = resource.get_by_role('table', name='个人榜')
    if not fixture.admin and fixture.username != '凡修手游':
        await expect(rankings).to_contain_text(f'{label}第1页')
        await expect(collect).to_have_count(0)
        assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
        return
    if not fixture.stale:
        await expect(rankings).to_contain_text(f'{label}第1页')
        assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
        await collect.click()
        await expect(resource.get_by_role('status')).to_contain_text(f'已更新{label}任务与榜单')
    await expect(rankings).to_contain_text(f'已更新{label}第1页')
    assert [path for method, path, _ in fixture.calls if method == 'POST'] == [
        f'{EXCHANGE}/{activity_type}/{activity_type}/collect',
    ], fixture.calls
    await resource.get_by_role('combobox', name='选择历史活动').select_option(f'{activity_type}-history')
    await expect(rankings).to_contain_text(f'往期{label}第1页')
    await expect(collect).to_have_count(0)


async def verify_grouped_rankings(page, fixture):
    await page.goto(BASE + PATH + '?resource=yuanding-sansheng')
    region = page.get_by_role('region', name='资源榜')
    selector = region.get_by_role('combobox', name='选择资源榜活动类型')
    await expect(region.get_by_text('距下一档还差 2.8万', exact=False)).to_be_visible()
    await expect(region.get_by_role('table', name='评分任务')).to_contain_text('必拿')
    groups = region.get_by_role('table', name='分组排名')
    await expect(groups).to_contain_text('缘定三生分组')
    await expect(groups.get_by_role('columnheader', name='联姻评分')).to_be_visible()
    await region.get_by_role('combobox', name='选择历史活动').select_option('yuanding-sansheng-history')
    await expect(region.get_by_role('table', name='个人榜')).to_contain_text('往期缘定三生第1页')
    assert any(path == f'{MARRIAGE}/yuanding-sansheng-history/tasks' for _, path, _ in fixture.calls)

    await selector.select_option('lingchong-jingwu')
    await expect(region.get_by_role('table', name='资源现状')).to_contain_text('气血 +10、魔兽 +6')
    await expect(region.get_by_role('table', name='累计资质')).to_contain_text('1.6万')
    await expect(region.get_by_role('table', name='位面情况')).to_contain_text('灵宠竞武分组')
    await expect(region.get_by_role('button', name='从游戏更新')).to_have_count(0)
    assert not [script for script in fixture.scripts if VUE_MODULE.search(script)], fixture.scripts


async def verify_grouped_collection(page, fixture):
    await page.goto(BASE + PATH + '?resource=lingchong-jingwu')
    region = page.get_by_role('region', name='资源榜')
    collect = region.get_by_role('button', name='从游戏更新')
    rankings = region.get_by_role('table', name='个人榜')
    await expect(rankings).to_contain_text('灵宠竞武第1页')
    if not fixture.admin:
        await expect(collect).to_have_count(0)
        assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
        return
    await collect.click()
    await expect(region.get_by_text('已更新灵宠竞武资源、任务与榜单', exact=True)).to_be_visible()
    await expect(rankings).to_contain_text('已更新灵宠竞武第1页')
    assert sorted(path for method, path, _ in fixture.calls if method == 'POST') == sorted([
        f'{EXCHANGE}/lingchong-jingwu/lingchong-jingwu/collect',
        f'{PET}/lingchong-jingwu/resources/collect',
    ]), fixture.calls
    await region.get_by_role('combobox', name='选择历史活动').select_option('lingchong-jingwu-history')
    await expect(rankings).to_contain_text('往期灵宠竞武第1页')
    await expect(collect).to_have_count(0)


async def verify_chart_rankings(page, fixture):
    await page.goto(BASE + PATH + '?resource=lingzhuang-huadao')
    resource = page.get_by_role('region', name='资源榜')
    await expect(resource.get_by_role('table', name='强化现状')).to_contain_text('样本玄铁')
    await expect(resource.get_by_role('table', name='装备任务')).to_contain_text('丹均原料')
    await expect(resource.get_by_role('table', name='积分任务')).to_contain_text('约 25')
    await expect(resource.locator('.relationship-chart canvas')).to_have_count(2)

    await resource.get_by_role('combobox', name='选择资源榜活动类型').select_option('yaochi-flower-festival')
    flowers = resource.get_by_role('table', name='仙花资源')
    await expect(flowers.get_by_role('row').nth(1)).to_contain_text('样本兰花')
    await expect(flowers.get_by_text('空库存')).to_have_count(0)
    await expect(flowers.get_by_role('link', name='样本兰花')).to_have_attribute('data-wiki-id', '420')
    count_header = flowers.get_by_role('columnheader', name='持有数量', exact=False)
    await count_header.get_by_role('button').click()
    await count_header.get_by_role('button').click()
    await expect(count_header).to_have_attribute('aria-sort', 'descending')
    await expect(flowers.get_by_role('row').nth(1)).to_contain_text('样本梅花')
    await expect(resource.locator('.relationship-chart canvas')).to_have_count(1)
    await expect(resource.get_by_role('table', name='位面排名')).to_contain_text('瑶池花会分组')
    await page.reload()
    await expect(flowers.get_by_role('row').nth(1)).to_contain_text('样本梅花')
    await resource.get_by_role('combobox', name='选择历史活动').select_option('yaochi-flower-festival-history')
    await expect(resource.get_by_role('table', name='个人榜')).to_contain_text('往期瑶池花会第1页')
    await expect(resource.get_by_role('table', name='位面排名')).to_have_count(0)
    assert not any('yaochi-flower-festival-history/rankings' in path and params.get('ranking_scope') == ['plane']
                   for _, path, params in fixture.calls), fixture.calls
    await expect(resource.get_by_role('button', name='从游戏更新')).to_have_count(0)
    assert not [script for script in fixture.scripts if VUE_MODULE.search(script)], fixture.scripts


async def verify_chart_collection(page, fixture):
    activity_type = fixture.chart_activity
    await page.goto(BASE + PATH + f'?resource={activity_type}')
    region = page.get_by_role('region', name='资源榜')
    await expect(region.get_by_role('table', name='个人榜')).to_contain_text(f'{RESOURCE_LABELS[activity_type]}第1页')
    await region.get_by_role('button', name='从游戏更新').click()
    posts = [f'{EXCHANGE}/{activity_type}/{activity_type}/collect']
    if activity_type == 'lingzhuang-huadao':
        posts.append(f'{ARMOR}/{activity_type}/strengthening/collect')
        if fixture.resource_failure:
            await expect(region.get_by_role('alert')).to_contain_text('部分更新未完成')
        else:
            posts.append(f'{ARMOR}/{activity_type}/relationship-samples/record')
            await expect(region.get_by_role('status')).to_contain_text('已从游戏更新全部数据')
    else:
        posts.append(f'{FLOWERS}/{activity_type}/resources/collect')
        await expect(region.get_by_role('status')).to_contain_text('已从游戏更新榜单与仙花资源')
        assert sum(path == f'{FLOWERS}/{activity_type}/tasks' for _, path, _ in fixture.calls) == 1
    assert [path for method, path, _ in fixture.calls if method == 'POST'] == posts, fixture.calls


async def capture_exchange(browser, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for width in (1366, 420):
        page = await browser.new_page(service_workers='block', viewport={'width': width, 'height': 900},
                                      timezone_id='Asia/Shanghai')
        try:
            fixture = ScheduleFixture()
            await fixture.attach(page)
            for activity_type in EXCHANGE_LABELS:
                await page.goto(BASE + PATH + f'?gameplay={activity_type}')
                region = page.get_by_role('region', name='玩法榜')
                await expect(region.get_by_text('样本宝盒', exact=False)).to_be_visible()
                await expect(region.get_by_text('弈局个人' if activity_type == 'tiandi-yiju' else '活动个人第1页',
                                                exact=True)).to_be_visible()
                await page.evaluate('document.fonts.ready')
                await region.screenshot(path=directory / f'{activity_type}-{width}.png', animations='disabled')
            assert not fixture.errors, fixture.errors
        finally:
            await page.close()


async def capture_resources(browser, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for width in (1366, 420):
        page = await browser.new_page(service_workers='block', viewport={'width': width, 'height': 900},
                                      timezone_id='Asia/Shanghai')
        try:
            fixture = ScheduleFixture()
            await fixture.attach(page)
            for activity_type, label in RESOURCE_LABELS.items():
                await page.goto(BASE + PATH + f'?resource={activity_type}')
                region = page.get_by_role('region', name='资源榜')
                await expect(region.get_by_text(f'{label}第1页', exact=True)).to_be_visible()
                if activity_type in ('yaochi-flower-festival', 'lingzhuang-huadao'):
                    await expect(region.locator('.relationship-chart canvas')).to_have_count(
                        2 if activity_type == 'lingzhuang-huadao' else 1,
                    )
                await page.evaluate('document.fonts.ready')
                await region.screenshot(path=directory / f'{activity_type}-{width}.png', animations='disabled')
            assert not fixture.errors, fixture.errors
        finally:
            await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            if directory := os.environ.get('CODEYUN_RESOURCE_SCREENSHOTS'):
                await capture_resources(browser, Path(directory))
                print('Captured resource rankings at desktop and mobile widths.')
                return
            if directory := os.environ.get('CODEYUN_SCHEDULE_SCREENSHOTS'):
                await capture_exchange(browser, Path(directory))
                print('Captured six exchange activities at desktop and mobile widths.')
                return
            for verify, options in [
                (verify_native, {}), (verify_legacy_link, {}), (verify_exchange, {}),
                (verify_exchange_permissions, {'username': 'fixture-reader', 'stale': True}),
                (verify_exchange_permissions, {'username': 'fixture-admin', 'admin': True}),
                (verify_exchange_permissions, {'username': '凡修手游', 'stale': True}),
                (verify_resource_rankings, {}),
                (verify_resource_partial_failure, {'resource_failure': 'tasks'}),
                (verify_resource_partial_failure, {'resource_failure': 'rankings'}),
                (verify_resource_permissions, {'username': 'fixture-reader', 'stale': True}),
                (verify_resource_permissions, {'username': 'fixture-admin', 'admin': True}),
                (verify_resource_permissions, {'username': '凡修手游', 'stale': True}),
                (verify_grouped_rankings, {}),
                (verify_grouped_collection, {'username': 'fixture-reader', 'stale': True}),
                (verify_grouped_collection, {'username': 'fixture-admin', 'admin': True}),
                (verify_chart_rankings, {'username': 'fixture-reader', 'stale': True}),
                (verify_chart_collection, {'username': 'fixture-admin', 'admin': True, 'chart_activity': 'yaochi-flower-festival'}),
                (verify_chart_collection, {'username': 'fixture-admin', 'admin': True, 'chart_activity': 'lingzhuang-huadao'}),
                (verify_chart_collection, {'username': 'fixture-admin', 'admin': True, 'chart_activity': 'lingzhuang-huadao',
                                           'resource_failure': 'strengthening'}),
                (None, {'allowed': False}), (None, {'fail_schedule': True}),
            ]:
                page = await browser.new_page(service_workers='block', viewport={'width': 420, 'height': 900},
                                              timezone_id='Asia/Shanghai')
                fixture = ScheduleFixture(**options)
                await fixture.attach(page)
                if verify:
                    await verify(page, fixture)
                elif not fixture.allowed:
                    await page.goto(BASE + '/fanxiu/activity-list/resource-ranking?activity=peakrace')
                    await expect(page.locator('[data-page-access=denied]')).to_be_visible()
                    assert not fixture.calls, fixture.calls
                else:
                    await page.goto(BASE + PATH)
                    await expect(page.get_by_role('alert')).to_have_text('日程暂不可用')
                assert not fixture.errors, fixture.errors
                assert not any(LEGACY_SHELL.search(script) for script in fixture.scripts), fixture.scripts
                if verify not in (verify_exchange_permissions, verify_resource_permissions, verify_grouped_collection, verify_chart_collection):
                    assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
                await page.close()
        finally:
            await browser.close()
    print('Schedule access, gameplay and resource details, collection permissions, pagination and deep links passed.')


if __name__ == '__main__':
    asyncio.run(main())
