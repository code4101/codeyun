"""Repeat real-browser reader timings; no cache clearing or original-tab mutation.

Uses a foreground tab and the managed Chrome profile's normal HTTP cache.
Background tabs throttle animation frames and distort scroll/render timings.
Each trial opens a fresh
reader, then navigates to section 1.1 and scrolls across its boundary to 1.2.
Reports readable previews separately from native PDF canvas completion.
"""

import sys as _sys
from pathlib import Path as _Path
_repo_root = str(_Path(__file__).resolve().parents[2])
if _repo_root not in _sys.path:
    _sys.path.insert(0, _repo_root)

import json
import argparse
import statistics
import time

import xlproject.loadenv
from DrissionPage import Chromium, ChromiumOptions
from DrissionPage.errors import ContextLostError
from backend.core.devices.dp_browser import resolve_dp_browser_debug_address
from backend.core.access.auth import create_local_owner_session

PROBE = """const n=arguments[0],r=document.querySelector('.pdf-continuous-scroll');
const p=n?r?.querySelector(`[data-page="${n}"]`):[...(r?.children||[])].find(e=>e.getBoundingClientRect().bottom>r.getBoundingClientRect().top+100);
const img=p?.querySelector('img'),c=p?.querySelector('.continuous-canvas');
return {visible:!!((img?.complete&&img.naturalWidth&&img.checkVisibility())||(c?.width&&c.checkVisibility())),native:!!(c?.width&&c.checkVisibility()),error:[...document.querySelectorAll('.page-status')].some(e=>e.innerText.includes('失败'))};"""


def measure(tab, began, page=0, limit=35):
    readable = None
    ever_error = False
    while time.perf_counter() - began < limit:
        try:
            state = tab.run_js(PROBE, page)
            ever_error = ever_error or state['error']
            elapsed = round(time.perf_counter() - began, 3)
            if state['visible'] and readable is None:
                readable = elapsed
            if state['native']:
                return dict(readable=readable, native=elapsed, error=ever_error)
        except ContextLostError:
            pass
        time.sleep(.1)
    return dict(readable=readable, native=None, error=ever_error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', action='append', help='Repeat to select specific origins')
    parser.add_argument('--trials', type=int, default=3)
    args = parser.parse_args()
    browser = Chromium(ChromiumOptions(read_file=False).set_address(resolve_dp_browser_debug_address()).existing_only())
    rows = []
    original = next((tab.tab_id for tab in browser.get_tabs() if tab.run_js('return document.visibilityState') == 'visible'), None)
    for origin in args.origin or ['http://localhost:5173', 'https://code4101.com']:
        for trial in range(args.trials):
            began = time.perf_counter()
            tab = browser.new_tab(origin + '/notes/library?id=1071775612099501', background=False)
            try:
                if '/login' in tab.url:
                    tab.run_js('localStorage.setItem("token",arguments[0])', create_local_owner_session(username='code4101')['access_token'])
                    began = time.perf_counter()
                    tab.get(origin + '/notes/library?id=1071775612099501')
                for action, page in [('open', 0), ('jump', 30), ('scroll', 32)]:
                    if action == 'jump':
                        began = time.perf_counter()
                        tab.ele('text:1.1 达到某种目的的手段').click()
                    elif action == 'scroll':
                        began = time.perf_counter()
                        tab.run_js('const r=document.querySelector(".pdf-continuous-scroll"),p=[...r.children].find(e=>Number(e.dataset.page)===arguments[0]);r.scrollTop+=p.getBoundingClientRect().top-r.getBoundingClientRect().top-12;r.dispatchEvent(new Event("scroll"))', page)
                    row = dict(origin=origin, trial=trial, action=action, **measure(tab, began, page))
                    rows.append(row)
                    print(json.dumps(row), flush=True)
            finally:
                tab.close()
    if original:
        browser.activate_tab(original)
    for origin in sorted({r['origin'] for r in rows}):
        for action in ['open', 'jump', 'scroll']:
            group = [r for r in rows if r['origin'] == origin and r['action'] == action]
            result = dict(origin=origin, action=action, errors=sum(bool(r['error']) for r in group))
            for metric in ['readable', 'native']:
                values = [r[metric] for r in group if r[metric] is not None]
                result[metric] = dict(mean=round(statistics.mean(values), 3), sd=round(statistics.pstdev(values), 3), n=len(values), timeouts=len(group)-len(values)) if values else dict(timeouts=len(group))
            print('SUMMARY', json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
