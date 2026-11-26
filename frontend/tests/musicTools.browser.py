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
VOCALS = {**TRACK, 'stem': 'vocals', 'filename': 'vocals.wav', 'url': API + 'vocals.wav'}
PIANO = {**TRACK, 'stem': 'piano', 'filename': 'piano.wav', 'url': API + 'piano.wav'}
JOB = {
    'job_id': 'fixture-job', 'filename': '录音测试', 'model': 'htdemucs', 'task_id': 'fixture-task',
    'status': 'running', 'task_message': '正在处理测试音频', 'created_at': 1, 'updated_at': 1,
    'elapsed_ms': None, 'files': [TRACK, VOCALS], 'log_url': '',
}
BRIEF = {
    'job_id': 'fixture-job', 'title': '录音测试', 'duration_seconds': 2,
    'available_stems': ['original', 'vocals'], 'description_zh': '清亮的短旋律，适合做轻配乐。',
    'audio_features': {'available': True, 'estimated_bpm': 96, 'estimated_key_zh': 'C 大调',
                       'sections': [{'name': '开头', 'start_second': 0, 'energy': '低', 'width': 1}]},
    'suno_prompt_zh': '轻柔的旋律', 'suno_prompt_en': 'A soft melody',
    'tags': ['纯音乐'], 'cautions': [], 'prompt_variants': [],
    'style_profile': {'best_fit': '影视配乐', 'analysis_tags': ['清亮'], 'why': ['动态平缓'],
                      'style_scores': [{'name': '影视配乐', 'score': 87}]},
    'style_directions': [
        {'key': 'film', 'name': '影视配乐', 'prompt_zh': '轻柔的影视配乐', 'prompt_en': 'Soft film music',
         'palette': ['钢琴', '弦乐'], 'use_case': '对白背景'},
        {'key': 'folk', 'name': '古风', 'prompt_zh': '古风主旋律', 'prompt_en': 'Folk melody',
         'palette': ['古筝'], 'use_case': '山水配乐'},
    ],
    'suno_fields': {'title_ideas': ['山间晨曲'], 'style_tags': ['instrumental']},
    'style_presets': [
        {'key': 'piano', 'name': '钢琴纯音乐', 'fit': '独奏', 'palette': ['钢琴'], 'listen_check': ['保持留白'],
         'suno_style': 'piano solo', 'suno_prompt': 'A piano solo', 'udio_prompt': 'Solo piano', 'negative': 'vocals'},
        {'key': 'strings', 'name': '弦乐小品', 'fit': '重奏', 'palette': ['小提琴'], 'listen_check': ['保持层次'],
         'suno_style': 'strings', 'suno_prompt': 'A string quartet', 'udio_prompt': 'String quartet', 'negative': 'vocals'},
    ],
    'creative_recipes': [
        {'key': 'soft', 'title': '轻配乐方案', 'goal': '烘托情绪', 'hook': '延续主题旋律', 'style_tags': ['轻柔'],
         'instrumentation': ['钢琴'], 'listen_first': ['原曲'], 'arrangement_moves': ['逐步收束'],
         'platform_prompts': {'suno_style': 'film score', 'suno_prompt': 'Soft score', 'udio_prompt': 'Light score'}},
    ],
    'arrangement_plan': [{'section': '开头', 'energy': '低', 'listen': '听节奏', 'arrange': '保留留白'}],
    'stem_insights': [{'stem': 'vocals', 'label': '人声', 'role': '旋律', 'focus': '听旋律', 'usage': '作参考'}],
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
        self.prompt_records = []
        self.job = JOB
        self.extra_jobs = []
        self.scores_by_job = {}
        self.score_notes = {}
        self.brief_requested = asyncio.Event()
        self.release_brief = asyncio.Event()
        self.release_brief.set()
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
            if request.method == 'PATCH' and endpoint == 'jobs/fixture-job':
                self.job = {**self.job, 'filename': request.post_data_json['filename']}
                return await route.fulfill(json=self.job)
            if request.method == 'POST' and endpoint == 'jobs/fixture-job/creative-prompts':
                record = {
                    **request.post_data_json, 'id': f'prompt-{len(self.prompt_records) + 1}',
                    'job_id': JOB['job_id'], 'created_at': 1,
                }
                self.prompt_records.insert(0, record)
                return await route.fulfill(json=record)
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
                job = {**self.job, 'status': 'completed'} if self.release_task.is_set() else self.job
                return await route.fulfill(json={'jobs': [job, *self.extra_jobs]})
            if re.fullmatch(r'jobs/[^/]+/scores', endpoint):
                return await route.fulfill(json={'scores': self.scores_by_job.get(endpoint.split('/')[1], [])})
            if endpoint in self.score_notes:
                notes = self.score_notes[endpoint]
                if isinstance(notes, asyncio.Future):
                    notes = await notes
                return await route.fulfill(json={'tempo_bpm': 96, 'notes': notes})
            if endpoint == 'jobs/fixture-job/creative-brief':
                self.brief_requested.set()
                await self.release_brief.wait()
                return await route.fulfill(json=BRIEF)
            if endpoint == 'jobs/fixture-job/creative-prompts':
                return await route.fulfill(json={'records': self.prompt_records})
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
                return await route.fulfill(json={'sources': [{
                    'id': 'fixture-source', 'name': '测试素材库', 'kind': '真实歌曲',
                    'url': 'https://example.com/stems', 'import_hint': '下载 ZIP 后导入',
                    'strengths': [], 'cautions': [], 'featured_works': [
                        {'title': title, 'level': '入门', 'focus': '低音', 'instruments': ['贝斯'],
                         'why': '适合拆听', 'study': '先听贝斯', 'style_bridge': '练习低音节奏'}
                        for title in ['测试曲目甲', '测试曲目乙']
                    ],
                }]})
            if endpoint in {'fixture.wav', 'vocals.wav', 'piano.wav'}:
                body = empty_audio()
                headers = {'Accept-Ranges': 'bytes'}
                requested_range = re.fullmatch(r'bytes=(\d+)-(\d*)', request.headers.get('range', ''))
                if requested_range:
                    start = int(requested_range[1])
                    end = min(int(requested_range[2] or len(body) - 1), len(body) - 1)
                    headers['Content-Range'] = f'bytes {start}-{end}/{len(body)}'
                    return await route.fulfill(status=206, headers=headers, body=body[start:end + 1], content_type='audio/wav')
                return await route.fulfill(headers=headers, body=body, content_type='audio/wav')
            return await route.fulfill(status=404, json={})

        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route(BASE + '/api/**', respond)


def score_fixture(fixture):
    def score(kind, title):
        return {
            'id': kind, 'title': title, 'version': 'v1', 'kind': kind, 'source_stem': 'piano',
            'tempo_bpm': 96, 'beats_per_bar': 4, 'measures': 2,
            'files': [
                {'key': key, 'filename': f'{kind}.{extension}', 'url': API + f'fixture-score/{kind}.{extension}',
                 'size': 100, 'modified_at': 1}
                for key, extension in [('notes', 'json'), ('musicxml', 'musicxml'), ('midi', 'mid')]
            ],
        }

    fixture.scores_by_job['fixture-job'] = [
        score('melody_skeleton', '短旋律谱面'),
        score('piano_solo_score', '测试独奏谱'),
    ]
    fixture.score_notes['fixture-score/melody_skeleton.json'] = [
        {'start': 0, 'end': 1.4, 'note': 60, 'velocity': 72, 'hand': 'right'},
        {'start': 1.5, 'end': 2, 'note': 64, 'velocity': 80, 'hand': 'right_chord'},
        {'beat': 4, 'dur': 1, 'note': 67, 'velocity': 72, 'hand': 'left'},
    ]
    fixture.score_notes['fixture-score/piano_solo_score.json'] = [
        {'start': 0, 'end': 2, 'note': 55, 'velocity': 72, 'hand': 'left'},
    ]


async def check_score_workspace(browser, access):
    fixture = Fixture(access)
    score_fixture(fixture)
    fixture.job = {**JOB, 'files': [*JOB['files'], PIANO]}
    page = await browser.new_page(viewport={'width': 1280, 'height': 900})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    solo_file = 'fixture-score/piano_solo_score.json'
    solo_notes = fixture.score_notes[solo_file]
    delayed_solo = asyncio.get_running_loop().create_future()
    try:
        await fixture.attach(page, allowed=True)
        await page.add_init_script("""
            window.scoreVoicesStopped = 0;
            const create = AudioContext.prototype.createOscillator;
            AudioContext.prototype.createOscillator = function () {
                const oscillator = create.call(this);
                const stop = oscillator.stop.bind(oscillator);
                oscillator.stop = (...args) => {
                    if (!args.length) window.scoreVoicesStopped++;
                    return stop(...args);
                };
                return oscillator;
            };
        """)
        await page.goto(BASE + PATH, wait_until='commit')
        score = page.locator('.music-score-host')
        title = score.locator('.score-title')
        await expect(title).to_have_text('短旋律谱面', timeout=25000)
        await expect(score.locator('.jianpu-line')).to_have_text(re.compile(r'\S'))
        await expect(score.locator('.piano-key[title="C4"]')).to_have_class(re.compile('active'))
        await expect(score.get_by_role('link', name='MusicXML')).to_have_attribute(
            'href', API + 'fixture-score/melody_skeleton.musicxml',
        )
        await expect(score.get_by_role('link', name='MIDI', exact=True)).to_have_attribute(
            'href', API + 'fixture-score/melody_skeleton.mid',
        )

        play = score.get_by_role('button', name='演奏谱面', exact=True)
        pause = score.get_by_role('button', name='暂停谱面演奏')
        track_player = page.locator('.music-player-host')
        await track_player.get_by_role('button', name='播放', exact=True).click()
        await expect(track_player.get_by_role('button', name='暂停', exact=True)).to_be_enabled()
        await play.click()
        await expect(pause).to_be_enabled()
        await expect(track_player.get_by_role('button', name='播放', exact=True)).to_be_enabled()
        progress = score.get_by_role('slider', name='谱面进度')
        await expect(progress).not_to_have_value('0')
        await pause.click()
        assert await page.evaluate('window.scoreVoicesStopped') > 0
        await progress.press('End')
        await expect(score.locator('.piano-key[title="G4"]')).to_have_class(re.compile('active'))

        solo = score.get_by_role('radio', name='整曲独奏谱')
        piano = score.get_by_role('radio', name='钢琴轨扒谱')
        fixture.score_notes[solo_file] = delayed_solo
        async with page.expect_request(lambda request: request.url.endswith(solo_file)):
            await solo.check()
        async with page.expect_event('requestfailed', predicate=lambda request: request.url.endswith(solo_file)):
            await piano.check()
        await expect(title).to_have_text('钢琴轨扒谱')
        delayed_solo.set_result(solo_notes)
        fixture.score_notes[solo_file] = solo_notes
        await expect(score.get_by_text('当前还没有钢琴轨 MIDI。', exact=False)).to_be_visible()
        await expect(page.get_by_role('switch', name='钢琴', exact=True)).to_have_attribute('aria-checked', 'true')
        await expect(page.get_by_role('switch', name='原曲', exact=True)).to_have_attribute('aria-checked', 'false')

        await solo.check()
        await expect(title).to_have_text('测试独奏谱')
        await expect(score.locator('.piano-key[title="G3"]')).to_have_class(re.compile('active'))
        await expect(score.locator('.jianpu-line')).to_have_count(0)
        await page.wait_for_function("""
            JSON.parse(localStorage.getItem('codeyun.music-tools.workspace.v2'))
                ?.jobs?.['fixture-job']?.scoreKind === 'piano_solo_score'
        """)
        await page.reload(wait_until='commit')
        await expect(score.get_by_role('radio', name='整曲独奏谱')).to_be_checked(timeout=25000)
        await expect(title).to_have_text('测试独奏谱')

        history = page.get_by_role('region', name='解析历史')
        job_row = history.get_by_role('button', name=re.compile('^录音测试'))
        await job_row.dispatch_event('pointerdown', {'pointerType': 'touch', 'pointerId': 7, 'isPrimary': True})
        rename = page.get_by_role('dialog', name='重命名解析历史')
        await expect(rename).to_be_visible()
        await job_row.dispatch_event('pointerup', {'pointerType': 'touch', 'pointerId': 7, 'isPrimary': True})
        filename = rename.get_by_role('textbox', name='解析历史名称')
        await expect(filename).to_be_focused()
        await filename.fill(' ')
        await rename.get_by_role('button', name='保存').click()
        await expect(rename.get_by_role('alert')).to_have_text('名称不能为空')
        assert ('PATCH', 'jobs/fixture-job') not in fixture.requests
        await filename.fill('整理过的解析')
        await filename.press('Enter')
        await expect(rename).to_have_count(0)
        await expect(history.get_by_role('button', name=re.compile('^整理过的解析'))).to_be_visible()
        await expect(track_player.locator('.active-name')).to_have_text('整理过的解析')
        assert fixture.requests.count(('PATCH', 'jobs/fixture-job')) == 1
        assert not errors, errors
    finally:
        if not delayed_solo.done():
            delayed_solo.set_result(solo_notes)
        await page.close()


async def check_creative_workspace(browser, access):
    fixture = Fixture(access)
    fixture.extra_jobs.append({**JOB, 'job_id': 'other-job', 'filename': '另一条解析', 'status': 'completed', 'task_id': None})
    page = await browser.new_page(viewport={'width': 1280, 'height': 900})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        await fixture.attach(page, allowed=True)
        await page.add_init_script("""
            Object.defineProperty(navigator, 'clipboard', { value: undefined });
            document.execCommand = () => false;
            window.open = url => { window.openedFixtureUrl = url; return null; };
        """)
        await page.goto(BASE + PATH, wait_until='commit')
        panel = page.locator('.music-creative-host')
        generate = panel.get_by_role('button', name='生成描述', exact=True)
        original_job = page.get_by_role('button', name=re.compile('^录音测试'))
        other_job = page.get_by_role('button', name=re.compile('^另一条解析'))

        fixture.release_brief.clear()
        await generate.click(timeout=30000)
        await asyncio.wait_for(fixture.brief_requested.wait(), timeout=10)
        await expect(generate).to_be_disabled()
        async with page.expect_event(
            'requestfailed', predicate=lambda request: request.url.endswith('/jobs/fixture-job/creative-brief'),
        ):
            await other_job.click()
        await expect(generate).to_be_enabled()
        fixture.release_brief.set()
        await expect(panel.locator('.creative-brief-body')).to_have_count(0)
        assert ('GET', 'jobs/other-job/creative-prompts') not in fixture.requests

        await original_job.click()
        await generate.click()
        await expect(panel.get_by_text(BRIEF['description_zh'])).to_be_visible()
        await expect(panel.get_by_text('C 大调')).to_be_visible()
        await expect(generate).to_be_enabled()

        await panel.get_by_role('button', name='古风', exact=True).click()
        prompt = panel.locator('.prompt-grid')
        await expect(prompt.get_by_text('古风主旋律')).to_be_visible()
        await prompt.get_by_role('button', name='保存', exact=True).first.click()
        await expect(panel.locator('.prompt-record-item').first).to_contain_text('古风')
        assert fixture.prompt_records[0]['prompt_zh'] == '古风主旋律'
        assert fixture.prompt_records[0]['source'] == 'folk'

        preset = panel.locator('.style-preset-panel')
        await preset.get_by_role('button', name='弦乐小品', exact=True).click()
        await preset.get_by_role('button', name='投到 Udio', exact=True).click()
        manual_copy = panel.locator('.manual-copy-panel')
        await expect(manual_copy.locator('textarea')).to_have_value(re.compile(r'Prompt：String quartet'))
        assert await page.evaluate('window.openedFixtureUrl') == 'https://www.udio.com/create'
        await manual_copy.get_by_role('button', name='收起', exact=True).click()
        await expect(manual_copy).to_have_count(0)
        await preset.get_by_role('button', name='保存 Suno', exact=True).click()
        await expect(panel.locator('.prompt-record-item').first).to_contain_text('弦乐小品 · SUNO')
        assert fixture.prompt_records[0]['source'] == 'preset:strings:suno'
        assert fixture.prompt_records[0]['prompt_en'] == 'strings'

        await page.get_by_role('tab', name='乐器资料表').click()
        await expect(panel).to_have_count(0)
        await page.get_by_role('tab', name='音频解析').click()
        await expect(prompt.get_by_text('古风主旋律')).to_be_visible()
        await expect(panel.locator('.prompt-record-item')).to_have_count(2)
        await other_job.click()
        await expect(panel.locator('.creative-brief-body')).to_have_count(0)
        assert not errors, errors
    finally:
        fixture.release_brief.set()
        await page.close()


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
            await check_score_workspace(browser, access)
            await check_creative_workspace(browser, access)
            fixture = Fixture(access)
            page = await browser.new_page(viewport={'width': 1280, 'height': 900})
            errors = []
            scripts = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda request: scripts.append(urlsplit(request.url).path) if request.resource_type == 'script' else None)
            await fixture.attach(page, allowed=True)
            await page.goto(BASE + PATH + '&mode=humming', wait_until='commit')
            await expect(page.get_by_role('heading', name='音乐工具')).to_be_visible(timeout=30000)
            await expect(page.get_by_text('四轨已安装', exact=True)).to_be_visible()
            await expect(page.get_by_text('正在处理测试音频', exact=True)).to_be_visible()
            assert fixture.registry_requests == 0

            player = page.locator('.music-player-host')
            original = player.get_by_role('switch', name='原曲')
            vocals = player.get_by_role('switch', name='人声')
            original_audio = player.locator('audio[src$="/fixture.wav"]')
            vocals_audio = player.locator('audio[src$="/vocals.wav"]')
            await expect(original).to_have_attribute('aria-checked', 'true')
            await expect(vocals).to_have_attribute('aria-checked', 'false')
            await player.get_by_role('button', name='播放', exact=True).click()
            await expect(player.get_by_role('button', name='暂停', exact=True)).to_be_visible()
            assert not await original_audio.evaluate('(audio) => audio.paused')
            await vocals.click()
            await expect(original).to_have_attribute('aria-checked', 'false')
            await expect(vocals).to_have_attribute('aria-checked', 'true')
            assert await original_audio.evaluate('(audio) => audio.muted && audio.paused')
            assert not await vocals_audio.evaluate('(audio) => audio.muted || audio.paused')
            await player.get_by_role('button', name='暂停', exact=True).click()
            await original.click()
            await expect(vocals).to_have_attribute('aria-checked', 'false')
            await original.click()
            await expect(vocals).to_have_attribute('aria-checked', 'true')

            waveform = player.get_by_role('button', name='人声波形')
            await waveform.click()
            assert abs(await vocals_audio.evaluate('(audio) => audio.currentTime') - 1) < 0.03
            timeline = player.get_by_role('slider', name='播放进度')
            await timeline.press('ArrowRight')
            assert abs(await original_audio.evaluate('(audio) => audio.currentTime') - 1.05) < 0.03
            slider_box = await timeline.bounding_box()
            assert slider_box
            y = slider_box['y'] + slider_box['height'] / 2
            await page.mouse.move(slider_box['x'] + slider_box['width'] * 0.525, y)
            await page.mouse.down()
            await page.mouse.move(slider_box['x'] + slider_box['width'] * 0.25, y)
            assert await timeline.input_value() == '0.5'
            assert abs(await original_audio.evaluate('(audio) => audio.currentTime') - 1.05) < 0.03
            await page.mouse.up()
            assert abs(await original_audio.evaluate('(audio) => audio.currentTime') - 0.5) < 0.03
            await player.get_by_role('slider', name='人声音量').press('Home')
            assert await vocals_audio.evaluate('(audio) => audio.volume === 0 && audio.muted')
            await player.get_by_role('slider', name='人声音量').press('End')
            assert await vocals_audio.evaluate('(audio) => audio.volume === 1 && !audio.muted')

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
            await expect(vocals).to_have_attribute('aria-checked', 'true')
            await expect(vocals_audio).to_have_js_property('volume', 1)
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
            bpm = page.get_by_role('spinbutton', name='BPM')
            await bpm.fill('260')
            await bpm.press('Tab')
            await expect(bpm).to_have_value('240')
            await page.get_by_role('button', name='减少BPM').click()
            await expect(bpm).to_have_value('239')
            beats = page.get_by_role('spinbutton', name='每小节拍数')
            await beats.press('ArrowUp')
            await expect(beats).to_have_value('5')
            playback = page.get_by_role('button', name='播放', exact=True)
            await playback.click()
            await expect(page.get_by_role('button', name='暂停', exact=True)).to_be_visible()
            await page.get_by_role('button', name='暂停', exact=True).click()
            await page.get_by_role('button', name='真实分轨 ZIP', exact=True).click()
            await expect(page.get_by_text('真实分轨素材来源', exact=True)).to_be_visible()
            await page.get_by_role('button', name=re.compile('测试曲目乙')).press('Enter')
            await expect(page.locator('.multitrack-study-head strong')).to_have_text('测试曲目乙')
            await expect(page.get_by_role('combobox', name='素材来源')).to_have_value('fixture-source')
            zip_url = page.get_by_role('textbox', name='ZIP 直链')
            await zip_url.fill('https://example.com/stems.zip')
            await expect(page.get_by_role('button', name='导入试听')).to_be_enabled()
            await page.get_by_role('button', name='清除 ZIP 直链').click()
            await expect(page.get_by_role('button', name='导入试听')).to_be_disabled()
            await page.get_by_role('button', name='分轨', exact=True).click()
            await expect(page.get_by_role('button', name='分离音轨')).to_be_disabled()
            engine = page.get_by_role('combobox', name='分离模式')
            await expect(engine.get_by_role('option', name='六轨细分')).to_be_disabled()
            await registry.click()
            await page.set_viewport_size({'width': 390, 'height': 820})
            assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert fixture.registry_requests == 2
            assert not errors, errors
            legacy_scripts = [path for path in scripts if not path.endswith('.css') and re.search(
                r'mountMusicAnalysis|(?:^|[/_-])vue(?:[-_.]|$)|pinia|element-plus|/el-[^/]+\.js$', path, re.I,
            )]
            assert not legacy_scripts, legacy_scripts
            assert all(method == 'GET' for method, _ in fixture.requests), fixture.requests

            denied = await browser.new_page()
            blocked = Fixture(access)
            await blocked.attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not blocked.requests, blocked.requests
        finally:
            await browser.close()
    print('Music Tools route, score and creative workspaces, instrument registry, task polling, recording, playback, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
