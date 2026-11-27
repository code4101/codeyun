"""uv run --with playwright python frontend/tests/projectGraphViewReset.browser.py

Actual workspace and embedded camera, with isolated browser storage and mock files.
"""
import asyncio
import runpy
from pathlib import Path

from playwright.async_api import async_playwright, expect

ORIGIN = 'http://127.0.0.1:5173'
FIXTURE = runpy.run_path(str(Path(__file__).with_name('projectGraphReactRoute.browser.py')))


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1400, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            reads, _ = await FIXTURE['attach'](page)
            await page.add_init_script('''
              if (window === window.top) {
                localStorage.setItem('codeyun.project-graph.tabs:918', '["1","2"]');
                for(const id of ['1','2']) localStorage.setItem('codeyun.project-graph.view:918:'+id,
                  JSON.stringify({scale:0.37,x:900,y:800}));
              }
            ''')
            await page.goto(ORIGIN + '/notes/project-graph?doc=1&ui=1')
            await page.locator('.editor-slot:not(.parked) iframe:not(.pending)').wait_for(timeout=60000)
            await expect(page.get_by_role('tablist')).to_have_count(1)
            await expect(page.frame_locator('iframe').locator('[data-pg-tab-bar]')).to_have_count(0)
            key = 'codeyun.project-graph.view:918:'
            state = lambda id: page.evaluate('(key)=>JSON.parse(localStorage.getItem(key))', key + id)
            assert await state('1') == dict(scale=0.37, x=900, y=800)
            await page.get_by_role('tab', name='图乙.prg', exact=True).click(button='right')
            await page.get_by_role('menuitem', name='重置比例与位置', exact=True).click()
            assert await state('2') is None
            await expect(page.get_by_role('tab', name='图甲.prg', exact=True)).to_have_attribute('aria-selected', 'true')
            await page.get_by_role('tab', name='图甲.prg', exact=True).click(button='right')
            await page.get_by_role('menuitem', name='重置比例与位置', exact=True).click()
            await page.wait_for_function('JSON.parse(localStorage.getItem("codeyun.project-graph.view:918:1")).x === 0')
            reset = await state('1')
            assert reset['scale'] > 0.37 and reset['y'] == 0
            await page.get_by_role('tab', name='图乙.prg', exact=True).click()
            await page.locator('.editor-slot:not(.parked) iframe:not(.pending)').wait_for(timeout=60000)
            await page.wait_for_function('localStorage.getItem("codeyun.project-graph.view:918:2") !== null')
            assert await state('2') == reset, (await state('2'), reset)
            await page.get_by_role('tab', name='图甲.prg', exact=True).click()
            await page.locator('.editor-slot:not(.parked) iframe:not(.pending)').wait_for(timeout=60000)
            assert await state('1') == reset
            assert all(method == 'GET' for _, method in reads), reads
            assert not errors, errors
            print('PASS: active/inactive tab reset, persisted fit/center, read-only viewing, zero document mutations')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
