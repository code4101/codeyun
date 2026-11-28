"""Run against Vite with uv run --with playwright python frontend/tests/sessionMemos.browser.py."""
import re

from playwright.sync_api import expect, sync_playwright


ORIGIN = 'http://localhost:5173'


def fixture():
    return '''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<div id="app"></div><script type="module">
import { createRoot, h } from '/tests/fixtures/reactBrowser.ts';
import LingnetSessionMemos from '/src/plugins/modules/lingnet/LingnetSessionMemos.tsx';
import { PlateEditor } from '/src/components/rich-text/PlateEditor.tsx';
window.writes = [];
window.memoCounts = [];
window.failSave = false;
const api = {
  sessionMemos: async () => [],
  addSessionMemo: async (ai, session, text) => { window.writes.push(text); if (window.failSave) throw new Error('Save failed'); return {id:'memo',text}; },
  editSessionMemo: async (ai, session, id, text) => { window.writes.push(text); return {id,text}; },
  removeSessionMemo: async () => {},
};
const signal = new AbortController().signal;
createRoot(document.getElementById('app')).render(h('div', null,
  h('aside', {style: {width: 260}}, h(LingnetSessionMemos, {api, signal, ai:'codex', sessionId:'fixture', active:true,
    count: (...args) => window.memoCounts.push(args)})),
  h('main', null, h(PlateEditor, {markdown:true, modelValue:'Ordinary document', hideToolbar:true,
    onSave: () => window.writes.push('document save')}))));
</script>'''


def main():
    html = fixture()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        try:
            for mobile in (False, True):
                page = browser.new_page(viewport={'width': 320 if mobile else 1024, 'height': 720}, is_mobile=mobile, has_touch=mobile)
                page.route('**/__memo-markdown-test', lambda route: route.fulfill(content_type='text/html; charset=utf-8', body=html))
                page.goto(ORIGIN + '/__memo-markdown-test')
                panel = page.locator('aside')
                add = panel.get_by_role('button', name='添加卡片')
                add.click()
                body = panel.frame_locator('iframe').locator('[data-slate-editor]')
                expect(body).to_be_focused(timeout=20000)
                body.press('Enter')
                body.press_sequentially('First')
                body.dispatch_event('keydown', {'key': 'Enter', 'isComposing': True})
                body.press('Shift+Enter')
                body.press_sequentially('Second')
                expect(body).to_contain_text('Second')
                assert page.evaluate('window.writes') == []
                page.evaluate('window.failSave = true')
                body.press('Enter')
                expect(panel.get_by_role('alert')).to_have_text('Save failed')
                assert page.evaluate('window.memoCounts') == [['codex', 'fixture', 0]]
                saved = page.evaluate('window.writes[0]')
                assert re.fullmatch(r'First[^\S\n]*(?:\\|<br\s*/?>)?\s*\n+Second', saved), repr(saved)
                expect(body).to_contain_text('Second')
                page.evaluate('window.failSave = false')
                panel.get_by_role('button', name='保存').click()
                expect(panel.locator('iframe')).to_have_count(0)
                assert page.evaluate('window.writes') == [saved, saved]
                assert page.evaluate('window.memoCounts.at(-1)') == ['codex', 'fixture', 1]
                panel.get_by_role('button', name=re.compile('First.*Second')).click()
                expect(body).to_contain_text('Second')
                body.press('Escape')
                expect(panel.locator('iframe')).to_have_count(0)
                document = page.frame_locator('main iframe').locator('[data-slate-editor]')
                document.click()
                document.press('End')
                document.press('Enter')
                document.press_sequentially('Still editing')
                expect(document).to_contain_text('Still editing')
                assert page.evaluate('window.writes') == [saved, saved]
                panel.get_by_role('button', name=re.compile('First.*Second')).click()
                panel.get_by_role('button', name='删除', exact=True).click()
                panel.get_by_role('button', name='确认删除').click()
                expect(panel.get_by_role('button', name=re.compile('First.*Second'))).to_have_count(0)
                assert page.evaluate('window.memoCounts') == [['codex', 'fixture', count] for count in (0, 1, 0)]
                assert panel.evaluate('(panel) => panel.scrollWidth <= panel.clientWidth')
                page.close()
        finally:
            browser.close()
    print('PASS: shared Plate memo editor, Enter/Shift+Enter, IME, retry, memo counts, and unchanged document behavior')


if __name__ == '__main__':
    main()
