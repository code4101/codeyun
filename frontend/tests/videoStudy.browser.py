"""Exercise the React video route with intercepted APIs and an isolated player."""

import asyncio
import base64
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/tools/video-study"
API = "/api/video-study/"
FIRST = "BV17C4P6CE5f"
SECOND = "BV1xx411c7mD"
TOKEN = "fixture." + base64.urlsafe_b64encode(b'{"sub":"17"}').decode().rstrip("=") + ".invalid"
SEGMENTS = [{"start": 0, "end": 19, "text": "第一段视频字幕"}]
VTT = "WEBVTT\n\n00:00:00.000 --> 00:00:19.000\n第一段视频字幕\n"
PLAYER = """
window.DPlayer = class {
  constructor(options) {
    this.video = document.createElement('video');
    this.video.dataset.fixtureSrc = options.video.url;
    options.container.append(this.video);
    const setting = document.createElement('div');
    setting.className = 'dplayer-setting-origin-panel';
    options.container.append(setting);
    this.video.play = async () => {};
    Object.defineProperty(this.video, 'readyState', { value: 1 });
    let seconds = 0;
    Object.defineProperty(this.video, 'currentTime', {
      get() { return seconds },
      set(value) {
        seconds = value;
        this.dispatchEvent(new Event('seeked'));
        this.dispatchEvent(new Event('timeupdate'));
      },
    });
  }
  on(name, handler) { this.video.addEventListener(name, handler) }
  speed(value) { this.video.playbackRate = value }
  destroy() { this.video.remove() }
};
"""


def study(identity):
    return {
        "title": "研读测试一" if identity == FIRST else "研读测试二",
        "duration": 23,
        "source_url": f"https://www.bilibili.com/video/{identity}/",
        "media_url": f"/fixture/{identity}/local.mp4",
        "subtitle_source": "ocr-reviewed",
        "subtitle_status": "ready",
        "subtitle_stage": "complete",
        "segments": SEGMENTS,
    }


