"""Verify schedule routing and ranking panels without contacting Fanxiu APIs."""

import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/schedule'
SCHEDULE = '/api/fanxiu/schedule/rankings'
EXCHANGE = '/api/fanxiu/activity-list/exchange-events'
KEY = 'fanxiu.schedule'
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


class ScheduleFixture:
    def __init__(self, *, allowed=True, fail_schedule=False):
        self.allowed = allowed
        self.fail_schedule = fail_schedule
        self.calls = []
        self.scripts = []
        self.errors = []

    async def attach(self, page):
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
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'schedule-fixture', 'user_id': None})
        if path == '/api/access/context':
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision='schedule-fixture',
                subject=dict(kind='anonymous', is_authenticated=False, is_superuser=False), items=[], overrides={},
                effective_keys=[KEY] if self.allowed else [],
                flat_items={KEY: dict(effective_value=self.allowed, visible=self.allowed)},
            ))

        self.calls.append((request.method, path, params))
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
        if path == f'{EXCHANGE}/tiandi-yiju':
            return await route.fulfill(json=snapshot(activity('tiandi', '天地弈局 · 第一轮')))
        if path.endswith('/rankings') and path.startswith(EXCHANGE):
            _, activity_id, _ = path.rsplit('/', 3)[-3:]
            scope = params['ranking_scope'][0]
            page = int(params['page'][0])
            if activity_id in {'ascending', 'previous'}:
                name = '往期首位' if activity_id == 'previous' else f'升仙榜第{page}页'
            elif activity_id == 'xiling':
                name = '洗灵个人' if scope == 'personal' else '洗灵位面'
            elif activity_id == 'tiandi':
                name = '弈局个人' if scope == 'personal' else '弈局宗门'
            else:
                return await route.abort()
            row = player(name)
            if scope != 'personal':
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


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            for verify, options in [(verify_native, {}), (verify_legacy_link, {}), (None, {'allowed': False}),
                                    (None, {'fail_schedule': True})]:
                page = await browser.new_page(service_workers='block', viewport={'width': 420, 'height': 900})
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
                assert all(method == 'GET' for method, _, _ in fixture.calls), fixture.calls
                await page.close()
        finally:
            await browser.close()
    print('Schedule access, ranking views, pagination and legacy deep links passed with API fixtures.')


if __name__ == '__main__':
    asyncio.run(main())
