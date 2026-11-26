"""Exercise the private job-intelligence workspace against synthetic API data."""

import asyncio
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/tools/job-intel'
PERMISSION = 'tools.job-intel'
API = '/api/job-intel'


class Fixture:
    def __init__(self):
        self.calls = []
        self.chunks = []
        self.errors = []
        self.job = dict(id=1, title='数据分析工程师', company='测试公司', company_id=9, company_url=None,
                        url='https://example.com/jobs/1', location='远程', salary_text='20–25k', score=82,
                        description='维护数据指标与报表。', requirements='熟悉 SQL', employment_type='全职', work_types=['full_time'],
                        source_id='fixture', published_at=None, salary_min=None, salary_max=None, salary_currency=None,
                        salary_period=None, salary_months=None, score_detail=None, first_seen=1700000000, last_seen=1700000000,
                        last_changed=1700000000, detail_status=None, detail_checked_at=None, starred=False, ignored=False,
                        note='', changes=[])
        self.run = dict(id=7, trigger='manual', status='success', started_at=1700000000, finished_at=1700000030,
                        counts={'new': 1}, sources=[], keywords=['SQL'], error=None)
        self.profile = dict(version=1, description='数据岗位', skills=['SQL'], interests=[], exclude_terms=[], locations=[],
                            watch_companies=[], daily_time='07:30', timezone='Asia/Shanghai', updated_at=None,
                            work_types=dict(full_time=True, part_time=False, remote=True, intern=False),
                            budget=dict(max_keywords=5, max_pages_per_keyword=2, max_detail_pages=10, detail_recheck_days=7,
                                        min_interval_seconds=2, page_timeout_seconds=20, max_run_minutes=15),
                            scoring=dict(skill=10, interest=5, location=5, work_type=5, watched_company=8, exclude_penalty=20),
                            keywords=dict(items=['数据分析'], source='deterministic', generated_at=None, profile_hash='',
                                          model=None, ai_error=None, ai_attempted_at=None, note=''))
        self.schedule = dict(task_key='job-intel', enabled=False, daily_time='07:30', timezone='Asia/Shanghai',
                             task=None, runner_running=True, active_job=None)
        self.sources = []
        self.polls = 0

    async def attach(self, page, *, admin=True, allowed=True):
        await page.add_init_script("localStorage.setItem('token', 'job-intel-fixture')")
        page.on('request', lambda request: self.chunks.append(request.url)
                if re.search(r'/(?:vue-runtime|mountLegacyApp|vue-route-registry)[-.]', request.url) else None)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        await page.route_web_socket('**/api/access/context/events', lambda _: None)

        async def serve(route):
            url = urlsplit(route.request.url)
            path = url.path
            user = dict(id=23, username='job-fixture', is_active=True, is_superuser=admin)
            if path == '/api/auth/me':
                return await route.fulfill(json=user)
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if path == '/api/access/context/revision':
                return await route.fulfill(json=dict(revision='demo', user_id=23))
            if path == '/api/access/context':
                return await route.fulfill(json=dict(registry_version=2, navigation_revision='demo', items=[], overrides={},
                    subject=dict(kind='user', user_id=23, is_authenticated=True, is_superuser=admin),
                    effective_keys=[PERMISSION] if allowed else [],
                    flat_items={PERMISSION: dict(effective_value=allowed, visible=allowed)}))
            if not path.startswith(API + '/'):
                return await route.fulfill(status=404, json={})
            assert admin and allowed and route.request.headers.get('authorization') == 'Bearer job-intel-fixture'
            method, endpoint = route.request.method, path.removeprefix(API)
            params = parse_qs(url.query)
            self.calls.append((method, endpoint, params))
            payload = route.request.post_data_json if route.request.post_data else {}
            if endpoint == '/summary':
                return await route.fulfill(json=dict(jobs=1, companies=1, new_24h=0, changed_24h=1, last_run=self.run,
                                                     sources=[]))
            if endpoint == '/schedule':
                if method == 'PUT':
                    self.schedule.update(payload)
                return await route.fulfill(json=self.schedule)
            if endpoint == '/jobs':
                return await route.fulfill(json={'items': [self.job], 'total': 1})
            if endpoint == '/jobs/1':
                if method == 'PATCH':
                    self.job.update(payload)
                    return await route.fulfill(json={'job_id': 1, **{key: self.job[key] for key in ('note', 'starred', 'ignored')}})
                return await route.fulfill(json=self.job)
            if endpoint == '/companies':
                return await route.fulfill(json={'items': [dict(id=9, name='测试公司', url=None, job_count=1,
                                                              max_score=82, last_seen=1700000000)], 'total':1})
            if endpoint == '/runs':
                return await route.fulfill(json={'items': [self.run], 'total': 1})
            if endpoint == '/profile':
                if method == 'PUT':
                    self.profile = payload
                    return await route.fulfill(json=dict(profile=self.profile, rescored=1, schedule_synced=False))
                return await route.fulfill(json=self.profile)
            if endpoint == '/keywords':
                self.profile['keywords'].update(items=payload['items'], source='manual')
                return await route.fulfill(json=self.profile)
            if endpoint == '/sources':
                if method == 'PUT':
                    self.sources = payload['sources']
                return await route.fulfill(json={'sources': self.sources})
            if endpoint == '/collect':
                return await route.fulfill(json=dict(job_id='fixture', created=True, status='queued'))
            if endpoint == '/collect/fixture':
                self.polls += 1
                return await route.fulfill(json=dict(id='fixture', status='running' if self.polls == 1 else 'succeeded',
                                                     queued_at=1700000000, started_at=1700000000, finished_at=None))
            if endpoint == '/jobs/export.csv':
                return await route.fulfill(body='title\nfixture\n', headers={'Content-Disposition': 'attachment; filename="jobs.csv"',
                                           'X-Export-Total': '1', 'X-Export-Count': '1', 'Content-Type': 'text/csv'})
            raise AssertionError((method, path))

        await page.route(re.compile(r'^https?://[^/]+/api/'), serve)


