"""Exercise the native partner table and its lazy editor with intercepted responses."""

import asyncio
import json
import re
import sys
from urllib.parse import unquote, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/fanxiu/activity-list/xianzhou-marathon"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
KEY = "fanxiu.activity-list.xianzhou-marathon"
CHARS = "/api/fanxiu/chars"
STORAGE = "fanxiu_xianzhou_marathon_partner_counts"
EDITOR = re.compile(r"/(?:FanxiuNoteEditor|noteTransport|mountLegacyApp|vue(?:-router)?|pinia)[-./]")
OCR = (
    '<pre data-codeyun-ocr-text="xianzhou-skills">'
    "【追风·简介】\n初始：初级技能效果\n一星：一星技能效果\n仙品零星：仙品技能效果</pre>"
)


class Fixture:
    def __init__(self, owner=False, allowed=True):
        self.owner, self.allowed = owner, allowed
        self.notes = {
            "凌玉灵": self.note(71, "凌玉灵", OCR, "html"),
            "黑凤王": self.note(72, "黑凤王", "仙舟 Markdown 样本", "markdown"),
        }
        self.notes["凌玉灵"]["custom_fields"] = [["source", "string", "onenote_fixture"]]
        self.calls = []
        self.editor = []
        self.errors = []
        self.fail_refresh = False

    def note(self, identity, name, content, format_type):
        return dict(id=identity, title=name, content=content, format_type=format_type, can_edit=self.owner,
                    private_level=0, node_type="memo", note_kind="fanxiu_char", weight=1, custom_fields=[], history=[],
                    start_at=1672531200, updated_at=1672531200, created_at=1672531200)

    async def attach(self, page, counts):
        await page.add_init_script(
            f"if (!localStorage.getItem({json.dumps(STORAGE)})) localStorage.setItem("
            f"{json.dumps(STORAGE)}, {json.dumps(json.dumps(counts, ensure_ascii=False))})")
        if self.owner:
            await page.add_init_script("localStorage.setItem('token', 'xianzhou-owner-fixture')")
        await page.route(API, self.serve)
        await page.route_web_socket(API, lambda _: None)
        page.on("request", lambda request: self.editor.append(request.url) if EDITOR.search(urlsplit(request.url).path) else None)
        page.on("pageerror", lambda error: self.errors.append(str(error)))

    async def serve(self, route):
        request = route.request
        path = unquote(urlsplit(request.url).path)
        user = dict(id=9, username="凡修手游", is_superuser=False)
        if path == "/api/access/context":
            subject = dict(kind="user" if self.owner else "anonymous", is_authenticated=self.owner, is_superuser=False,
                           user_id=user["id"] if self.owner else None, username=user["username"] if self.owner else None)
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision="fixture", subject=subject, overrides={}, items=[],
                effective_keys=[KEY] if self.allowed else [],
                flat_items={KEY: dict(effective_value=self.allowed, visible=self.allowed)},
            ))
        if path == "/api/access/context/revision":
            return await route.fulfill(json=dict(revision="fixture", user_id=user["id"] if self.owner else None))
        if path == "/api/auth/me":
            return await route.fulfill(json=user)
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path == "/api/notes/category-palette":
            return await route.fulfill(json=dict(items=[]))
        if path == CHARS:
            self.calls.append((request.method, path, None))
            if self.fail_refresh:
                return await route.fulfill(status=503, json=dict(detail="fixture outage"))
            return await route.fulfill(json=list(self.notes.values()))
        if request.method == "PUT" and (path.startswith(CHARS + "/") or path.startswith("/api/notes/")):
            payload = request.post_data_json
            self.calls.append((request.method, path, payload))
            if not self.owner or request.headers.get("authorization") != "Bearer xianzhou-owner-fixture":
                self.errors.append(f"unexpected unauthenticated write: {path}")
                return await route.fulfill(status=403, json=dict(detail="fixture access denied"))
            name = payload["title"]
            if path.startswith(CHARS + "/"):
                assert "content" not in payload and "start_at" not in payload, payload
            note = self.notes.setdefault(name, self.note(73, name, "", "html"))
            assert payload["note_kind"] == "fanxiu_char" and payload["weight_mode"] == "linear", payload
            note.update(payload)
            return await route.fulfill(json=note)
        return await route.fulfill(status=404, json={})


