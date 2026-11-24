"""Catalog selection, docking persistence and real content allocation at every width.

Run: uv run python frontend/tests/zaohuaCatalogWorkspace.browser.py
Set ZAOHUA_WORKSPACE_URL to an origin (e.g. https://code4101.com) for release verification.
Uses a temporary tab and restores the browser's layout/view preferences in finally.
"""
import json
import os
import time

import xlproject.loadenv
from DrissionPage import Chromium, ChromiumOptions
from DrissionPage.errors import ContextLostError

from backend.core.devices.dp_browser import resolve_dp_browser_debug_address


def main():
    browser = Chromium(ChromiumOptions(read_file=False)
                       .set_address(resolve_dp_browser_debug_address()).existing_only())
    origin = os.environ.get('ZAOHUA_WORKSPACE_URL', 'http://localhost:5173').rstrip('/')
    tab = browser.new_tab(origin)
    keys = [f'zaohua:{name}:workspace' for name in ('alchemy', 'furnaces', 'herbs')]
    keys += ['zaohua:alchemy:view-mode', 'zaohua:alchemy:grade-filter']
    saved = tab.run_js('return Object.fromEntries(JSON.parse(arguments[0]).map(k=>[k,localStorage.getItem(k)]))', json.dumps(keys))

    def wait(js):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if tab.run_js('return Boolean(' + js + ')'):
                    return
            except ContextLostError:
                pass  # A real reload replaces the JavaScript execution context.
            time.sleep(.05)
        raise AssertionError(js)

    def viewport(width, height):
        tab.run_cdp('Emulation.setDeviceMetricsOverride', width=width, height=height,
                    deviceScaleFactor=1, mobile=False)

    def visit(path):
        tab.get(origin + '/zaohua/' + path)
        wait("document.querySelector('[data-dock-tool=details] h2')")
        if path.startswith('furnaces'):
            wait("document.querySelector('[data-dock-content] tbody tr')")
        wait("![...document.querySelectorAll('.el-loading-mask')].some(e=>e.getBoundingClientRect().height>0)")

    try:
        tab.run_js('JSON.parse(arguments[0]).forEach(k=>localStorage.removeItem(k))', json.dumps(keys))
        viewport(1600, 1000)
        visit('furnaces?item_id=992471')
        assert tab.ele('css:[data-dock-tool=details] h2').text == '青木炉'
        opened_width = tab.run_js("return document.querySelector('[data-dock-content]').getBoundingClientRect().width")
        rail = tab.ele('css:nav[data-side=right] button')
        rail.click()
        wait("document.querySelector('nav[data-side=right] button').getAttribute('aria-pressed')==='false'")
        wait(f"document.querySelector('[data-dock-content]').getBoundingClientRect().width>{opened_width + 300}")
        # Clicking the already-selected row must reopen the tool.
        tab.ele('css:[data-dock-content] tr[data-selected=true]').click()
        wait("document.querySelector('nav[data-side=right] button').getAttribute('aria-pressed')==='true'")
        second = tab.ele('css:[data-dock-content] tbody tr:nth-child(2)')
        expected = second.ele('css:.grade-meter').text
        second.click()
        wait(f"document.querySelector('[data-dock-tool=details] h2').innerText==={expected!r}")
        assert 'item_id=' in tab.url

        # Exercise the shared HTML drag/drop handlers, without changing controller state directly.
        tab.run_js("""window.catalogDrag = new DataTransfer();
          document.querySelector('nav[data-side=right] button').dispatchEvent(
            new DragEvent('dragstart',{bubbles:true,dataTransfer:window.catalogDrag}));""")
        wait("document.querySelector('nav[data-side=bottom]')")
        tab.run_js("""document.querySelector('nav[data-side=bottom]').dispatchEvent(
          new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:window.catalogDrag}));
          delete window.catalogDrag;""")
        wait("document.querySelector('nav[data-side=bottom] button[aria-pressed=true]')")
        edge = tab.ele('css:[data-dock-tool=details][data-side=bottom] [role=separator]')
        before = int(edge.attr('aria-valuenow'))
        edge.run_js("this.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowUp',bubbles:true}))")
        wait(f"document.querySelector('[data-dock-tool=details][data-side=bottom] [role=separator]').getAttribute('aria-valuenow')==='{before + 20}'")
        tab.refresh()
        wait("document.querySelector('nav[data-side=bottom] button[aria-pressed=true]')")
        assert int(tab.ele('css:[data-dock-tool=details][data-side=bottom] [role=separator]').attr('aria-valuenow')) == before + 20

        # A new portrait workspace defaults to the bottom, with independently scrolling content.
        viewport(900, 1200)
        visit('herbs')
        assert tab.ele('css:nav[data-side=bottom] button').attr('aria-pressed') == 'true'
        tab.ele('css:.matrix-herb').click()
        wait("new URL(location.href).searchParams.has('item_id')")
        assert tab.run_js("return document.querySelector('[data-dock-content]').getBoundingClientRect().height>200")

        viewport(1600, 1000)
        tab.run_js("localStorage.setItem('zaohua:alchemy:view-mode','list')")
        visit('alchemy')
        tab.ele('css:.recipe-table tbody tr:nth-child(2)').click()
        wait("new URL(location.href).searchParams.has('recipe_id')")
        assert tab.ele('css:nav[data-side=right] button').attr('aria-pressed') == 'true'

        # Narrow catalogs stay docked: closing details gives height back to the list.
        viewport(480, 900)
        visit('furnaces')
        assert not tab.run_js("return Boolean(document.querySelector('.is-mobile-tools'))")
        tab.ele('css:[data-dock-content] tbody tr').click()
        wait("document.querySelector('nav[data-side=bottom] button[aria-pressed=true]')")
        opened_height = tab.run_js("return document.querySelector('[data-dock-content]').getBoundingClientRect().height")
        assert tab.run_js('''const content=document.querySelector('[data-dock-content]').getBoundingClientRect();
          const tool=document.querySelector('[data-dock-tool=details]').getBoundingClientRect();
          return content.bottom<=tool.top && tool.height>100''')
        tab.ele('css:nav[data-side=bottom] button').click()
        wait(f"document.querySelector('[data-dock-content]').getBoundingClientRect().height>{opened_height + 100}")
        tab.ele('css:[data-dock-content] tr[data-selected=true]').click()
        wait(f"Math.abs(document.querySelector('[data-dock-content]').getBoundingClientRect().height-{opened_height})<1")
        print('PASS: selection/deep links, reopen, drag, resize, restore, desktop width and narrow-screen height allocation')
    finally:
        try:
            wait("document.readyState !== 'loading'")
            tab.run_js('''for(const [k,v] of Object.entries(JSON.parse(arguments[0]))) {
              if(v===null)localStorage.removeItem(k);else localStorage.setItem(k,v)
            }''', json.dumps(saved))
            tab.run_cdp('Emulation.clearDeviceMetricsOverride')
        finally:
            tab.close()


if __name__ == '__main__':
    main()
