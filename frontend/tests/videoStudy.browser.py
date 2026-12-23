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
        self.block_text = SEGMENTS[0]["text"]
        self.revision = 1
        self.block_attempts = 0
        self.fail_block_once = False
        self.waiting_refresh = asyncio.Event()
        self.release_refresh = asyncio.Event()
        self.command_actions = []
        self.first_cues = [
            {"id": "sentence-1", "start": 0, "end": 9, "text": "第一段视频字幕"},
            {"id": "sentence-2", "start": 9, "end": 19, "text": "第二句字幕结尾"},
        ]
        self.first_blocks = [{"id": "paragraph", "kind": "paragraph", "cueIds": ["sentence-1", "sentence-2"]}]
        self.block_text = "".join(cue["text"] for cue in self.first_cues)
        self.split_count = 0
        self.resource_items = [{"id": identity, "title": study(identity)["title"], "duration": 23, "parent": None}
                               for identity in (FIRST, SECOND)]
        self.resource_folders = []
        self.resource_writes = []
        self.import_polls = 0

    async def attach(self, page, *, allowed=True):
        await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket("**/api/access/context/events", lambda _: None)
        page.on("pageerror", lambda error: self.pages_errors.append(str(error)))
        page.on("request", lambda request: self.legacy_requests.append(request.url)
                if re.search(r"/(?:startMainApp|mountLegacyApp|vue-route-registry|vue-runtime|mountVideoStudyDock|VueTranscriptToolHost|VueVideoResourcesPanel|DockWorkspace)[-./]", request.url)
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
                if path.removeprefix(API) in {"groups/bilibili", "imports"}:
                    return await self.mutate_resource(route, path.removeprefix(API))
                identity, _, endpoint = path.removeprefix(API).partition("/")
                assert identity == FIRST and endpoint == "my-subtitles/commands", request.url
                payload = request.post_data_json
                assert payload["revision"] == self.revision
                command = payload["command"]
                self.command_actions.append(command["action"])
                if command["action"] == "set_block_text":
                    assert command["block_id"] == "paragraph"
                    self.block_attempts += 1
                    if self.fail_block_once:
                        self.fail_block_once = False
                        return await route.fulfill(status=503, json={"detail": "字幕暂未保存，请重试"})
                    self.replace_block_text(command["block_id"], command["text"])
                elif command["action"] == "split_block":
                    self.split_first_block(command)
                elif command["action"] == "join_blocks":
                    self.join_first_blocks(command)
                elif command["action"] == "delete_markdown":
                    assert command["block_id"] == "note"
                    del self.notes[identity]
                elif command["action"] == "set_markdown":
                    assert command["block_id"] == "note"
                    self.notes[identity] = command["text"]
                else:
                    assert command["action"] == "insert_markdown"
                    assert command["before_block_id"] == "paragraph"
                    self.notes[identity] = command["text"]
                self.revision += 1
                return await route.fulfill(json=self.transcript(identity))
            assert request.method == "GET", request.url
            return await self.respond_video(route, path.removeprefix(API), params)

        async def player(route):
            if urlsplit(route.request.url).query:
                return await route.fallback()
            return await route.fulfill(body=PLAYER, content_type="application/javascript")

        await page.route(re.compile(r"^https?://[^/]+/api/"), serve)
        await page.route(re.compile(r"/DPlayer\.min(?:-[\w-]+)?\.js(?:\?.*)?$"), player)

    def resource_render(self):
        return {"items": self.resource_items, "folders": self.resource_folders}

    def replace_block_text(self, block_id, text):
        block = next(block for block in self.first_blocks if block["id"] == block_id)
        cues = [next(cue for cue in self.first_cues if cue["id"] == cue_id) for cue_id in block["cueIds"]]
        if text == "".join(cue["text"] for cue in cues):
            return
        cues[0]["text"] = text
        for cue in cues[1:]:
            cue["text"] = ""
        self.block_text = text

    def split_first_block(self, command):
        assert command["block_id"] == "paragraph"
        assert command["cue_id"] == "sentence-2"
        self.replace_block_text(command["block_id"], command["text"])
        block = next(block for block in self.first_blocks if block["id"] == "paragraph")
        split_at = block["cueIds"].index(command["cue_id"])
        tail = block["cueIds"][split_at:]
        block["cueIds"] = block["cueIds"][:split_at]
        self.split_count += 1
        self.first_blocks.insert(1, {"id": f"paragraph-split-{self.split_count}", "kind": "paragraph", "cueIds": tail})

    def join_first_blocks(self, command):
        assert command["block_id"].startswith("paragraph-split-")
        assert command["target_block_id"] == "paragraph"
        self.replace_block_text(command["block_id"], command["text"])
        source = next(block for block in self.first_blocks if block["id"] == command["block_id"])
        target = next(block for block in self.first_blocks if block["id"] == command["target_block_id"])
        target["cueIds"].extend(source["cueIds"])
        self.first_blocks.remove(source)

    async def mutate_resource(self, route, endpoint):
        payload = route.request.post_data_json
        self.resource_writes.append(payload)
        if endpoint == "imports":
            assert payload == {"url": "BV1xx411c7mD", "parent": "folder"}
            return await route.fulfill(json={"id": "resource-import-fixture"})
        action = payload["action"]
        if action == "create":
            self.resource_folders.append({"id": "folder", "name": payload["name"], "parent": payload["parent"]})
        elif action == "rename":
            assert payload["item_id"] == "folder"
            self.resource_folders[0]["name"] = payload["name"]
        elif action == "set-series":
            assert payload["item_id"] == FIRST
            self.resource_items[0]["manual_series"] = payload["name"]
        else:
            assert action == "move" and payload["item_id"] == FIRST, payload
            self.resource_items[0]["parent"] = payload["parent"]
        return await route.fulfill(json=self.resource_render())

    async def respond_video(self, route, path, params):
        if path == "groups/bilibili":
            return await route.fulfill(json=self.resource_render())
        if path == "imports/resource-import-fixture":
            self.import_polls += 1
            if self.import_polls == 1:
                return await route.fulfill(json={"status": "running", "stage": "waiting-resource"})
            return await route.fulfill(json={"status": "succeeded"})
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
        if identity == FIRST:
            blocks = [dict(block, cueIds=list(block["cueIds"])) for block in self.first_blocks]
            cues = [{"id": cue["id"], "start": cue["start"], "end": cue["end"]} for cue in self.first_cues]
            segments = [dict(cue) for cue in self.first_cues]
            if identity in self.notes:
                blocks.insert(0, {"id": "note", "kind": "markdown", "cueIds": [], "text": self.notes[identity]})
            return {"revision": self.revision, "segments": segments,
                    "document": {"cues": cues, "blocks": blocks}}
        blocks = [{"id": "paragraph", "kind": "paragraph", "cueIds": ["sentence"]}]
        cues = [{"id": "sentence", "start": 0, "end": 19}]
        if identity in self.notes:
            blocks.insert(0, {"id": "note", "kind": "markdown", "cueIds": [], "text": self.notes[identity]})
        segments = [{**SEGMENTS[0], "text": SEGMENTS[0]["text"]}]
        for index in range(32):
            start = 19 + index / 10
            cue_id = f"extra-{index}"
            cues.append({"id": cue_id, "start": start, "end": start + 0.1})
            segments.append({"start": start, "end": start + 0.1, "text": f"用于验证滚动的字幕 {index + 1}"})
            blocks.append({"id": f"paragraph-{index}", "kind": "paragraph", "cueIds": [cue_id]})
        return {"revision": 1, "segments": segments, "document": {
            "cues": cues,
            "blocks": blocks,
        }}


async def verify_video(browser, context):
    page = await browser.new_page(viewport={"width": 1280, "height": 840}, service_workers="block")
    fixture = Fixture(context)
    await fixture.attach(page)
    await page.goto(BASE + PATH + "?ui=1", wait_until="commit")
    await expect(page.get_by_role("heading", name="研读测试一")).to_be_visible(timeout=40_000)
    await expect(page.get_by_text("第一段视频字幕", exact=True)).to_be_visible(timeout=30_000)
    dock = page.locator("[data-react-workbench-dock]")
    await expect(dock).to_be_visible()
    right_edge = dock.get_by_role("separator", name="调整右侧区域大小", exact=True)
    await expect(right_edge).to_have_attribute("aria-valuenow", "420")
    await right_edge.press("ArrowLeft")
    await expect(right_edge).to_have_attribute("aria-valuenow", "440")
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

    transcript = page.locator(".transcript-tool")
    subtitle_search = transcript.get_by_role("searchbox", name="搜索字幕")
    await subtitle_search.fill("视频")
    await expect(transcript.locator("mark")).to_have_text("视频")
    await subtitle_search.fill("不存在的字幕")
    await expect(transcript.get_by_text("没有匹配的字幕")).to_be_visible()
    await expect(transcript.locator(".toolbar")).to_have_count(1)
    await expect(transcript.get_by_role("button", name="跟随播放中")).to_have_count(0)
    await subtitle_search.fill("")
    await expect(subtitle_search).to_have_value("")

    edit_button = transcript.get_by_role("button", name="编辑", exact=True)
    await expect(edit_button).to_be_visible()
    await expect(edit_button).to_have_attribute("aria-pressed", "false")
    await expect(transcript.get_by_role("button", name="在此插入 Markdown", exact=True)).to_have_count(0)
    await expect(transcript.get_by_role("button", name="在文末插入 Markdown", exact=True)).to_have_count(0)

    first_sentence = transcript.get_by_text("第一段视频字幕", exact=True)
    second_sentence = transcript.get_by_text("第二句字幕结尾", exact=True)
    await second_sentence.click()
    assert await video.evaluate("(video) => video.currentTime") == 9
    await first_sentence.click(button="right")
    await expect(transcript.get_by_role("textbox", name="编辑字幕段落")).to_have_count(0)
    await first_sentence.dblclick()
    await expect(transcript.get_by_role("textbox", name="编辑字幕段落")).to_have_count(0)

    await edit_button.click()
    await expect(transcript.get_by_role("button", name="完成编辑", exact=True)).to_have_attribute("aria-pressed", "true")
    await expect(transcript.get_by_role("button", name="在此插入 Markdown", exact=True)).to_be_visible()
    await expect(transcript.get_by_role("button", name="在文末插入 Markdown", exact=True)).to_be_visible()
    await expect(transcript.locator(".paragraph-meta .time")).to_have_count(0)

    before_edit_click = await video.evaluate("(video) => video.currentTime")
    await second_sentence.click()
    block_editor = transcript.get_by_role("textbox", name="编辑字幕段落")
    await expect(block_editor).to_be_focused()
    assert await video.evaluate("(video) => video.currentTime") == before_edit_click
    entire_block = "第一段视频字幕第二句字幕结尾"
    await expect(block_editor).to_have_value(entire_block)
    assert await block_editor.evaluate("el => el.tagName") == "TEXTAREA"
    assert await block_editor.evaluate("el => getComputedStyle(el).borderTopWidth") == "0px"
    assert await block_editor.evaluate("el => getComputedStyle(el).backgroundColor") in ("rgba(0, 0, 0, 0)", "transparent")

    boundary = len("第一段视频字幕")
    await block_editor.evaluate(f"el => {{ el.focus(); el.setSelectionRange({boundary}, {boundary}) }}")
    await block_editor.press("Enter")
    await page.wait_for_timeout(100)
    assert "split_block" not in fixture.command_actions
    await expect(transcript.locator(".subtitle-row")).to_have_count(1)
    await expect(block_editor).to_have_value("第一段视频字幕\n第二句字幕结尾")

    async with page.expect_response(lambda response: response.url.endswith("/my-subtitles/commands")
                                    and response.request.method == "POST") as split:
        await block_editor.press("Enter")
    assert (await split.value).ok
    assert fixture.command_actions[-1] == "split_block", (
        fixture.command_actions, fixture.block_text, fixture.split_count,
        await block_editor.input_value(),
        await block_editor.evaluate("el => [el.selectionStart, el.selectionEnd]"),
    )
    await expect(transcript.locator(".subtitle-row")).to_have_count(2)
    block_editor = transcript.get_by_role("textbox", name="编辑字幕段落")
    await expect(block_editor).to_be_focused()
    await expect(block_editor).to_have_value("第二句字幕结尾")
    assert [cue["start"] for cue in fixture.first_cues] == [0, 9]

    await block_editor.evaluate("el => { el.focus(); el.setSelectionRange(0, 0) }")
    async with page.expect_response(lambda response: response.url.endswith("/my-subtitles/commands")
                                    and response.request.method == "POST") as joined:
        await block_editor.press("Backspace")
    assert (await joined.value).ok
    await expect(transcript.locator(".subtitle-row")).to_have_count(1)
    block_editor = transcript.get_by_role("textbox", name="编辑字幕段落")
    await expect(block_editor).to_be_focused()
    await expect(block_editor).to_have_value(entire_block)
    assert await block_editor.evaluate("el => el.selectionStart") == len(entire_block)

    await block_editor.evaluate("el => { el.focus(); el.setSelectionRange(3, 3) }")
    await block_editor.press("Enter")
    await page.wait_for_timeout(100)
    await expect(transcript.locator(".subtitle-row")).to_have_count(1)
    soft_break_text = "第一段\n视频字幕第二句字幕结尾"
    await expect(block_editor).to_have_value(soft_break_text)
    assert fixture.split_count == 1

    await block_editor.press("Enter")
    await page.wait_for_timeout(100)
    await expect(block_editor).to_have_value(soft_break_text)
    assert fixture.split_count == 1

    soft_attempts = fixture.block_attempts
    async with page.expect_response(lambda response: response.url.endswith("/my-subtitles/commands")
                                    and response.request.method == "POST") as soft_saved:
        await page.locator(".study-player h1").click()
    assert (await soft_saved.value).ok and fixture.block_text == soft_break_text
    assert fixture.block_attempts == soft_attempts + 1
    await expect(block_editor).to_have_count(0)
    paragraph_text = transcript.locator(".subtitle-row .paragraph-text")
    assert await paragraph_text.evaluate("el => el.textContent") == soft_break_text
    assert await paragraph_text.evaluate("el => getComputedStyle(el).whiteSpace") == "pre-wrap"
    await expect(transcript.locator(".subtitle-row")).to_have_count(1)

    await paragraph_text.click()
    block_editor = transcript.get_by_role("textbox", name="编辑字幕段落")
    await expect(block_editor).to_be_focused()
    await expect(block_editor).to_have_value(soft_break_text)
    fixture.fail_block_once = True
    attempts = fixture.block_attempts
    async with page.expect_response(lambda response: response.url.endswith("/my-subtitles/commands")) as failed:
        await block_editor.fill("按段落修订的字幕")
    assert (await failed.value).status == 503
    await expect(transcript.get_by_role("alert")).to_contain_text("字幕暂未保存，请重试")
    await expect(block_editor).to_have_value("按段落修订的字幕")
    assert fixture.block_attempts == attempts + 1
    async with page.expect_response(lambda response: response.url.endswith("/my-subtitles/commands")) as saved:
        await page.locator(".study-player h1").click()
    assert (await saved.value).ok and fixture.block_text == "按段落修订的字幕"
    assert fixture.block_attempts == attempts + 2
    await expect(block_editor).to_have_count(0)
    await expect(transcript.get_by_text("按段落修订的字幕", exact=True)).to_be_visible()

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

    await transcript.get_by_role("button", name="完成编辑", exact=True).click()
    await expect(edit_button).to_have_attribute("aria-pressed", "false")
    await expect(transcript.get_by_role("button", name="在此插入 Markdown", exact=True)).to_have_count(0)
    note = transcript.locator(".markdown-cell").get_by_text("study fixture note", exact=True)
    await note.dblclick()
    await expect(transcript.get_by_role("button", name="删除", exact=True)).to_have_count(0)

    await edit_button.click()
    await expect(transcript.get_by_role("button", name="完成编辑", exact=True)).to_have_attribute("aria-pressed", "true")
    await note.dblclick()
    await transcript.get_by_role("button", name="删除", exact=True).click()
    dialog = page.get_by_role("dialog", name="删除 Markdown", exact=True)
    await expect(dialog).to_be_visible()
    await dialog.get_by_role("button", name="取消", exact=True).click()
    assert FIRST in fixture.notes
    await transcript.get_by_role("button", name="删除", exact=True).click()
    await dialog.get_by_role("button", name="确定", exact=True).click()
    await expect(note).to_have_count(0)
    assert FIRST not in fixture.notes
    await transcript.get_by_role("button", name="完成编辑", exact=True).click()
    await expect(edit_button).to_have_attribute("aria-pressed", "false")

    await page.get_by_role("button", name="评论", exact=True).click()
    await expect(page.get_by_text("测试观众")).to_be_visible()
    await page.get_by_role("button", name="00:12", exact=True).click()
    assert await video.evaluate("(video) => video.currentTime") == 12
    await page.get_by_role("button", name="查看 1 条回复").click()
    await expect(page.get_by_text("测试回复：")).to_be_visible()

    await page.get_by_label("视频清晰度").select_option("80")
    await expect(video).to_have_attribute("data-fixture-src", f"/fixture/{FIRST}/online-80.mp4")
    assert await video.evaluate("(video) => video.currentTime") == 12
    await expect(page.get_by_role("button", name="重新连接", exact=True)).to_have_count(0)
    await page.get_by_text("播放", exact=True).hover()
    await page.get_by_text("重新连接 B 站", exact=True).click()
    await asyncio.wait_for(fixture.waiting_refresh.wait(), timeout=5)
    await page.get_by_label("来源", exact=True).select_option("local")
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
    await expect(transcript.get_by_text("第一段视频字幕", exact=True)).to_be_visible()
    await expect(transcript.get_by_text("按段落修订的字幕", exact=True)).to_have_count(0)
    await expect(transcript.locator(".subtitle-row")).to_have_count(33)
    await page.wait_for_function("""() => {
        const rows = document.querySelector('.transcript-tool .rows');
        const tail = parseFloat(getComputedStyle(rows, '::after').height);
        return rows.scrollHeight > rows.clientHeight && Math.abs(tail - rows.clientHeight * .2) < 1;
    }""")

    await subtitle_search.evaluate("(input) => input.dataset.fixtureIdentity = 'moved'")
    subtitle_tool = dock.get_by_role("navigation", name="右侧工具栏").get_by_role("button", name="字幕", exact=True)
    await subtitle_tool.click(button="right")
    await page.get_by_role("menuitem", name="移动", exact=True).hover()
    await page.get_by_role("menu", name="移动到", exact=True).get_by_role("menuitem", name="底部").click()
    await expect(dock.locator('[data-side="bottom"] [data-dock-tool="subtitles"]').get_by_role("searchbox")).to_have_attribute("data-fixture-identity", "moved")
    assert await page.evaluate("JSON.parse(localStorage.getItem('codeyun.video-study.dock:17')).regions.bottom.tools.includes('subtitles')")

    await page.set_viewport_size({"width": 390, "height": 840})
    mobile = dock.locator('[data-mobile-tool="subtitles"]')
    await mobile.click()
    await expect(mobile).to_have_attribute("aria-expanded", "true")
    await expect(subtitle_search).to_be_visible()
    await expect(subtitle_search).to_have_attribute("data-fixture-identity", "moved")
    await dock.get_by_role("button", name="关闭工具", exact=True).click()
    await expect(mobile).to_be_focused()
    await expect(subtitle_search).to_be_hidden()
    assert not fixture.legacy_requests, fixture.legacy_requests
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


async def verify_resources(browser, context):
    page = await browser.new_page(viewport={"width": 1280, "height": 840}, service_workers="block")
    fixture = Fixture(context)
    fixture.resource_items.extend({"id": f"fixture-{index:02d}", "title": f"列表视频 {index:02d}", "duration": 80, "parent": None}
                                  for index in range(28))
    await fixture.attach(page)
    await page.goto(BASE + PATH + "?ui=1", wait_until="commit")
    tree = page.get_by_role("tree", name="B 站视频", exact=True)
    panel = page.locator('[data-dock-tool="resources"]')
    first_video = tree.get_by_role("treeitem").filter(has_text="研读测试一")
    await expect(first_video).to_be_visible(timeout=40_000)
    await first_video.click(button="right")
    await page.get_by_role("menuitem", name="自订系列…", exact=True).click()
    series = page.get_by_role("dialog", name="自订系列", exact=True)
    series_name = series.get_by_role("textbox")
    await expect(series_name).to_be_focused()
    await series_name.fill("字" * 121)
    await series_name.press("Enter")
    await expect(series.get_by_role("alert")).to_contain_text("系列名称过长")
    assert not fixture.resource_writes
    await series_name.fill("测试系列")
    async with page.expect_response(lambda response: response.url.endswith("/groups/bilibili") and response.request.method == "POST") as saved:
        await series_name.press("Enter")
    assert (await saved.value).ok
    await expect(series).to_be_hidden()
    assert fixture.resource_items[0]["manual_series"] == "测试系列"

    rows = panel.locator(".resource-list")
    await expect(rows).to_be_visible()
    await page.wait_for_function("""() => {
        const rows = document.querySelector('[data-dock-tool=resources] .resource-list');
        const tail = parseFloat(getComputedStyle(rows, '::after').height);
        return rows.scrollHeight > rows.clientHeight && Math.abs(tail - rows.clientHeight * .2) < 1;
    }""")
    await rows.evaluate("(node) => { node.scrollTop = node.scrollHeight }")
    bounds = await rows.bounding_box()
    await page.mouse.click(bounds["x"] + 18, bounds["y"] + bounds["height"] - 8, button="right")
    await page.get_by_role("menuitem", name="新建目录", exact=True).click()
    draft = panel.get_by_role("textbox", name="新建目录名称", exact=True)
    await expect(draft).to_be_focused()
    await draft.fill("测试目录")
    await draft.press("Enter")
    folder = tree.get_by_role("treeitem").filter(has_text="测试目录")
    await expect(folder).to_have_count(1)
    await folder.get_by_text("测试目录", exact=True).dblclick()
    rename = page.get_by_role("dialog", name="重命名", exact=True).get_by_role("textbox")
    await expect(rename).to_have_value("测试目录")
    await rename.fill("研读整理目录")
    await rename.press("Enter")
    folder = tree.get_by_role("treeitem").filter(has_text="研读整理目录")
    await expect(folder).to_have_count(1)

    await folder.click(button="right")
    await page.get_by_role("menuitem", name="排序", exact=True).press("ArrowRight")
    await page.get_by_role("menuitemradio", name="降序", exact=True).click()
    assert "desc" in await page.evaluate("localStorage.getItem('codeyun.resource-order:video-study:bilibili:17')")
    await folder.click(button="right")
    await page.get_by_role("menuitem", name="分组视图", exact=True).hover()
    await page.get_by_role("menuitemradio", name="按系列", exact=True).click()
    assert "series" in await page.evaluate("localStorage.getItem('codeyun.resource-grouping:video-study:bilibili:17')")

    await folder.click()
    await page.get_by_role("button", name="新视频", exact=True).click()
    add = page.get_by_role("dialog", name="新视频", exact=True)
    await add.get_by_role("textbox").fill("BV1xx411c7mD")
    await add.get_by_role("button", name="导入", exact=True).click()
    await expect(panel.get_by_role("status")).to_have_text("正在等待导入…")
    assert await page.evaluate("localStorage.getItem('codeyun.video-study.import:17')") == "resource-import-fixture"
    await expect(panel.get_by_role("status")).to_have_count(0)
    assert fixture.import_polls == 2
    assert await page.evaluate("localStorage.getItem('codeyun.video-study.import:17')") is None

    await folder.press("Control+f")
    search = panel.get_by_role("searchbox", name="搜索视频资源")
    await expect(search).to_be_focused()
    await search.fill("研读")
    await expect(tree.locator("mark")).to_have_count(3)
    async with page.expect_response(lambda response: response.url.endswith("/groups/bilibili") and response.request.method == "POST") as moved:
        await first_video.drag_to(folder)
    assert (await moved.value).ok and fixture.resource_items[0]["parent"] == "folder"
    await expect(first_video).to_be_visible()
    assert not fixture.legacy_requests and not fixture.pages_errors, (fixture.legacy_requests, fixture.pages_errors)
    await page.close()


async def main():
    api_base = os.environ.get("CODEYUN_BROWSER_TEST_API_BASE", BASE).rstrip("/")
    with urlopen(api_base + "/api/access/context", timeout=15) as response:
        context = json.load(response)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_video(browser, context)
            await verify_resources(browser, context)
            await verify_denied(browser, context)
        finally:
            await browser.close()
    print("Video Study dock, resources, grouping, imports, drag and drop, subtitles, Markdown, comments, mobile and access passed")


if __name__ == "__main__":
    asyncio.run(main())
