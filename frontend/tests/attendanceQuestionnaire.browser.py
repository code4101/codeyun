"""Exercise attendance questionnaire routes with synthetic HTTP responses only."""

import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
COLLECT = '/kq5034/questionnaire/collect'
DATA = '/kq5034/questionnaire/data'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')


async def setup(page, *, signed_in=False, allowed=True):
    requests = []
    user = {'id': 61, 'username': 'questionnaire-fixture', 'is_active': True, 'is_superuser': False}
    if signed_in:
        await page.add_init_script("localStorage.setItem('token', 'attendance-fixture')")

    async def respond(route):
        method = route.request.method
        path = urlsplit(route.request.url).path
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': user['id']})
        if path == '/api/access/context':
            keys = ['attendance.wjx-feedback', 'attendance.wjx-data']
            subject = {'kind': 'user' if signed_in else 'anonymous', 'is_authenticated': signed_in,
                       'is_superuser': False, 'user_id': user['id'] if signed_in else None,
                       'username': user['username'] if signed_in else None}
            return await route.fulfill(json={'registry_version': 2, 'navigation_revision': 'fixture',
                'subject': subject, 'items': [], 'overrides': {}, 'effective_keys': keys if allowed else [],
                'flat_items': {key: {'effective_value': allowed, 'visible': allowed} for key in keys}})
        requests.append((method, path))
        if path == '/api/attendance/wjx-feedback-form' and method == 'GET':
            return await route.fulfill(json={'course_names': ['样例课程']})
        if path == '/api/attendance/wjx-feedback/history' and method == 'GET':
            return await route.fulfill(json={'items': [], 'total': 0})
        if path == '/api/attendance/wjx-feedback/submissions' and method == 'POST':
            assert route.request.post_data_json == {'course_name': '样例课程', 'student_id_text': '12345678',
                'student_name': '样例学员', 'correction_request': '样例修正需求', 'extra_note': ''}
            return await route.fulfill(json={'id': 1, 'seq': 1, 'activity_id': 'fixture', 'submitted_at_text': '2026-11-25'})
        if path == '/api/attendance/wjx-data/sheet' and method == 'GET':
            if requests.count(('GET', path)) == 1:
                return await route.fulfill(status=503, json={'detail': '样例工作簿暂不可用'})
            return await route.fulfill(json={'workbook_id': 42424, 'sheet_id': 1717, 'path': '/workbook/42424'})
        await route.abort()

    await page.route(API, respond)
    await page.route_web_socket(API, lambda _: None)
    return requests


async def main():
    expect.set_options(timeout=15000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            collect = await browser.new_page()
            calls = await setup(collect)
            await collect.goto(BASE + COLLECT)
            await expect(collect.get_by_role('heading', name='考勤问题反馈表')).to_be_visible()
            await collect.get_by_text('样例课程', exact=True).click()
            await collect.locator('#student-id').fill('12345678')
            await collect.locator('#student-name').fill('样例学员')
            await collect.locator('#correction-request').fill('样例修正需求')
            submit = collect.get_by_role('button', name='提交', exact=True)
            await submit.click()
            await expect(submit).to_be_disabled()
            assert calls.count(('POST', '/api/attendance/wjx-feedback/submissions')) == 1
            await collect.close()

            for signed_in in (False, True):
                denied = await browser.new_page()
                calls = await setup(denied, signed_in=signed_in, allowed=False)
                await denied.goto(BASE + DATA)
                if signed_in:
                    await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
                else:
                    await expect(denied.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
                assert not calls
                await denied.close()

            data = await browser.new_page()
            calls = await setup(data, signed_in=True)
            await data.goto(BASE + DATA)
            await expect(data.get_by_role('alert')).to_contain_text('样例工作簿暂不可用')
            await data.get_by_role('button', name='重试').click()
            await expect(data).to_have_url(BASE + '/workbook/42424?sheet=1717')
            assert calls.count(('GET', '/api/attendance/wjx-data/sheet')) == 2
        finally:
            await browser.close()
    print('React questionnaire submission, access, retry and workbook redirect passed')


if __name__ == '__main__':
    asyncio.run(main())
