"""Profile canvas selection and body editing with React and in-memory storage.
uv run python frontend/tests/projectGraphHover.browser.py [fixture.prg]
"""
import asyncio
import base64
from collections import Counter
import json
from io import BytesIO
from pathlib import Path
import statistics
import sys
import tempfile
import uuid
import zipfile

import msgpack
from playwright.async_api import async_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.core.project_graph.codec import export_prg


def fixture():
    image = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1sAAAAASUVORK5CYII='
    bodies = [
        ('带图片的节点', -70, -23, [{'type': 'img', 'url': image, 'children': [{'text': ''}]} for _ in range(4)]),
        ('空正文节点', -405, 70, []),
    ]
    objects = {}
    for title, x, y, details in bodies:
        identity = str(uuid.uuid4())
        objects[identity] = {'_': 'TextNode', 'uuid': identity, 'text': title, 'details': details,
                             'collisionBox': {'_': 'CollisionBox', 'shapes': [{'_': 'Rectangle',
                                 'location': {'_': 'Vector', 'x': x, 'y': y},
                                 'size': {'_': 'Vector', 'x': 140, 'y': 55}}]}}
    objects['@order'] = {'value': list(objects)}
    objects['@metadata'] = {'value': {'version': '2.7.0'}}
    template = BytesIO()
    with zipfile.ZipFile(template, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([]))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': '2.7.0'}))
    return export_prg(template.getvalue(), objects)


async def main():
    custom = len(sys.argv) > 1
    data = base64.b64encode(Path(sys.argv[1]).read_bytes() if custom else fixture()).decode()
    html = '''<style>body{margin:0}#app{display:flex;height:900px}#canvas{width:900px;flex:none}
    #details{display:flex;flex-direction:column;flex:1;min-height:0;min-width:0}</style>
    <div id="app"><div id="canvas"></div><div id="details"></div></div><script type="module">
    import { mountGraphCanvas } from '/tests/fixtures/mountGraphCanvas.ts';
    import { mountNodeDetails } from '/tests/fixtures/mountNodeDetails.ts';
    window.boot = (bytes, custom) => {
      localStorage.setItem('hover-fixture', JSON.stringify({x: custom ? -90 : 0, y: custom ? 7260 : 0, scale: 1}));
      const storage = {
        read:async()=>({id:'fixture',title:'fixture',bytes:Uint8Array.from(atob(bytes),c=>c.charCodeAt(0)),revision:1}),
        write:async(id,title,bytes,revision)=>({id,title,bytes,revision:revision+1})};
      window.events=[];
      const details = mountNodeDetails(document.getElementById('details'), {}, {
        change: (id, value) => canvas.handle.updateDetails(id, value),
      });
      const canvas = mountGraphCanvas(document.getElementById('canvas'), {
        documentId:'fixture', title:'fixture', storage, detailsActive:true, viewStateKey:'hover-fixture',
      }, {
        status: value => window.status = value,
        details: node => {details.update({node}); window.events.push({title:node?.title, time:performance.now()})},
        error: message => window.error = message,
      });
      window.enter = () => details.controller.toggleMode();
    };
    </script>'''
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1300, 'height': 950})
            page.on('pageerror', lambda e: print('ERROR', str(e), flush=True))
            await page.route('**/__graph-hover-test', lambda r: r.fulfill(content_type='text/html', body=html))
            await page.goto('http://localhost:5173/__graph-hover-test')
            await page.evaluate('([bytes, custom]) => window.boot(bytes, custom)', [data, custom])
            await page.locator('iframe[title="ProjectGraph 编辑器"]:not(.pending)').wait_for(timeout=60000)
            canvas = page.frame_locator('iframe[title="ProjectGraph 编辑器"]').locator('canvas').first
            await canvas.wait_for()
            await page.wait_for_timeout(500)
            folder = Path(tempfile.gettempdir()) / 'codeyun' / 'plate-collapse'
            folder.mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=str(folder/'graph-before-hover.png'))
            cdp = await page.context.new_cdp_session(page)
            await cdp.send('Profiler.enable')
            await cdp.send('Profiler.start')
            print('hovering target', flush=True)
            action = asyncio.create_task(canvas.click(position={'x': 450, 'y': 450}, timeout=10000))
            await asyncio.sleep(2)
            profile = (await cdp.send('Profiler.stop'))['profile']
            (folder/'hover-profile.json').write_text(json.dumps(profile), encoding='utf-8')
            counts = Counter(profile.get('samples', []))
            nodes = {n['id']: n for n in profile['nodes']}
            for node_id, count in counts.most_common(12):
                frame = nodes[node_id]['callFrame']
                print(count, frame['functionName'], frame['url'].split('/')[-1], frame['lineNumber'], frame['columnNumber'], flush=True)
            await action
            print('selection', await page.evaluate('window.events'), flush=True)
            body = page.frame_locator('iframe[title="Plate 正文编辑器"]')
            await expect(body.locator('img')).to_have_count(4)
            times = []
            for i in range(10):
                await canvas.click(position={'x': 100, 'y': 545})
                await expect(body.locator('img')).to_have_count(0)
                start = asyncio.get_running_loop().time()
                await canvas.click(position={'x': 450, 'y': 450})
                await expect(body.locator('img')).to_have_count(4)
                times.append((asyncio.get_running_loop().time()-start)*1000)
            print(f'click-to-body: {statistics.mean(times):.1f} ± {statistics.stdev(times):.1f} ms (n=10)', flush=True)
            await page.screenshot(path=str(folder/'graph-after-hover.png'))
            await page.evaluate('window.enter()')
            await body.get_by_role('button', name='插入折叠块', exact=True).click()
            block = body.locator('.codeyun-collapse').last
            await expect(block).to_be_in_viewport()
            await page.keyboard.type('new collapse body')
            await expect(block).to_contain_text('new collapse body')
            await page.screenshot(path=str(folder/'graph-insert-collapse.png'))
            print('PASS unfocused insertion in actual PG/body bridge is visible and editable', flush=True)
        finally:
            await browser.close()


asyncio.run(main())
