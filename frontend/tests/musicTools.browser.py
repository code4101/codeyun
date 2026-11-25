"""Exercise the React music route with intercepted APIs and a fake microphone."""

import asyncio
import io
import os
import re
import sys
import wave
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = '/api/music-tools/'
PATH = '/tools/music-tools?ui=1'


def instrument(identity, name, chinese, aliases, role, top_class, group, source):
    return {
        'id': identity, 'name': name, 'aliases': aliases, 'zh_names': [chinese], 'hornbostel_sachs': [],
        'hs_top_classes': [top_class], 'musicbrainz': None,
        'musescore': [{'id': identity, 'group': group, 'staves': '1', 'clefs': [], 'channels': []}],
        'general_midi': [], 'playback': {}, 'notation': {}, 'derived_roles': [role], 'sources': [source], 'source_count': 1,
    }


REGISTRY = {
    'version': 1, 'generated_at': '2026-11-24', 'total': 2,
    'sources': {}, 'source_counts': {'musescore': 1, 'general_midi': 1},
    'instruments': [
        instrument('violin', 'Violin', '小提琴', ['fiddle'], 'melody', 'chordophones', 'Strings - Bowed', 'musescore'),
        instrument('drum', 'Drum', '鼓', [], 'rhythm', 'membranophones', 'Percussion - Unpitched', 'general_midi'),
    ],
}
TRACK = {'stem': 'original', 'filename': 'fixture.wav', 'url': API + 'fixture.wav', 'size': 32044, 'modified_at': 1}
JOB = {
    'job_id': 'fixture-job', 'filename': '录音测试', 'model': 'htdemucs', 'task_id': 'fixture-task',
    'status': 'running', 'task_message': '正在处理测试音频', 'created_at': 1, 'updated_at': 1,
    'elapsed_ms': None, 'files': [TRACK], 'log_url': '',
}


def empty_audio():
    output = io.BytesIO()
    with wave.open(output, 'wb') as audio:
        audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\0\0' * 16000)
    return output.getvalue()