async def verify_reader(browser):
    page = await browser.new_page(viewport={"width": 420, "height": 820}, service_workers="block")
    fixture = Fixture()
    await fixture.attach(page, {"黑凤王": 7, "凌玉灵": 1, "南宫婉": 9})
    await page.goto(BASE + PATH, wait_until="commit")
    table = page.get_by_role("table", name="伙伴概率")
    await expect(table.get_by_role("row").nth(1)).to_contain_text("黑凤王")
    await expect(table.get_by_role("row").nth(1)).to_contain_text("仙品0星")
    await expect(table.get_by_role("row").nth(2)).to_contain_text("初级技能效果", timeout=30_000)
    assert fixture.calls == [("GET", CHARS, None)] and not fixture.editor, fixture.editor

    await expect(page.get_by_role("button", name="增加凌玉灵数量")).to_be_disabled()
    await table.get_by_role("button", name="凌玉灵", exact=True).click()
    source = page.locator(".xianzhou-note .source-html-preview")
    await expect(source).to_contain_text("追风", timeout=30_000)
    await expect(source).to_have_attribute("contenteditable", "false")
    await table.get_by_role("button", name="大衍神君", exact=True).click()
    await expect(page.get_by_role("status").filter(has_text="暂无人物文档")).to_be_visible()
    assert fixture.calls == [("GET", CHARS, None)], fixture.calls

    fixture.fail_refresh = True
    await page.get_by_role("button", name="刷新数据").click()
    await expect(page.get_by_role("alert").filter(has_text="当前显示本地缓存数据")).to_be_visible()
    await expect(table.get_by_role("row").nth(1)).to_contain_text("仙品0星")
    assert not fixture.errors, fixture.errors
    await page.close()


async def verify_owner(browser):
    page = await browser.new_page(viewport={"width": 1120, "height": 850}, service_workers="block")
    fixture = Fixture(owner=True)
    await fixture.attach(page, {"凌玉灵": 1})
    await page.goto(BASE + PATH, wait_until="commit")
    table = page.get_by_role("table", name="伙伴概率")
    partner = table.get_by_role("row").filter(has_text="凌玉灵")
    await expect(partner).to_contain_text("初级技能效果", timeout=30_000)
    await page.get_by_role("button", name="增加凌玉灵数量").click()
    await expect(partner).to_contain_text("绝品1星")
    await expect(partner).to_contain_text("一星技能效果")
    assert await page.evaluate("(key) => JSON.parse(localStorage.getItem(key))['凌玉灵']", STORAGE) == 2
    assert fixture.calls == [("GET", CHARS, None)] and not fixture.editor, fixture.editor

    await table.get_by_role("button", name="黑凤王", exact=True).click()
    markdown = page.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(markdown).to_contain_text("仙舟 Markdown 样本", timeout=30_000)
    async with page.expect_response(lambda r: r.url.endswith("/api/notes/72") and r.request.method == "PUT"):
        await markdown.locator('[data-slate-node="element"]').first.click(position={"x": 3, "y": 7})
        await markdown.press("End")
        await page.keyboard.type(" saved")
    assert "saved" in fixture.notes["黑凤王"]["content"], fixture.notes["黑凤王"]

    await table.get_by_role("button", name="凌玉灵", exact=True).click()
    source = page.locator(".xianzhou-note .source-html-preview[contenteditable=true]")
    await expect(source).to_be_visible(timeout=30_000)
    async with page.expect_response(lambda r: r.url.endswith("/api/notes/71") and r.request.method == "PUT"):
        await source.evaluate("""element => {
          element.append(document.createTextNode(' keepalive fixture'));
          element.dispatchEvent(new InputEvent('input', { bubbles: true }));
          window.dispatchEvent(new PageTransitionEvent('pagehide'));
        }""")
    assert "keepalive fixture" in fixture.notes["凌玉灵"]["content"]

    async with page.expect_response(lambda r: unquote(r.url).endswith(CHARS + "/大衍神君") and r.request.method == "PUT"):
        await table.get_by_role("button", name="大衍神君", exact=True).click()
    await expect(page.locator(".xianzhou-note .shared-note-editor")).to_be_visible(timeout=30_000)
    assert fixture.notes["大衍神君"]["note_kind"] == "fanxiu_char"
    assert not fixture.errors, fixture.errors
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_reader(browser)
            await verify_owner(browser)
            denied = await browser.new_page(service_workers="block")
            fixture = Fixture(owner=True, allowed=False)
            await fixture.attach(denied, {})
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30_000)
            assert not fixture.calls and not fixture.editor, (fixture.calls, fixture.editor)
        finally:
            await browser.close()
    print("Xianzhou counts, OCR, lazy HTML and Markdown notes, keepalive and access checks passed")


if __name__ == "__main__":
    asyncio.run(main())