async def capture(browser, phase):
    directory = Path(os.environ['TEMP']) / 'codeyun' / 'job-intel-20261127'
    directory.mkdir(parents=True, exist_ok=True)
    for width in (1280, 390):
        page = await browser.new_page(viewport=dict(width=width, height=840), reduced_motion='reduce', service_workers='block')
        await Fixture().attach(page)
        await page.goto(BASE + PATH + '?ui=1', wait_until='commit')
        link = page.get_by_text('数据分析工程师', exact=True).first
        await expect(link).to_be_visible(timeout=30000)
        await expect(page.get_by_text('每日计划未启用', exact=True)).to_be_visible()
        await page.mouse.move(378, 750)
        await page.screenshot(path=directory / f'{phase}-{width}.png')
        if width == 1280:
            await link.click()
            await expect(page.get_by_text('维护数据指标与报表。')).to_be_visible()
            await page.screenshot(path=directory / f'{phase}-detail-{width}.png')
        await page.close()


async def verify_workspace(browser):
    page = await browser.new_page(viewport=dict(width=1280, height=840), service_workers='block')
    fixture = Fixture()
    await fixture.attach(page)
    await page.goto(BASE + PATH + '?ui=1', wait_until='commit')
    jobs = page.get_by_role('tabpanel', name='岗位', exact=True)
    job = jobs.get_by_role('button', name='数据分析工程师')
    await expect(job).to_be_visible(timeout=30000)
    search = jobs.get_by_role('textbox', name='搜索职位/公司/描述')
    await search.fill('SQL')
    async with page.expect_response(lambda r: urlsplit(r.url).path == API + '/jobs' and 'q=SQL' in r.url):
        await search.press('Enter')
    await job.click()
    await expect(page.get_by_text('维护数据指标与报表。')).to_be_visible()
    note = page.get_by_role('textbox', name='仅自己可见的备注')
    await note.fill('未保存的备注')
    await jobs.get_by_role('button', name='☆ 收藏').click()
    await expect(jobs.get_by_role('button', name='★ 已收藏')).to_be_visible()
    await expect(note).to_have_value('未保存的备注')
    await page.get_by_role('button', name='保存备注').click()
    await expect(page.get_by_text('备注已保存', exact=True)).to_be_visible()
    assert fixture.job['starred'] is True and fixture.job['note'] == '未保存的备注'

    await page.get_by_role('tab', name='公司', exact=True).click()
    company = page.get_by_role('row', name=re.compile('测试公司'))
    async with page.expect_response(lambda r: urlsplit(r.url).path == API + '/jobs' and 'company_id=9' in r.url):
        await company.get_by_role('button', name='1', exact=True).click()
    await expect(jobs.get_by_text('公司：测试公司')).to_be_visible()
    async with page.expect_download() as download:
        await jobs.get_by_role('button', name='导出 CSV（当前筛选全部）').click()
    assert (await download.value).suggested_filename == 'jobs-测试公司.csv'
    assert ('GET', '/jobs/export.csv', {'ignored': ['exclude'], 'sort': ['score'], 'q': ['SQL'], 'company_id': ['9']}) in fixture.calls
    await jobs.get_by_role('button', name='清除公司筛选').click()
    await expect(jobs.get_by_text('公司：测试公司')).to_have_count(0)

    await page.get_by_role('tab', name='画像与来源').click()
    profile = page.get_by_role('tabpanel', name='画像与来源')
    await expect(profile.get_by_role('textbox', name=re.compile('^描述'))).to_have_value('数据岗位')
    await page.get_by_role('textbox', name='检索词', exact=True).fill('数据工程\n统计')
    await page.get_by_role('button', name='手动保存', exact=False).click()
    await expect(page.get_by_text('已手动保存 2 个检索词', exact=True)).to_be_visible()
    assert fixture.profile['keywords']['items'] == ['数据工程', '统计']
    await page.get_by_role('button', name='启用每日计划').click()
    await expect(page.get_by_role('button', name='停用每日计划')).to_be_visible()
    assert fixture.schedule['enabled'] is True

    await page.get_by_role('tab', name='运行记录').click()
    await page.get_by_role('button', name='运行 #7 来源详情').click()
    await expect(page.get_by_text('检索词：SQL', exact=True)).to_be_visible()
    await page.get_by_role('button', name='立即采集').click()
    await expect(page.get_by_text('采集任务 运行中', exact=True)).to_be_visible()
    await expect(page.get_by_text('采集任务 成功', exact=True)).to_be_visible(timeout=12000)
    assert fixture.polls == 2
    assert not fixture.errors and not fixture.chunks, (fixture.errors, fixture.chunks)
    await page.close()