class Fixture:
    def __init__(self, access):
        self.access = access
        self.requests = []
        self.task_requests = 0
        self.registry_requests = 0
        self.release_task = asyncio.Event()

    async def attach(self, page, allowed):
        items = dict(self.access['flat_items'])
        items['tools.music-tools'] = {**items['tools.music-tools'], 'effective_value': allowed, 'visible': allowed}
        items['tools'] = {**items['tools'], 'effective_value': True, 'visible': True}
        access = {**self.access, 'flat_items': items}

        async def respond(route):
            request = route.request
            path = urlsplit(request.url).path
            if path == '/api/access/context':
                return await route.fulfill(json=access)
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': access['navigation_revision'], 'user_id': None})
            if not path.startswith(API):
                return await route.fulfill(status=404, json={})
            endpoint = path.removeprefix(API)
            self.requests.append((request.method, endpoint))
            if request.method != 'GET':
                return await route.fulfill(status=405, json={})
            if endpoint == 'info':
                return await route.fulfill(json={
                    'demucs_installed': True, 'audio_separator_installed': False,
                    'demucs_python': '', 'audio_separator_exe': '', 'work_root': '',
                })
            if endpoint == 'instrument-registry':
                self.registry_requests += 1
                if self.registry_requests == 1:
                    return await route.fulfill(status=503, json={'detail': 'fixture retry'})
                return await route.fulfill(json=REGISTRY)
            if endpoint == 'jobs':
                job = {**JOB, 'status': 'completed'} if self.release_task.is_set() else JOB
                return await route.fulfill(json={'jobs': [job]})
            if endpoint == 'jobs/fixture-job/scores':
                return await route.fulfill(json={'scores': []})
            if endpoint == 'jobs/fixture-job/creative-prompts':
                return await route.fulfill(json={'records': []})
            if endpoint == 'tasks/fixture-task':
                self.task_requests += 1
                complete = self.release_task.is_set()
                return await route.fulfill(json={
                    'task_id': 'fixture-task', 'kind': 'separation', 'running': not complete,
                    'status': 'completed' if complete else 'running',
                    'message': '测试任务已完成' if complete else '正在处理测试音频',
                    'metadata': {'job_id': 'fixture-job'}, 'error': None,
                })
            if endpoint == 'multitrack-library':
                return await route.fulfill(json={'sources': []})
            if endpoint == 'fixture.wav':
                return await route.fulfill(body=empty_audio(), content_type='audio/wav')
            return await route.fulfill(status=404, json={})

        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route(BASE + '/api/**', respond)


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            channel='chrome', headless=True, args=['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'],
        )
        try:
            api_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
            access_response = await (await playwright.request.new_context()).get(api_base + '/api/access/context')
            assert access_response.ok
            access = await access_response.json()
            fixture = Fixture(access)
            page = await browser.new_page(viewport={'width': 1280, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            await fixture.attach(page, allowed=True)
            await page.goto(BASE + PATH + '&mode=humming', wait_until='commit')
            await expect(page.get_by_role('heading', name='音乐工具')).to_be_visible(timeout=30000)
            await expect(page.get_by_text('四轨已安装', exact=True)).to_be_visible()
            await expect(page.get_by_text('正在处理测试音频', exact=True)).to_be_visible()
            assert fixture.registry_requests == 0

            analysis = page.get_by_role('tab', name='音频解析')
            registry = page.get_by_role('tab', name='乐器资料表')
            await analysis.press('ArrowRight')
            await expect(registry).to_be_focused()
            await expect(registry).to_have_attribute('aria-selected', 'true')
            failure = page.get_by_role('alert').filter(has_text='加载乐器资料表失败')
            await failure.get_by_role('button', name='重试').click()
            await expect(page.get_by_role('columnheader', name='弦鸣')).to_be_visible()
            search = page.get_by_role('searchbox', name='搜索乐器、中文名、别名')
            await search.fill('fiddle')
            await expect(page.get_by_text('1 个乐器')).to_be_visible()
            melody = page.get_by_role('button', name=re.compile('^旋律'))
            await expect(melody).to_have_attribute('aria-expanded', 'false')
            await melody.click()
            bowed = page.get_by_role('button', name=re.compile('^弓弦'))
            await bowed.click()
            await page.get_by_role('button', name='小提琴', exact=True).click()
            await expect(page.get_by_role('heading', name='小提琴')).to_be_visible()
            await expect(page.get_by_text('发声方式：弦鸣', exact=False)).to_be_visible()
            await page.get_by_role('combobox', name='分类体系').select_option('bayin')
            await expect(page.get_by_role('columnheader', name='丝')).to_be_visible()
            await page.get_by_role('combobox', name='来源').select_option('general_midi')
            await expect(page.get_by_text('没有符合筛选条件的乐器')).to_be_visible()
            await expect(page.get_by_role('heading', name='乐器详情')).to_be_visible()
            await page.get_by_role('combobox', name='来源').select_option('')
            await page.get_by_role('combobox', name='角色').select_option('rhythm')
            await expect(page.get_by_text('没有符合筛选条件的乐器')).to_be_visible()
            await page.get_by_role('combobox', name='角色').select_option('')
            await page.get_by_role('combobox', name='分类体系').select_option('modern')
            await expect(bowed).to_have_attribute('aria-expanded', 'true')
            splitter = page.get_by_role('separator', name='调整乐器透视图高度')
            await splitter.press('ArrowDown')
            height = await splitter.get_attribute('aria-valuenow')
            assert height == await page.evaluate("localStorage.getItem('music-tools:instrument-registry:split-pane-height:v1')")

            fixture.release_task.set()
            await page.wait_for_function('window.localStorage.getItem("codeyun.music-tools.workspace.v2") !== null')
            await registry.press('ArrowLeft')
            await expect(page.get_by_text('测试任务已完成', exact=True)).to_be_visible()
            assert fixture.task_requests >= 2
            await page.get_by_role('button', name=re.compile('^录音测试')).click(button='right')
            rename = page.get_by_role('dialog', name='重命名解析历史')
            await expect(rename).to_be_visible()
            await rename.get_by_role('button', name='取消').click()
            await page.get_by_role('button', name='录音', exact=True).click()
            await expect(page.get_by_role('button', name='停止录音', exact=True)).to_be_visible()
            await registry.click()
            await expect(search).to_have_value('fiddle')
            await analysis.click()
            await expect(page.get_by_role('button', name='停止录音', exact=True)).to_be_visible()
            await page.get_by_role('button', name='停止录音', exact=True).click()
            await expect(page.locator('audio.recording-preview')).to_be_visible()
            await expect(page.get_by_role('button', name='生成主旋律')).to_be_enabled()
            playback = page.get_by_role('button', name='播放', exact=True)
            await playback.click()
            await expect(page.get_by_role('button', name='暂停', exact=True)).to_be_visible()
            await page.get_by_role('button', name='暂停', exact=True).click()
            await page.get_by_role('button', name='真实分轨 ZIP', exact=True).click()
            await expect(page.get_by_text('真实分轨素材来源', exact=True)).to_be_visible()
            await page.get_by_role('button', name='分轨', exact=True).click()
            await expect(page.get_by_role('button', name='分离音轨')).to_be_disabled()
            await registry.click()
            await page.set_viewport_size({'width': 390, 'height': 820})
            assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert fixture.registry_requests == 2
            assert not errors, errors
            assert all(method == 'GET' for method, _ in fixture.requests), fixture.requests

            denied = await browser.new_page()
            blocked = Fixture(access)
            await blocked.attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not blocked.requests, blocked.requests
        finally:
            await browser.close()
    print('Music Tools route, instrument registry, task polling, recording, playback, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
