"""Exercise the embedded Bilibili panel frame-save bridge with an isolated host page."""

import asyncio
import base64
import io
import json
import re
import sys
from urllib.parse import urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
VIDEO = "BV17C4P6CE5f"
TOKEN = "bilibili-panel-fixture"
JPEG = "data:image/jpeg;base64," + base64.b64encode(
    (lambda buffer: (Image.new("RGB", (8, 6), (40, 120, 200)).save(buffer, "JPEG"), buffer.getvalue())[1])(io.BytesIO())
).decode()


def host_page():
    return f'''<!doctype html><meta charset="utf-8">
<style>html,body{{margin:0;width:100%;height:100%}} #panel{{width:100%;height:100%;border:0}}</style>
<script>localStorage.setItem('token', {json.dumps(TOKEN)})</script>
<iframe id="panel"></iframe>
<script>
const CHANNEL = 'codeyun.bilibili.panel', VERSION = 1, VIDEO = {json.dumps(VIDEO)}
const iframe = document.getElementById('panel')
window.__jpeg = {json.dumps(JPEG)}
iframe.src = '/bilibili-panel/?video=' + VIDEO + '&hostOrigin=' + encodeURIComponent(location.origin)
function post(message) {{
  iframe.contentWindow.postMessage({{ channel: CHANNEL, version: VERSION, ...message }}, location.origin)
}}
window.addEventListener('message', event => {{
  if (event.source !== iframe.contentWindow) return
  const message = event.data
  if (!message || message.channel !== CHANNEL || message.version !== VERSION) return
  if (message.type === 'ready' || message.type === 'request-state') {{
    post({{ type: 'state', videoId: VIDEO, time: 5.25, paused: true }})
  }} else if (message.type === 'seek') {{
    window.__lastSeek = message.time
  }} else if (message.type === 'capture-frame') {{
    window.__captureRequests = (window.__captureRequests || 0) + 1
    if (window.__captureMode === 'error') {{
      post({{ type: 'frame-error', requestId: message.requestId, message: '当前视频来源不允许截取画面' }})
    }} else {{
      post({{ type: 'frame', requestId: message.requestId, time: 5.5, image: window.__jpeg }})
    }}
  }}
}})
</script>'''


class PanelFixture:
    def __init__(self):
        self.items = []
        self.creates = []
        self.calls = []

    async def attach(self, page):
        async def host(route):
            await route.fulfill(body=host_page(), content_type="text/html; charset=utf-8")

        async def image(route):
            raw = base64.b64decode(JPEG.split(",", 1)[1])
            await route.fulfill(body=raw, content_type="image/jpeg")

        async def api(route):
            request = route.request
            path = urlsplit(request.url).path
            self.calls.append((request.method, path))
            assert request.headers.get("authorization") == "Bearer " + TOKEN
            if path == f"/api/video-study/{VIDEO}":
                return await route.fulfill(json={
                    "id": VIDEO, "title": "面板截帧测试", "duration": 30, "media_url": "",
                    "source_url": f"https://www.bilibili.com/video/{VIDEO}/",
                    "subtitle_source": "ocr-reviewed", "subtitle_status": "ready", "subtitle_stage": "complete",
                    "segments": [{"start": 0, "end": 19, "text": "第一段视频字幕"}],
                })
            if path == f"/api/video-study/{VIDEO}/my-subtitles":
                return await route.fulfill(json={
                    "revision": 1,
                    "segments": [{"start": 0, "end": 19, "text": "第一段视频字幕"}],
                    "document": {
                        "cues": [{"id": "sentence", "start": 0, "end": 19}],
                        "blocks": [{"id": "paragraph", "kind": "paragraph", "cueIds": ["sentence"]}],
                    },
                })
            if path == f"/api/video-study/{VIDEO}/keyframes":
                if request.method == "GET":
                    return await route.fulfill(json={"items": self.items})
                payload = request.post_data_json
                assert payload["action"] == "create", payload
                assert payload["time"] == 5.5
                assert payload["image"] == JPEG
                self.creates.append(payload)
                self.items.append({
                    "id": "frame-1", "time": payload["time"], "note": "", "subtitle": "第一段视频字幕",
                    "sentence_start": 0, "image_url": "/frame-fixture.jpg",
                })
                return await route.fulfill(json={"items": self.items})
            return await route.fulfill(status=404, json={"detail": "unexpected panel fixture request"})

        await page.route(re.compile(r"^https?://[^/]+/bilibili-panel-fixture(?:\?.*)?$"), host)
        await page.route(re.compile(r"^https?://[^/]+/frame-fixture\.jpg$"), image)
        await page.route(re.compile(r"^https?://[^/]+/api/video-study/"), api)


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 480, "height": 760}, service_workers="block")
            fixture = PanelFixture()
            await fixture.attach(page)
            await page.goto(BASE + "/bilibili-panel-fixture", wait_until="commit")
            panel = page.frame_locator("#panel")
            transcript = panel.locator(".transcript-tool")
            await expect(transcript.get_by_text("第一段视频字幕", exact=True)).to_be_visible(timeout=30_000)

            save = transcript.locator("button.frame-save")
            await expect(save).to_have_text("保存帧")
            async with page.expect_response(lambda response: response.url.endswith(f"/video-study/{VIDEO}/keyframes")
                                            and response.request.method == "POST") as saved:
                await save.click()
            assert (await saved.value).ok
            assert len(fixture.creates) == 1
            await expect(transcript.get_by_role("button", name="已保存", exact=True)).to_be_visible()
            frame = transcript.locator(".frame-image")
            await expect(frame).to_have_count(1)
            await expect(frame.locator("img")).to_have_attribute("src", "/frame-fixture.jpg")
            assert await page.evaluate("window.__captureRequests") == 1

            await expect(save).to_have_text("保存帧", timeout=5_000)
            await page.evaluate("window.__captureMode = 'error'")
            await save.click()
            await expect(transcript.get_by_role("alert")).to_contain_text("当前视频来源不允许截取画面")
            assert len(fixture.creates) == 1
            await expect(save).to_be_enabled()
            await page.close()
        finally:
            await browser.close()
    print("Bilibili panel frame capture, transcript association and error feedback passed")


if __name__ == "__main__":
    asyncio.run(main())