async def verify_denial(browser):
    for admin, allowed in ((False, True), (True, False)):
        page = await browser.new_page(service_workers='block')
        fixture = Fixture()
        await fixture.attach(page, admin=admin, allowed=allowed)
        await page.goto(BASE + PATH + '?ui=1', wait_until='commit')
        await expect(page.locator('[data-page-access="denied"]')).to_be_visible(timeout=30000)
        assert not fixture.calls and not fixture.errors, (fixture.calls, fixture.errors)
        await page.close()


async def verify_narrow_workspace(browser):
    page = await browser.new_page(viewport=dict(width=390, height=840), service_workers='block')
    await Fixture().attach(page)
    await page.goto(BASE + PATH + '?ui=1', wait_until='commit')
    job = page.get_by_role('button', name='数据分析工程师')
    await expect(job).to_be_visible(timeout=30000)
    await page.wait_for_function('''() => {
        const table = document.querySelector('[role=tabpanel]:not([hidden]) .ji-table-wrap');
        if (!table || table.scrollWidth <= table.clientWidth) return false;
        const width = parseFloat(getComputedStyle(table, '::after').flexBasis);
        return Math.abs(width - table.clientWidth * 0.2) < 1;
    }''')
    await job.click()
    await expect(page.get_by_text('维护数据指标与报表。')).to_be_visible()
    await page.get_by_role('button', name='收起岗位详情').click()
    await expect(page.get_by_text('维护数据指标与报表。')).to_be_hidden()
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            if phase := os.environ.get('JOB_INTEL_CAPTURE'):
                await capture(browser, phase)
            await verify_workspace(browser)
            await verify_narrow_workspace(browser)
            await verify_denial(browser)
            print('Job Intel workspace and permission checks passed')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