class Fixture:
    def __init__(self, context):
        self.context = context
        self.calls = []
        self.pages_errors = []
        self.legacy_requests = []
        self.notes = {}
        self.waiting_refresh = asyncio.Event()
        self.release_refresh = asyncio.Event()

    async def attach(self, page, *, allowed=True):
        await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket("**/api/access/context/events", lambda _: None)
        page.on("pageerror", lambda error: self.pages_errors.append(str(error)))
        page.on("request", lambda request: self.legacy_requests.append(request.url)
                if re.search(r"/(?:startMainApp|mountLegacyApp|vue-route-registry|mountVideoStudyDock)[-./]", request.url)
                else None)

        async def serve(route):
            request = route.request
            url = urlsplit(request.url)
            path = url.path
            if path == "/api/access/context":
                subject = {**self.context["subject"], "kind": "user", "user_id": 17, "is_authenticated": True}
                flat = dict(self.context["flat_items"])
                key = "tools.video-study"
                flat[key] = {**flat[key], "effective_value": allowed, "visible": allowed}
                return await route.fulfill(json={**self.context, "subject": subject, "flat_items": flat})
            if path == "/api/access/context/revision":
                return await route.fulfill(json={"revision": self.context["navigation_revision"], "user_id": 17})
            if path == "/api/auth/me":
                return await route.fulfill(json={"id": 17, "username": "video-fixture", "is_superuser": False})
            if path == "/api/auth/me/navigation-preferences":
                return await route.fulfill(json={})
            if not path.startswith(API):
                return await route.fulfill(status=404, json={})
            params = parse_qs(url.query)
            self.calls.append((request.method, path.removeprefix(API), params))
            assert allowed and request.headers.get("authorization") == "Bearer " + TOKEN
            if request.method == "POST":
                identity, _, endpoint = path.removeprefix(API).partition("/")
                assert identity == FIRST and endpoint == "my-subtitles/commands", request.url
                payload = request.post_data_json
                assert payload["revision"] == 1
                command = payload["command"]
                assert command["action"] == "insert_markdown"
                assert command["before_block_id"] == "paragraph"
                self.notes[identity] = command["text"]
                return await route.fulfill(json=self.transcript(identity))
            assert request.method == "GET", request.url
            return await self.respond_video(route, path.removeprefix(API), params)

        async def player(route):
            if urlsplit(route.request.url).query:
                return await route.fallback()
            return await route.fulfill(body=PLAYER, content_type="application/javascript")

        await page.route(re.compile(r"^https?://[^/]+/api/"), serve)
        await page.route(re.compile(r"/DPlayer\.min(?:-[\w-]+)?\.js(?:\?.*)?$"), player)

    async def respond_video(self, route, path, params):
        if path == "groups/bilibili":
            items = [{"id": identity, "title": study(identity)["title"], "duration": 23, "parent": None}
                     for identity in (FIRST, SECOND)]
            return await route.fulfill(json={"items": items, "folders": []})
        if path == "groups/chan/transcription-progress":
            return await route.fulfill(json={"total": 0, "folders": []})
        if path.startswith("groups/"):
            return await route.fulfill(json={"items": [], "folders": []})
        identity, _, endpoint = path.partition("/")
        if identity not in {FIRST, SECOND}:
            return await route.fulfill(status=404, json={})
        if endpoint == "online":
            if params.get("refresh") == ["true"]:
                self.waiting_refresh.set()
                await self.release_refresh.wait()
                try:
                    return await route.fulfill(status=503, json={"detail": "过期请求"})
                except PlaywrightError:
                    return None
            quality = int(params["quality"][0])
            return await route.fulfill(json={"url": f"/fixture/{identity}/online-{quality}.mp4", "quality": quality,
                                             "qualities": [{"id": 64, "label": "720p"}, {"id": 80, "label": "1080p"}]})
        if endpoint == "my-subtitles":
            return await route.fulfill(json=self.transcript(identity))
        if endpoint in {"keyframes", "danmaku"}:
            return await route.fulfill(json={"items": []})
        if endpoint == "comments":
            if params.get("root"):
                return await route.fulfill(json={"total": 1, "items": [{"id": "reply", "author": "测试回复", "text": "明白"}]})
            return await route.fulfill(json={"total": 1, "items": [{
                "id": "comment", "author": "测试观众", "text": "请看 00:12", "likes": 3, "time": 1,
                "reply_count": 1, "replies": [],
            }]})
        if endpoint == "subtitles.vtt":
            return await route.fulfill(body=VTT, content_type="text/vtt")
        if not endpoint:
            return await route.fulfill(json=study(identity))
        return await route.fulfill(status=404, json={})

    def transcript(self, identity):
        blocks = [{"id": "paragraph", "kind": "paragraph", "cueIds": ["sentence"]}]
        if identity in self.notes:
            blocks.insert(0, {"id": "note", "kind": "markdown", "cueIds": [], "text": self.notes[identity]})
        return {"revision": 1 + int(identity in self.notes), "segments": SEGMENTS, "document": {
            "cues": [{"id": "sentence", "start": 0, "end": 19}],
            "blocks": blocks,
        }}


