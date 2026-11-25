"""Run with uv run python frontend/tests/openScoreStudy.browser.py [base URL]."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = '/api/music-tools/open-scores'
PATH = '/tools/open-score-study?ui=1'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def part(name, role, pitch):
    notes = [dict(start=0, pitch=pitch, duration=4, velocity=88), dict(start=4, pitch=pitch + 2, duration=3, velocity=88)]
    return dict(name=name, role=role, program=0, channel=0, note_count=len(notes), range=['C3', 'C6'], notes=notes)


def work(identity, title, tracks):
    return dict(id=identity, title=title, composer='测试作曲家', level='入门', form='协奏曲', instrumentation=[p['name'] for p in tracks],
                description='测试乐谱描述', listen_focus=['主题与伴奏'], source_name='测试谱源', license_label='测试许可',
                source_url='https://example.invalid/score', midi_url='https://example.invalid/score.mid',
                pdf_url='https://example.invalid/score.pdf', study_kind='独奏主角', part_count=len(tracks), tempo_bpm=120,
                ticks_per_beat=384, duration=8, parts=tracks, cached_at=0, midi_size=24)


AUDIT = '''
window.audioAudit = { starts: 0, closed: 0 };
const Original = window.AudioContext;
window.AudioContext = class extends Original {
  createOscillator() {
    const oscillator = super.createOscillator();
    const originalStart = oscillator.start.bind(oscillator);
    oscillator.start = (...args) => { window.audioAudit.starts++; return originalStart(...args); };
    return oscillator;
  }
  close() { window.audioAudit.closed++; return super.close(); }
};
'''


async def main():
    items = {item['id']: item for item in [work('alpha', '测试曲甲', [part('Violin', '旋律', 67)]),
        work('beta', '测试曲乙', [part('Violin Solo', '主旋律', 69), part('Bass', '低音', 48)]),
        work('gamma', '测试曲丙', [part('Piano', '键盘', 60)])]}
    summaries = [{key: value for key, value in item.items() if key != 'parts'} for item in items.values()]
    alpha_started, alpha_release = asyncio.Event(), asyncio.Event()
    sample_started, sample_release = asyncio.Event(), asyncio.Event()

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            api_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')

            async def set_access(page, allowed):
                policy = await page.request.get(api_base + '/api/access/context')
                assert policy.ok
                access = await policy.json()
                access['flat_items']['tools.open-score-study'].update({'effective_value': allowed, 'visible': allowed})
                await page.route_web_socket('**/api/access/context/events', lambda _: None)
                await page.route('**/api/access/context', lambda route: route.fulfill(json=access))
                await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={
                    'revision': access['navigation_revision'], 'user_id': access.get('user_id'),
                }))

            page = await browser.new_page(viewport={'width': 1280, 'height': 900})
            requests, errors = [], []
            page.on('request', lambda request: requests.append(request.url))
            page.on('pageerror', lambda error: errors.append(str(error)))
            await page.add_init_script(AUDIT)
            await set_access(page, True)

            async def catalog(route):
                endpoint = urlsplit(route.request.url).path
                if endpoint == API:
                    return await route.fulfill(json={'works': summaries})
                identity = endpoint.split('/')[-1]
                if identity == 'alpha':
                    alpha_started.set()
                    await alpha_release.wait()
                try:
                    return await route.fulfill(json=items[identity])
                except PlaywrightError:
                    if identity != 'alpha':
                        raise

            async def samples(route):
                if 'acoustic_grand_piano' in route.request.url:
                    sample_started.set()
                    await sample_release.wait()
                try:
                    await route.fulfill(status=404, headers={'Access-Control-Allow-Origin': '*'})
                except PlaywrightError:
                    if 'acoustic_grand_piano' not in route.request.url:
                        raise

            await page.route(re.compile(re.escape(BASE + API) + r'(?:/.*)?$'), catalog)
            await page.route('https://gleitz.github.io/**', samples)
            await page.goto(BASE + PATH, wait_until='commit')
            await expect(page.get_by_role('heading', name='内置曲库分轨试听')).to_be_visible(timeout=30000)
            await asyncio.wait_for(alpha_started.wait(), 10)
            await page.get_by_role('button', name=re.compile('测试曲乙')).click()
            mix = page.get_by_role('region', name='乐器独听')
            violin = mix.get_by_role('checkbox', name='播放 Violin Solo', exact=True)
            bass = mix.get_by_role('checkbox', name='播放 Bass', exact=True)
            await expect(violin).to_be_checked()
            alpha_release.set()
            await expect(page.get_by_role('heading', name='测试曲甲', exact=True)).to_have_count(0)
            await page.get_by_role('button', name='只听主角').click()
            await expect(bass).not_to_be_checked()
            await mix.get_by_role('button', name=re.compile('^Bass')).click()
            await page.get_by_role('button', name='只听当前').click()
            await expect(violin).not_to_be_checked()
            await expect(bass).to_be_checked()
            await page.get_by_role('button', name='全开', exact=True).click()
            await expect(violin).to_be_checked()
            await mix.get_by_role('slider', name='Bass音量').fill('0.25')
            await expect(mix.get_by_role('slider', name='Bass音量')).to_have_value('0.25')

            transport = page.get_by_role('region', name='播放控制')
            progress = transport.get_by_role('slider', name='试听进度')
            await transport.get_by_role('button', name='播放', exact=True).click()
            await expect(transport.get_by_role('button', name='暂停', exact=True)).to_be_visible()
            await page.wait_for_function("Number(document.querySelector('.timeline-slider').value) > .15 && window.audioAudit.starts > 0")
            await transport.get_by_role('button', name='暂停', exact=True).click()
            await progress.fill('2.5')
            await expect(progress).to_have_value('2.5')
            await expect(mix.locator('.note-block.active').first).to_be_visible()

            await page.get_by_role('button', name=re.compile('测试曲丙')).click()
            await expect(page.get_by_role('heading', name='测试曲丙', exact=True)).to_be_visible()
            await transport.get_by_role('button', name='播放', exact=True).click()
            await asyncio.wait_for(sample_started.wait(), 10)
            assert await page.evaluate('window.audioAudit.closed') == 1
            starts = await page.evaluate('window.audioAudit.starts')
            await page.get_by_role('button', name=re.compile('测试曲乙')).click()
            sample_release.set()
            await page.wait_for_function('window.audioAudit.closed >= 2')
            await expect(transport.get_by_role('button', name='播放', exact=True)).to_be_visible()
            assert await page.evaluate('window.audioAudit.starts') == starts
            assert sum(url.endswith(API + '/beta') for url in requests) == 1
            await page.set_viewport_size({'width':390, 'height':820})
            assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert not errors and not any(LEGACY.search(url) for url in requests), errors

            denied = await browser.new_page()
            blocked = []
            denied.on('request', lambda request: blocked.append(request.url) if API in request.url or 'gleitz.github.io' in request.url else None)
            await set_access(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not blocked, blocked
        finally:
            alpha_release.set()
            sample_release.set()
            await browser.close()
    print('open score collection, mixer, playback, stale MIDI and audio cleanup, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