async def verify_video(browser, context):
    page = await browser.new_page(viewport={"width": 1280, "height": 840}, service_workers="block")
    fixture = Fixture(context)
    await fixture.attach(page)
    await page.goto(BASE + PATH + "?ui=1", wait_until="commit")
    await expect(page.get_by_role("heading", name="研读测试一")).to_be_visible(timeout=40_000)
    await expect(page.get_by_text("第一段视频字幕", exact=True)).to_be_visible(timeout=30_000)
    await expect(page.get_by_role("button", name="新视频")).to_be_enabled()
    resource = page.get_by_role("treeitem").filter(has_text="研读测试一")
    await resource.click(button="right")
    await expect(page.get_by_role("menuitem", name="自订系列…", exact=True)).to_be_visible()
    await page.locator(".study-player h1").click()
    await resource.press("Control+Shift+n")
    draft_folder = page.get_by_role("textbox", name="新建目录名称", exact=True)
    await expect(draft_folder).to_be_focused()
    await draft_folder.press("Escape")
    await expect(draft_folder).to_have_count(0)
    await page.locator(".study-player h1").click()
    await page.keyboard.press("Control+f")
    search = page.get_by_role("searchbox", name="搜索视频资源")
    await expect(search).to_be_focused()
    await search.press("Escape")

    media = page.frame_locator("iframe[title='视频播放器']")
    video = media.locator("video")
    await expect(video).to_have_attribute("data-fixture-src", f"/fixture/{FIRST}/online-64.mp4")
    captions = media.get_by_role("switch", name="叠加字幕")
    await captions.click()
    await expect(captions).to_have_attribute("aria-checked", "true")
    assert await page.evaluate(f"localStorage.getItem('codeyun.video-study.captions:17:{FIRST}')") == "on"
    assert await video.evaluate("(video) => video.textTracks[0].mode") == "showing"

    await page.get_by_role("button", name="在此插入 Markdown", exact=True).click()
    editor = page.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(editor).to_be_visible(timeout=30_000)
    await editor.locator('[data-slate-node="element"]').first.click(position={"x": 3, "y": 7})
    await editor.press("Home")
    await page.keyboard.type("study fixture note")
    await expect(editor).to_contain_text("study fixture note")
    await page.get_by_role("button", name="完成", exact=True).click()
    await expect(page.locator(".markdown-cell").get_by_text("study fixture note", exact=True)).to_be_visible()
    assert fixture.notes[FIRST].strip() == "study fixture note"

    await page.get_by_role("button", name="评论", exact=True).click()
    await expect(page.get_by_text("测试观众")).to_be_visible()
    await page.get_by_role("button", name="00:12", exact=True).click()
    assert await video.evaluate("(video) => video.currentTime") == 12
    await page.get_by_role("button", name="查看 1 条回复").click()
    await expect(page.get_by_text("测试回复：")).to_be_visible()

    await page.get_by_label("视频清晰度").select_option("80")
    await expect(video).to_have_attribute("data-fixture-src", f"/fixture/{FIRST}/online-80.mp4")
    assert await video.evaluate("(video) => video.currentTime") == 12
    await page.get_by_role("button", name="重新连接", exact=True).click()
    await asyncio.wait_for(fixture.waiting_refresh.wait(), timeout=5)
    await page.get_by_label("视频来源", exact=True).select_option("local")
    fixture.release_refresh.set()
    await expect(video).to_have_attribute("data-fixture-src", f"/fixture/{FIRST}/local.mp4")
    await expect(page.get_by_text("过期请求")).to_have_count(0)
    assert await page.evaluate(f"localStorage.getItem('codeyun.video-study.position:17:{FIRST}')") == "12"

    await page.get_by_text("文件", exact=True).hover()
    async with page.expect_download() as download:
        await page.get_by_text("导出字幕 VTT", exact=True).click()
    assert (await download.value).suggested_filename == f"{FIRST}.vtt"

    await page.get_by_role("tree", name="B 站视频").get_by_text("研读测试二", exact=True).click()
    await expect(page).to_have_url(re.compile(r"[?&]id=" + SECOND + "$"))
    await expect(page.get_by_role("heading", name="研读测试二")).to_be_visible()
    await expect(video).to_have_attribute("data-fixture-src", f"/fixture/{SECOND}/local.mp4")
    assert not any(re.search(r"/(?:startMainApp|mountLegacyApp|vue-route-registry)[-./]", url)
                   for url in fixture.legacy_requests), fixture.legacy_requests
    assert not fixture.pages_errors, fixture.pages_errors
    await page.close()


async def verify_denied(browser, context):
    page = await browser.new_page(viewport={"width": 390, "height": 720}, service_workers="block")
    fixture = Fixture(context)
    await fixture.attach(page, allowed=False)
    await page.goto(BASE + PATH + f"?ui=1&id={SECOND}", wait_until="commit")
    await expect(page.locator("[data-page-access=denied]")).to_be_visible(timeout=40_000)
    assert not fixture.calls and not fixture.legacy_requests, (fixture.calls, fixture.legacy_requests)
    await page.close()


async def main():
    api_base = os.environ.get("CODEYUN_BROWSER_TEST_API_BASE", BASE).rstrip("/")
    with urlopen(api_base + "/api/access/context", timeout=15) as response:
        context = json.load(response)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_video(browser, context)
            await verify_denied(browser, context)
        finally:
            await browser.close()
    print("Video Study player, Markdown notes, comments, source switching and route access passed")


if __name__ == "__main__":
    asyncio.run(main())
