"""Exercise paper discovery using intercepted APIs and an isolated browser context."""

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PAPERS = "/paper-research/papers"
DISCOVERY = "/api/paper-research/discovery"
TOKEN = "paper-discovery-fixture-only"
SOURCE_SESSION = "aabab87b-da01-4ec1-90ee-3fa6dc52dc51"
HISTORY_SESSION = "historical/reading"
VUE = re.compile(r"/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]")
TOOLS = re.compile(r"/(?:mountPaperReading|PaperHtml|PaperChat|PaperSessionPicker)[-./]")
CHAT_HOST = re.compile(r"/mountPaperReading[-./]")


def sample_pdf():
    stream = b"0 0 0 rg 0 0 40 40 re f"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 80 80] /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    table = b"0000000000 65535 f \n" + b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return pdf + b"xref\n0 5\n" + table + f"trailer\n<< /Root 1 0 R /Size 5 >>\nstartxref\n{len(pdf)}\n%%EOF".encode()


async def wait_for_pdf_canvas(page):
    await page.wait_for_function("""() => {
        const canvas = document.querySelector('.paper-pdf canvas');
        return canvas?.getContext('2d')?.getImageData(5, canvas.height - 5, 1, 1).data[3] === 255;
    }""")


async def select_text(locator):
    await locator.evaluate("""element => {
        const range = document.createRange();
        range.selectNodeContents(element);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        element.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
    }""")


async def main():
    api_base = os.environ.get("CODEYUN_BROWSER_TEST_API_BASE", BASE).rstrip("/")
    with urlopen(api_base + "/api/access/context", timeout=15) as response:
        access = json.load(response)

    async def intercept(page, *, allowed=True, chat_allowed=False, edit_faq=False, article_tools=False, retry_image=False,
                        article_nav=False, picker_tools=False, panel_samples=False, chat_backends_empty=False,
                        directory_locked=False, composer_settings=None, model_picker=False):
        calls, loaded_readers = [], []
        mine = True
        entries = []
        article_entries = [{"id": "body-explanation", "version": "e1", "question": "概念解读", "answer": "图和**正文**可以一起阅读。",
            "evidence": "引言", "in_faq": False, "anchors": [{"block": "body", "excerpt": "论文合成正文"}],
            "source": {"ai": "claude-code", "session": SOURCE_SESSION, "message_id": "a1", "question_message_id": "q1"}}]
        await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket(re.compile(r"/api/(?:access/context/events|lingnet/)"), lambda _: None)
        page.on("request", lambda request: loaded_readers.append(request.url)
                if re.search(r"/(?:mountPaperReading|PaperReadingWorkspace|PaperArticle|PaperWorkbench|RefPaper)[-./]", request.url) else None)

        async def serve(route):
            nonlocal mine
            url = urlsplit(route.request.url)
            path = url.path
            if path == "/api/access/context":
                subject = {**access["subject"], "kind": "user", "user_id": 17, "is_authenticated": True, "is_superuser": chat_allowed}
                flat = dict(access["flat_items"])
                key = "paper-research.papers"
                flat[key] = {**flat[key], "effective_value": allowed, "visible": allowed}
                return await route.fulfill(json={**access, "subject": subject, "flat_items": flat})
            if path == "/api/access/context/revision":
                return await route.fulfill(json={"revision": access["navigation_revision"], "user_id": 17})
            if path == "/api/auth/me":
                return await route.fulfill(json={"id": 17, "username": "papers-fixture", "is_superuser": chat_allowed})
            if path == "/api/auth/me/navigation-preferences":
                return await route.fulfill(json={})
            if chat_allowed and path == "/api/lingnet/admin/chat":
                if chat_backends_empty:
                    return await route.fulfill(json=[])
                primary = {"id": "claude-code", "label": "测试助手", "available": True,
                    "cwd": "C:/fixture/paper", "permission_modes": {"default": "默认"}, "default_mode": "default",
                    "models": [], "default_model": "", "cwd_fixed": directory_locked}
                if composer_settings is not None:
                    primary.update(permission_modes={"default": "默认", "plan": "计划", "bypassPermissions": "无需审批"},
                        models=[{"id": "fixture-model", "label": "测", "efforts": [], "default_effort": ""}],
                        default_model="fixture-model")
                if model_picker:
                    primary["models"] = [
                        {"id": "fixture-model", "label": "样例模型", "efforts": ["low", "high"], "default_effort": "low"},
                        {"id": "fixture-alt", "label": "备用模型", "efforts": ["high"], "default_effort": "high"},
                    ]
                extra = [{**primary, "id": "codex", "label": "Codex"},
                         {**primary, "id": "dsh", "label": "DeepSeek", "available": False}] if picker_tools else []
                return await route.fulfill(json=[primary, *extra])
            if chat_allowed and path == "/api/lingnet/admin/sessions":
                session = {"id": SOURCE_SESSION, "name": "阅读问答", "cwd": "C:/fixture/paper", "ai": "claude-code", "group": "web",
                    "status": "idle", "updated_at": 1767225600000, "run_id": None, "pid": None, "control": False}
                return await route.fulfill(json={"web": [session] if article_tools else [], "terminal": []})
            if chat_allowed and path == "/api/lingnet/admin/sessions/history":
                items = [{"id": HISTORY_SESSION, "name": "既往论文讨论", "cwd": "C:/fixture/paper", "ai": "codex",
                          "group": "web", "status": "closed", "unread": 2, "updated_at": 1767225599000,
                          "run_id": None, "pid": None, "control": False}] if picker_tools else []
                return await route.fulfill(json={"items": items, "has_more": False})
            if picker_tools and unquote(path).endswith(f"/chat/codex/sessions/{HISTORY_SESSION}/messages"):
                return await route.fulfill(json={"start": 0, "total": 0, "items": []})
            if composer_settings is not None:
                run = {"ai": "claude-code", "run_id": "paper-composer", "session_id": SOURCE_SESSION, "done": False,
                    "permission_mode": "default", "pending_permissions": [], "event_count": 0}
                if path.endswith("/chat/claude-code/runs"):
                    return await route.fulfill(json=[] if model_picker else [run])
                if path.endswith(f"/chat/claude-code/sessions/{SOURCE_SESSION}/messages"):
                    return await route.fulfill(json={"start": 0, "total": 0, "items": [], "active_run": None if model_picker else run})
                if path.endswith(f"/chat/claude-code/sessions/{SOURCE_SESSION}/settings"):
                    assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                    if route.request.method == "PUT":
                        composer_settings.append(route.request.post_data_json)
                    initial = {"permission_mode": "default"}
                    if model_picker:
                        initial["model"] = "fixture-model"
                    return await route.fulfill(json={"settings": composer_settings[-1] if composer_settings else initial})
                if path.endswith("/chat/claude-code/channels"):
                    channels = [
                        {"resource": "", "label": "组合供应", "account": False, "combination": True,
                         "families": [{"family": "样例系列", "models": ["fixture-model", "fixture-alt"]}]},
                        {"resource": "fixture-supplier", "label": "样例供应", "account": False,
                         "families": [{"family": "模型", "models": ["fixture-model", "fixture-alt"]}]},
                    ] if model_picker else []
                    return await route.fulfill(json={"channels": channels, "auto": {}, "default_model": "fixture-model"})
                if model_picker and path.endswith("/chat/claude-code/combination"):
                    if route.request.method == "PUT":
                        return await route.fulfill(status=403, json={"detail": "当前账号不可切换组合供应"})
                    return await route.fulfill(json={"model": "fixture-model", "active": "", "pending": "", "candidates": [
                        {"resource": "fixture-supplier", "label": "样例供应", "active": False, "pending": False,
                         "compatible": True, "state": "available", "observed_at": 0, "reason": ""}]})
                if model_picker and path.endswith("/combos/channels/fixture-supplier/quota"):
                    return await route.fulfill(json={"resource": "fixture-supplier", "provider": "deepseek", "label": "样例供应",
                        "data": {"balances": [{"currency": "CNY", "total_balance": "18.25"}], "total_window": {
                            "window_start": "2026-01-01T00:00:00Z", "window_end": "2026-01-03T00:00:00Z",
                            "points": [{"at": "2026-01-01T00:00:00Z", "value": 20}, {"at": "2026-01-02T00:00:00Z", "value": 18.25}],
                        }}})
                if path.endswith("/chat/claude-code/model-preferences"):
                    return await route.fulfill(json={"resource": None, "resources": {}})
                if path.endswith(f"/outbox/claude-code/{SOURCE_SESSION}"):
                    return await route.fulfill(json={"items": [], "paused": False})
            if article_tools and path.endswith(f"/chat/claude-code/sessions/{SOURCE_SESSION}/messages"):
                items = [
                    {"kind": "user", "text": "> 论文合成正文\n> —— 引言\n\n这一段讲了什么？", "mid": "q1", "ts": 1767225600},
                    {"kind": "text", "text": "这是**引用回答**。", "mid": "a1", "ts": 1767225601},
                ]
                if panel_samples:
                    items.insert(1, {"kind": "tool", "id": "read-fixture", "name": "Read", "input": {"file_path": "fixture.txt"}})
                    items.insert(2, {"kind": "tool_result", "tool_use_id": "read-fixture", "content": "样例输出", "is_error": False})
                return await route.fulfill(json={"start": 0, "total": len(items), "items": items})
            if not path.startswith((DISCOVERY, "/api" + PAPERS)):
                return await route.fulfill(status=404, json={})

            calls.append((route.request.method, path, url.query))
            if not allowed:
                return await route.fulfill(status=403, json={})
            assert route.request.headers.get("authorization") == "Bearer " + TOKEN
            if path == DISCOVERY:
                group = parse_qs(url.query)["group"][0]
                row = dict(id="sample", title="Sample English", title_zh="回归测试论文", topic="测试主题",
                           collection="fixture", collection_name="测试合集", mine=mine, href=PAPERS + "/sample",
                           cited_by=[{"id": "related", "title": "引用来源测试"}],
                           meta={"authors": ["Fixture Author"], "published": "2026-01", "venue": {"name": "ACL"}})
                return await route.fulfill(json={"items": [row] if mine == (group == "mine") else [],
                                                 "counts": {"mine": int(mine), "references": int(not mine)}})
            if path == DISCOVERY + "/sample/membership":
                assert route.request.method == "PUT"
                mine = route.request.post_data_json["mine"]
                return await route.fulfill(json={"mine": mine})
            if path == "/api" + PAPERS + "/sample":
                meta = {"arxiv": "2601.00001", "version": 2, "published": "2026-01-01", "updated": "2026-01-03",
                    "authors": ["Fixture Author"], "people": {"authors": {"Fixture Author": {"zh": "示例作者", "id": "fixture-author"}},
                    "affiliations": {"Fixture University": "示例大学"}}, "venue": {"name": "ACL", "source": "fixture"},
                    "metrics": {"citations": 20, "checked": "2026-01-04"}} if article_nav else None
                return await route.fulfill(json={"id": "sample", "has_pdf": True, "has_html": True, "meta": meta,
                                                 "collection": {"id": "fixture", "name": "测试合集"}})
            if path == "/api" + PAPERS + "/pdf-sample":
                return await route.fulfill(json={"id": "pdf-sample", "has_pdf": True, "has_html": False,
                    "meta": {"arxiv": "2601.00001", "title": "PDF 版示例论文", "version": 2, "published": "2026-01-01",
                             "updated": "2026-01-03", "authors": ["Fixture Author"],
                             "people": {"authors": {"Fixture Author": {"zh": "示例作者", "id": "fixture-author"}}},
                             "venue": {"name": "ACL", "source": "fixture"}, "metrics": {"citations": 20, "checked": "2026-01-04"}},
                    "collection": {"id": "fixture", "name": "测试合集"}})
            if path == "/api" + PAPERS + "/pdf-sample/pdf":
                return await route.fulfill(body=sample_pdf(), content_type="application/pdf")
            if path == "/api" + PAPERS + "/pdf-sample/zh":
                return await route.fulfill(json={"pages": [{"blocks": [{"b": [4, 4, 36, 8], "en": "Test", "zh": "PDF 中文对照内容"}]}]})
            if path == "/api" + PAPERS + "/sample/html":
                blocks = [
                    {"id": "intro", "t": "h", "level": 2, "en": "Introduction", "zh": "引言"},
                    {"id": "body", "t": "p", "en": "Fixture body", "zh": "论文合成正文"},
                ]
                if article_tools:
                    blocks.append({"id": "figure", "t": "fig", "tag": "图 1", "en": "Test figure", "zh": "合成示意图",
                        "imgs": ["figure.svg"], "ocr": {"figure.svg": {"v": 2, "r": 0.5, "lines": [
                            {"b": [0.12, 0.25, 0.45, 0.20], "lh": 0.12, "zh": "图内译文", "bg": "#f1f5f9"}]}}})
                if article_nav:
                    blocks.insert(0, {"id": "paper-title", "t": "title", "en": "Example paper", "zh": "示例论文"})
                    blocks[2]["zh"] += '，<a href="#conclusion">跳到结论</a>，参考 <a href="#bib-fixture">[2]</a>。'
                    for section in ("正文", "附录"):
                        if section == "附录":
                            blocks.append({"id": "conclusion", "t": "h", "level": 2, "en": "Conclusion", "zh": "结论"})
                        blocks.extend({"id": f"{section}-{i}", "t": "p", "en": f"{section} paragraph {i + 1}.",
                            "zh": f"{section}第 {i + 1} 段。" + "这里用来核对章节与高亮在阅读滚动条上的位置。" * 5}
                            for i in range(20))
                    blocks.extend([{"id": "bib", "t": "h", "level": 2, "en": "References", "zh": "参考文献"},
                                   {"id": "bib-fixture", "t": "ref", "en": "Fixture reference"}])
                    return await route.fulfill(json={"blocks": blocks, "affiliations": ["Fixture University"], "author_groups": ["研究组"]})
                return await route.fulfill(json={"blocks": blocks})
            if article_nav and path.endswith("/sample/highlights"):
                return await route.fulfill(json={"editable": True, "items": [{"id": "nav-highlight", "block": "附录-3", "lang": "zh",
                    "text": "附录第 4 段", "n": 0, "note": "滚动条高亮测试", "created_at": 1767225600}]})
            if article_nav and path.endswith("/sample/highlights/nav-highlight") and route.request.method == "PUT":
                assert route.request.post_data_json["note"] == "切页前最后一笔笔记"
                return await route.fulfill(json={"ok": True})
            if article_tools and path.endswith("/html/assets/figure.svg"):
                if retry_image and sum(url.endswith("/html/assets/figure.svg") for _, url, _ in calls) == 1:
                    return await route.fulfill(status=404, json={"detail": "图片暂时不可用"})
                return await route.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="260" height="130">'
                    '<rect width="260" height="130" fill="#f1f5f9"/><text x="31" y="52" font-size="16">Labels</text>'
                    '<rect width="65" height="24" x="31" y="78" fill="#60a5fa"/><rect width="110" height="24" x="113" y="78" fill="#34d399"/></svg>')
            if article_tools and path.endswith("/sample/faq"):
                return await route.fulfill(json={"items": article_entries, "editable": True})
            if article_tools and path.endswith("/sample/faq/body-explanation") and route.request.method == "PUT":
                payload = route.request.post_data_json
                assert payload["base_version"] == article_entries[0]["version"]
                article_entries[0] = {**article_entries[0], **payload, "version": "e3" if payload["in_faq"] else "e2"}
                return await route.fulfill(json=article_entries[0])
            if article_tools and path.endswith("/sample/attachments/body-explanation/body"):
                assert route.request.method == "DELETE" and parse_qs(url.query)["base_version"] == ["e3"]
                article_entries[0]["anchors"] = []
                return await route.fulfill(json=article_entries[0])
            if path.endswith("/pdf-sample/faq") and os.environ.get("PAPER_TOOLS_CAPTURE"):
                return await route.fulfill(json={"items": [{"id": "faq-1", "question": "论文为什么采用双栏？",
                    "answer": "原文和**译文**可以逐段核对。", "evidence": "引言", "source": {}, "in_faq": True}], "editable": False})
            if edit_faq and "/pdf-sample/faq" in path:
                method = route.request.method
                if method == "GET":
                    return await route.fulfill(json={"items": entries, "editable": True})
                if method == "DELETE":
                    assert parse_qs(url.query)["base_version"] == ["v2"]
                    entries.clear()
                    return await route.fulfill(json={"ok": True})
                payload = route.request.post_data_json
                if method == "PUT":
                    assert payload["base_version"] == "v1"
                else:
                    assert payload.get("base_version") is None
                entry = {**payload, "id": "fixture-entry", "version": "v2" if method == "PUT" else "v1"}
                entries[:] = [entry]
                return await route.fulfill(json=entry)
            if chat_allowed and path.endswith("/pdf-sample/faq"):
                return await route.fulfill(json={"items": [{"id": "source-faq", "question": "带来源的问答",
                    "answer": "示例回答", "evidence": "", "source": {"ai": "claude-code", "session": SOURCE_SESSION},
                    "in_faq": True}], "editable": False})
            if any(path.endswith("/" + kind) for kind in ("faq", "highlights")):
                return await route.fulfill(json={"items": [], "editable": False})
            if path.endswith("/analysis"):
                generated = route.request.method == "POST"
                if generated and sum(method == "POST" and url.endswith("/analysis") for method, url, _ in calls) == 1:
                    return await route.fulfill(status=409, json={"detail": "分析暂时不可用"})
                return await route.fulfill(json={"available": True, "basis": ["论文原文"], "template": {"groups": [
                    {"id": "problem", "title": "问题与方法", "questions": ["problem"]}]}, "questions": [{"id": "problem",
                    "number": 1, "question": "论文解决什么问题？", "evidence": ["引言"],
                    "answer": "这是重新生成的回答。" if generated else "支持**原文与译文**对照阅读。"}]})
            if path.endswith("/chat/workdir"):
                if chat_allowed:
                    return await route.fulfill(json={"cwd": "C:/fixture/paper"})
                return await route.fulfill(status=403, json={"detail": "需要管理员权限"})
            if path == "/api" + PAPERS + "/sample/refs":
                return await route.fulfill(json={"bib-fixture": {"n": 2, "title": "Fixture reference",
                    "title_zh": "参考文献测试（Fixture reference）", "pdf": "fixture.pdf"}})
            if path == "/api" + PAPERS + "/sample/refs/2.pdf":
                return await route.fulfill(body=sample_pdf(), content_type="application/pdf")
            return await route.fulfill(status=404, json={})

        await page.route(re.compile(r"^https?://[^/]+/api/"), serve)
        return calls, loaded_readers

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            if phase := os.environ.get("PAPER_QUEUED_COMMENTS_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-queued-comments"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 820}, has_touch=width == 390, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[], model_picker=True)
                    base = f"/outbox/claude-code/{SOURCE_SESSION}"
                    comments = [{"id": "fixture", "remark": "先核对来源", "tag": "待办", "created_at": 1}]
                    row = {"id": "q1", "ai": "claude-code", "session_id": SOURCE_SESSION, "channel": "chat",
                           "kind": "message", "state": "pending", "control": {}, "attachments": [], "text": "检查任务",
                           "error": "", "steer": False, "created_at": 1, "updated_at": 1, "sent_at": 0}
                    writes = []
                    deny = phase != "before"

                    async def outbox(route):
                        nonlocal deny
                        method = route.request.method
                        path = urlsplit(route.request.url).path
                        assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                        if method == "GET":
                            await route.fulfill(json={"items": [{**row, "comments": comments}], "paused": True})
                        elif method == "POST":
                            values = route.request.post_data_json
                            writes.append((method, values))
                            if deny:
                                deny = False
                                await route.fulfill(status=403, json={"detail": "评论权限已撤销"})
                                return
                            record = {"id": "added", **values, "created_at": 2}
                            comments.append(record)
                            await route.fulfill(json=record)
                        elif method == "PUT":
                            values = route.request.post_data_json
                            writes.append((method, values))
                            next(item for item in comments if item["id"] == path.rsplit("/", 1)[-1]).update(values)
                            await route.fulfill(json={"ok": True})
                        else:
                            writes.append((method, path.rsplit("/", 1)[-1]))
                            comments[:] = [item for item in comments if item["id"] != path.rsplit("/", 1)[-1]]
                            await route.fulfill(json={"ok": True})

                    await page.route(re.compile(base + r"(?:/q1/comments(?:/[^/?]+)?)?(?:\?|$)"), outbox)
                    async def feedback_tags(route):
                        await route.fulfill(json=["评论", "待办", "核对"])

                    await page.route(re.compile(r"/feedback/tags(?:\?|$)"), feedback_tags)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    entry = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(entry).to_be_visible(timeout=30000)
                    if await entry.get_attribute("aria-pressed") != "true":
                        await entry.click()
                    if width == 1440:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(10):
                            await resize.press("ArrowLeft")
                    queue = page.locator(".session-queue")
                    await queue.get_by_role("button", name="评1", exact=True).click()
                    panel = page.get_by_role("tooltip").filter(has=page.get_by_placeholder(re.compile("^评论")))
                    text = panel.get_by_placeholder(re.compile("^评论"))
                    await expect(text).to_be_visible()
                    await page.evaluate("document.fonts.ready")
                    await panel.screenshot(path=folder / f"{phase}-{width}.png", animations="disabled")
                    if phase == "before":
                        await page.close()
                        continue
                    await text.fill("比较不同版本")
                    await text.press("Control+Enter")
                    await expect(panel.get_by_role("alert")).to_have_text("评论权限已撤销")
                    await expect(text).to_have_value("比较不同版本")
                    tag = panel.get_by_role("combobox", name="标签")
                    await tag.fill("待办，核")
                    await expect(panel.get_by_role("option", name="待办，核对", exact=True)).to_be_visible()
                    await tag.press("ArrowDown")
                    await tag.press("Enter")
                    await expect(tag).to_have_value("待办，核对")
                    await text.press("Control+Enter")
                    await expect(panel.get_by_title("比较不同版本", exact=True)).to_be_visible()
                    await panel.get_by_title("先核对来源", exact=True).click()
                    await expect(text).to_have_value("先核对来源")
                    await text.fill("先核对主文来源")
                    await panel.get_by_role("button", name="保存", exact=True).click()
                    await expect(panel.get_by_title("先核对主文来源", exact=True)).to_be_visible()
                    updated = panel.get_by_title("先核对主文来源", exact=True)
                    await updated.hover()
                    await updated.locator("..").get_by_title("删除这条评论").click()
                    await expect(queue.get_by_role("button", name="评1", exact=True)).to_be_visible()
                    assert [method for method, _ in writes] == ["POST", "POST", "PUT", "DELETE"], writes
                    assert writes[1][1]["tag"] == "待办，核对", writes
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_QUEUE_PLAN_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-queue-plan"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 820}, has_touch=width == 390, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[], model_picker=True)
                    base = f"/outbox/claude-code/{SOURCE_SESSION}"
                    items = [{"id": f"q{n}", "ai": "claude-code", "session_id": SOURCE_SESSION,
                              "channel": "chat", "kind": "message", "state": "pending", "control": {},
                              "attachments": [], "text": f"检查任务 {n}", "error": "", "steer": False,
                              "created_at": 1, "updated_at": 1, "sent_at": 0} for n in range(1, 6)]
                    plan = None
                    auto = False
                    actions = []

                    async def outbox(route):
                        nonlocal plan, auto
                        method = route.request.method
                        path = urlsplit(route.request.url).path
                        assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                        if method == "GET" and path.endswith(base):
                            await route.fulfill(json={"items": items, "paused": True, "manual_paused": True,
                                                      "plan": plan, "autoplan": auto})
                        elif method == "POST" and path.endswith(base + "/plan"):
                            actions.append("plan")
                            plan = {"state": "running", "count": len(items)}
                            await route.fulfill(json=plan)
                        elif method == "PUT" and path.endswith(base + "/autoplan"):
                            auto = route.request.post_data_json["on"]
                            actions.append("auto:on" if auto else "auto:off")
                            await route.fulfill(json={"autoplan": auto})
                        elif method == "DELETE" and path.endswith(base + "/plan"):
                            actions.append("dismiss")
                            plan = None
                            await route.fulfill(json={"ok": True})
                        elif method == "POST" and path.endswith(base + "/controls"):
                            data = route.request.post_data_json
                            actions.append((data["kind"], data["anchor_id"], data["placement"]))
                            await route.fulfill(json={"item": None, "run": None})
                        else:
                            await route.fallback()

                    await page.route(re.compile(base + r"(?:/(?:plan|autoplan|controls))?(?:\?|$)"), outbox)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    entry = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(entry).to_be_visible(timeout=30000)
                    if await entry.get_attribute("aria-pressed") != "true":
                        await entry.click()
                    if width == 1440:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(10):
                            await resize.press("ArrowLeft")
                    queue = page.locator(".session-queue")
                    first = queue.get_by_text("检查任务 1", exact=True)
                    await expect(queue.get_by_text("队列已暂停", exact=True)).to_be_visible()
                    if shell_phase := os.environ.get("PAPER_QUEUE_SHELL_CAPTURE"):
                        shell_folder = folder.parent / "paper-queue-shell"
                        shell_folder.mkdir(parents=True, exist_ok=True)
                        await first.wait_for()
                        await page.evaluate("document.fonts.ready")
                        await queue.screenshot(path=shell_folder / f"{shell_phase}-{width}.png", animations="disabled")
                    await first.click(button="right")
                    schedule = page.get_by_role("menuitem", name=re.compile("^AI 排程："))
                    await expect(schedule).to_be_visible()
                    await page.evaluate("document.fonts.ready")
                    await page.get_by_role("menu").filter(has=schedule).screenshot(
                        path=folder / f"{phase}-menu-{width}.png", animations="disabled")
                    if phase != "before":
                        await expect(page.get_by_role("menu", name="队列操作")).to_be_visible()
                        await page.keyboard.press("Escape")
                        await expect(schedule).to_have_count(0)
                        assert await first.evaluate("""element => {
                          const range = document.createRange();
                          range.selectNodeContents(element);
                          const selection = window.getSelection();
                          selection.removeAllRanges();
                          selection.addRange(range);
                          const allowed = element.dispatchEvent(new MouseEvent('contextmenu',
                            {button: 2, bubbles: true, cancelable: true}));
                          selection.removeAllRanges();
                          return allowed;
                        }""")
                        await expect(schedule).to_have_count(0)
                        await queue.locator(".plan-menu").evaluate("""element => {
                          const rect = element.getBoundingClientRect();
                          element.dispatchEvent(new MouseEvent('contextmenu', {button: 2, bubbles: true, cancelable: true,
                            clientX: rect.left + 4, clientY: rect.top + 4}));
                        }""")
                        await expect(schedule).to_be_visible()
                        await expect(page.get_by_role("menuitem", name="在此前暂停")).to_have_count(0)
                        await page.keyboard.press("Escape")
                        await expect(schedule).to_have_count(0)
                        await first.click(button="right")
                    await schedule.click()
                    await expect(queue.get_by_text(re.compile("正在分析 5 条"))).to_be_visible()
                    if phase != "before":
                        await expect(queue.locator(".lingnet-queue-planning-host .plan")).to_be_visible()
                    await queue.locator(".plan").screenshot(path=folder / f"{phase}-banner-{width}.png", animations="disabled")
                    plan = {"state": "done", "summary": "完成样例排序", "reasons": {"q1": "优先核对来源"},
                            "parallel": [{"ids": ["q2"], "run_id": "follow", "task": "对照", "texts": ["独立核查"]}]}
                    await expect(queue.get_by_text(re.compile("完成样例排序；另开 1 个会话并行"))).to_be_visible(timeout=10000)
                    await expect(first).to_have_attribute("title", re.compile("优先核对来源"))
                    await queue.get_by_title("收起", exact=True).click()
                    await expect(queue.locator(".plan")).to_have_count(0)
                    await first.click(button="right")
                    await page.get_by_role("menuitem", name=re.compile("AI 调度：")).click()
                    await first.click(button="right")
                    await expect(page.get_by_role("menuitem", name=re.compile("^✓ AI 调度"))).to_be_visible()
                    await page.get_by_role("menuitem", name=re.compile("^✓ AI 调度")).click()
                    await first.click(button="right")
                    await page.get_by_role("menuitem", name="在此前暂停", exact=True).click()
                    assert actions == ["plan", "dismiss", "auto:on", "auto:off", ("pause", "q1", "before")], actions
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_QUEUE_CONTROL_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-queue-controls"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 820}, has_touch=width == 390, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[], model_picker=True)
                    base = f"/outbox/claude-code/{SOURCE_SESSION}"
                    item = {"ai": "claude-code", "session_id": SOURCE_SESSION, "channel": "chat", "state": "pending",
                            "attachments": [], "text": "", "error": "", "steer": False, "created_at": 1, "updated_at": 1, "sent_at": 0}
                    controls = {
                        "hold": {**item, "id": "hold", "kind": "pause", "control": {"resume_at": 1796000400}},
                        "switch": {**item, "id": "switch", "kind": "model", "control": {
                            "resource": "fixture-supplier", "model": "fixture-model", "effort": ""}},
                    }
                    writes = []
                    reject_save = phase != "before"

                    async def queue(route):
                        nonlocal reject_save
                        path = urlsplit(route.request.url).path
                        assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                        if route.request.method == "GET" and path.endswith(base):
                            await route.fulfill(json={"items": list(controls.values()), "paused": False})
                        elif route.request.method == "PUT" and "/controls/" in path:
                            name = path.rsplit("/", 1)[-1]
                            change = route.request.post_data_json
                            writes.append((name, change))
                            if reject_save and name == "switch" and "control" in change:
                                reject_save = False
                                await route.fulfill(status=403, json={"detail": "队列编辑权限已撤销"})
                                return
                            controls[name] = {**controls[name], **change}
                            await route.fulfill(json={"item": controls[name], "run": None})
                        else:
                            await route.fallback()

                    await page.route(re.compile(base + r"(?:/controls/[^/?]+)?(?:\?|$)"), queue)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    entry = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(entry).to_be_visible(timeout=30000)
                    if await entry.get_attribute("aria-pressed") != "true":
                        await entry.click()
                    if width == 1440:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(10):
                            await resize.press("ArrowLeft")
                    rows = page.locator(".session-queue .queue-rows")
                    pause = rows.locator(".queue-control.pause")
                    model = rows.locator(".queue-control.model")
                    await expect(model.locator(".lingnet-model-config")).to_be_visible()
                    if phase != "before":
                        await expect(rows.locator(".lingnet-queue-control-host")).to_have_count(2)
                    await page.evaluate("document.fonts.ready")
                    await rows.screenshot(path=folder / f"{phase}-rows-{width}.png", animations="disabled")
                    await pause.get_by_role("button", name="预约", exact=True).click()
                    schedule = pause.get_by_label("预约继续时间")
                    await schedule.fill("2026-12-02T10:15")
                    await schedule.press("Enter")
                    await expect(pause.get_by_text("12月2日 10:15 后解除")).to_be_visible()
                    assert writes[0][0] == "hold" and writes[0][1]["control"]["resume_at"] > 0, writes
                    await model.dblclick()
                    dialog = page.get_by_role("dialog", name="调整模型切换")
                    picker = dialog.get_by_role("button", name="选择模型：样例模型")
                    await expect(picker).to_be_enabled()
                    if phase != "before":
                        await expect(page.locator("dialog.lingnet-queue-model-dialog")).to_be_visible()
                    await page.screenshot(path=folder / f"{phase}-dialog-{width}.png", animations="disabled")
                    await picker.click()
                    await page.get_by_role("button", name="备用模型", exact=True).click()
                    save = dialog.get_by_role("button", name="保存", exact=True)
                    await save.click()
                    if phase != "before":
                        await expect(dialog.get_by_role("alert")).to_have_text("队列编辑权限已撤销")
                        await expect(dialog.get_by_role("button", name="选择模型：备用模型")).to_be_visible()
                        await save.click()
                    await expect(dialog).to_have_count(0)
                    await expect(model.locator(".lingnet-model-config")).to_contain_text("备用模型")
                    assert controls["switch"]["control"]["model"] == "fixture-alt" and not controls["switch"]["editing"]
                    assert [entry for entry in writes if entry[0] == "switch"][0][1] == {"editing": True}
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_STATUS_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-conversation-status"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 820}, has_touch=width == 390, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[])
                    await page.add_init_script("""(() => {
                      const fetch = window.fetch.bind(window);
                      window.fetch = (input, options) => String(input).includes('/runs/paper-composer/events')
                        ? Promise.resolve(new Response(new ReadableStream(), {headers: {'Content-Type': 'text/event-stream'}}))
                        : fetch(input, options);
                    })()""")
                    key = f"/chat/claude-code/sessions/{SOURCE_SESSION}/goal"
                    target = {"objective": "核对论文原文和参考文献", "status": "active", "tokens_used": 15000,
                              "token_budget": 50000, "rounds": 2, "reason": "样例目标"}
                    actions = []
                    probe_stale_read = False
                    read_started, release_read = asyncio.Event(), asyncio.Event()

                    async def goal_api(route):
                        nonlocal target
                        assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                        if route.request.method == "POST":
                            action = urlsplit(route.request.url).path.rsplit("/", 1)[-1]
                            actions.append(action)
                            if action == "clear":
                                target = None
                            else:
                                target = {**target, "status": "paused" if action == "pause" else "active"}
                        snapshot = target
                        if route.request.method == "GET" and probe_stale_read and not read_started.is_set():
                            read_started.set()
                            await release_read.wait()
                        await route.fulfill(json={"goal": snapshot, "message": "目标已更新"})

                    await page.route(re.compile(key + r"(?:/(?:pause|resume|clear))?(?:\?|$)"), goal_api)
                    interrupts = []

                    async def interrupt(route):
                        assert route.request.method == "POST"
                        assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                        interrupts.append(route.request.method)
                        await route.fulfill(json={"ok": True})

                    interrupt_suffix = "/runs/paper-composer/interrupt"
                    await page.route("**" + interrupt_suffix, interrupt)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    entry = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(entry).to_be_visible(timeout=30000)
                    if await entry.get_attribute("aria-pressed") != "true":
                        await entry.click()
                    if width == 1440:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(10):
                            await resize.press("ArrowLeft")
                    goal = page.locator(".composer .goal")
                    working = page.locator(".lingnet-chat .working")
                    await expect(goal.locator(".goal-text")).to_have_text("核对论文原文和参考文献")
                    await expect(working.get_by_role("button", name="停止", exact=True)).to_be_visible()
                    if phase != "before":
                        await expect(goal.locator(".goal-toggle")).to_have_attribute("aria-pressed", "true")
                        await expect(page.locator(".lingnet-goal-host .goal")).to_have_count(1)
                        await expect(page.locator(".lingnet-run-status-host .working")).to_have_count(1)
                    await page.evaluate("document.fonts.ready")
                    await goal.screenshot(path=folder / f"{phase}-goal-{width}.png", animations="disabled")
                    await working.screenshot(path=folder / f"{phase}-working-{width}.png", animations="disabled")
                    if phase != "before" and width == 1440:
                        probe_stale_read = True
                        await asyncio.wait_for(read_started.wait(), timeout=8)
                    await goal.get_by_role("button", name="目标 · 已启用").click()
                    await expect(goal.get_by_role("button", name="目标 · 已暂停")).to_be_visible()
                    if probe_stale_read:
                        async with page.expect_response(lambda response: response.url.endswith(key) and response.request.method == "GET"):
                            release_read.set()
                        await page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
                        await expect(goal.get_by_role("button", name="目标 · 已暂停")).to_be_visible()
                    await expect(working.get_by_role("button", name="停止", exact=True)).to_be_visible()
                    await goal.get_by_role("button", name="目标 · 已暂停").click()
                    await expect(goal.get_by_text("正在执行", exact=True)).to_be_visible()
                    await goal.get_by_role("button", name="移除", exact=True).click()
                    await expect(goal).to_have_count(0)
                    assert actions == ["pause", "resume", "clear"], actions
                    assert not interrupts
                    async with page.expect_response(lambda response: response.url.endswith(interrupt_suffix)):
                        await working.get_by_role("button", name="停止", exact=True).click()
                    assert interrupts == ["POST"]
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_TRIGGER_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-session-triggers"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 820}, has_touch=width == 390, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[], model_picker=True)
                    endpoint = f"/chat/claude-code/sessions/{SOURCE_SESSION}/triggers"
                    original = {"name": "rule", "label": "巡查规则", "ai": "claude-code", "session_id": SOURCE_SESSION,
                                "message": "核对仪表板", "interval_seconds": 1800, "enabled": True, "mode": "idle",
                                "observer": "", "event_template": "{reason}", "schedule": {"kind": "idle", "seconds": 1800}}
                    rules, writes = [original.copy()], []
                    denied = True

                    async def triggers(route):
                        nonlocal denied
                        request = route.request
                        path = urlsplit(request.url).path
                        assert request.headers.get("authorization") == "Bearer " + TOKEN
                        if path.endswith("/session-triggers"):
                            await route.fulfill(json=[original])
                        elif request.method == "GET":
                            await route.fulfill(json=rules)
                        elif request.method == "PUT":
                            rule = request.post_data_json
                            writes.append(rule)
                            if denied:
                                denied = False
                                await route.fulfill(status=403, json={"detail": "规则保存权限已撤销"})
                                return
                            rules[:] = [item for item in rules if item["name"] != rule["name"]] + [rule]
                            await route.fulfill(json=rule)
                        elif request.method == "DELETE":
                            name = path.rsplit("/", 1)[-1]
                            rules[:] = [item for item in rules if item["name"] != name]
                            await route.fulfill(json={"ok": True})

                    await page.route(re.compile(r"/api/lingnet/admin/(?:session-triggers|chat/claude-code/sessions/[^/]+/triggers(?:/[^/?]+)?)(?:\?|$)"), triggers)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    chat = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(chat).to_be_visible(timeout=30000)
                    if await chat.get_attribute("aria-pressed") != "true":
                        await chat.click()
                    composer = page.locator(".composer")
                    await expect(composer.locator(".session-triggers").get_by_text("核对仪表板", exact=True)).to_be_visible()
                    await composer.get_by_role("button", name="添加队列项", exact=True).click()
                    await page.get_by_role("menuitem", name="自动化", exact=True).click()
                    dialog = page.get_by_role("dialog", name="定时入队规则")
                    await expect(dialog.get_by_label("从已有规则复制")).to_be_visible()
                    if phase != "before":
                        await expect(page.locator("dialog.lingnet-trigger-dialog")).to_be_visible()
                    await dialog.get_by_label("从已有规则复制").select_option("rule")
                    await expect(dialog.get_by_label("名称", exact=True)).to_have_value("巡查规则 副本")
                    await expect(dialog.get_by_label("启用此规则")).not_to_be_checked()
                    await page.evaluate("document.fonts.ready")
                    await dialog.screenshot(path=folder / f"{phase}-{width}.png", animations="disabled")
                    if phase != "before":
                        await dialog.get_by_label("时间规则").select_option("cron")
                        await dialog.get_by_label("Cron 表达式").fill("15 8 * * mon")
                        await dialog.get_by_label("名称", exact=True).fill("晨间巡查")
                        save = dialog.get_by_role("button", name="保存", exact=True)
                        await save.click()
                        await expect(dialog.get_by_role("alert")).to_have_text("规则保存权限已撤销")
                        await expect(dialog.get_by_label("Cron 表达式")).to_have_value("15 8 * * mon")
                        await save.click()
                        await expect(dialog).to_have_count(0)
                        assert len(writes) == 2 and writes[0] == writes[1], writes
                        assert writes[-1]["schedule"] == {"kind": "cron", "expression": "15 8 * * mon",
                                                           "timezone": "Asia/Shanghai"} and not writes[-1]["enabled"]
                        rule_row = composer.locator(".session-triggers .lingnet-queued-row").filter(
                            has=page.get_by_title(re.compile("^晨间巡查")))
                        await rule_row.press("Enter")
                        await expect(dialog.get_by_label("名称", exact=True)).to_have_value("晨间巡查")
                        await page.keyboard.press("Escape")
                        await expect(dialog).to_have_count(0)
                        await rule_row.press("Delete")
                        await expect(rule_row).to_have_count(0)
                        original_row = composer.locator(".session-triggers .lingnet-queued-row")
                        await original_row.press("Delete")
                        await expect(composer.locator(".composer-extras")).to_be_hidden()
                        await composer.get_by_role("button", name="添加队列项", exact=True).click()
                        await page.get_by_role("menuitem", name="自动化", exact=True).click()
                        await expect(dialog.get_by_label("名称", exact=True)).to_have_value("定时检查")
                        await page.keyboard.press("Escape")
                        await expect(dialog).to_have_count(0)
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_FIELD_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-composer-field"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    mobile = width == 390
                    page = await browser.new_page(viewport={"width": width, "height": 780}, has_touch=mobile, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[], model_picker=True)
                    draft_key = f"lingnet:chat:claude-code:draft:{SOURCE_SESSION}"
                    page_errors, messages = [], []
                    page.on("pageerror", lambda error: page_errors.append(str(error)))

                    async def launch_chat():
                        await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                        chat = page.get_by_role("button", name="AI 对话", exact=True)
                        await expect(chat).to_be_visible(timeout=30000)
                        if await chat.get_attribute("aria-pressed") != "true":
                            await chat.click()

                    async def send_message(route):
                        if route.request.method != "POST":
                            await route.fallback()
                            return
                        messages.append(route.request.post_data_json["text"])
                        await route.fulfill(json={"item": None, "run": None})

                    await page.route(re.compile(rf"/outbox/claude-code/{SOURCE_SESSION}(?:\?|$)"), send_message)
                    await page.add_init_script(f"""(() => {{
                        if (sessionStorage.getItem('composer-field-seeded')) return;
                        sessionStorage.setItem('composer-field-seeded', 'yes');
                        localStorage.setItem({json.dumps(draft_key)}, '第一行草稿');
                        localStorage.setItem('codeyun.paperChat.session.sample', 'claude-code/{SOURCE_SESSION}');
                    }})()""")
                    await launch_chat()
                    editor = page.locator(".composer-editor")
                    field = editor.get_by_role("textbox", name="消息", exact=True)
                    grip = editor.get_by_role("separator", name="调整输入框高度")
                    send = editor.get_by_role("button", name="发送", exact=True)
                    try:
                        await expect(field).to_be_enabled()
                    except AssertionError as error:
                        raise AssertionError(page_errors) from error
                    await expect(field).to_have_value("第一行草稿")
                    await expect(send).to_have_attribute("aria-disabled", "false")
                    if phase != "before":
                        await expect(editor.locator(".lingnet-composer-field-host textarea")).to_have_count(1)
                    await page.evaluate("document.fonts.ready")
                    await editor.screenshot(path=folder / f"{phase}-normal-{width}.png", animations="disabled")
                    original = (await field.bounding_box())["height"]
                    await grip.press("ArrowUp")
                    assert (await field.bounding_box())["height"] == original + 24
                    await editor.screenshot(path=folder / f"{phase}-resized-{width}.png", animations="disabled")
                    await grip.press("Escape")
                    assert (await field.bounding_box())["height"] == original
                    if not mobile:
                        await field.focus()
                        box = await grip.bounding_box()
                        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                        await page.mouse.move(x, y)
                        await page.mouse.down()
                        await page.mouse.move(x, y - 36, steps=4)
                        await page.mouse.up()
                        assert (await field.bounding_box())["height"] == original + 36
                        await expect(field).to_be_focused()
                        await grip.press("Escape")
                    await field.evaluate("""element => {
                        element.dispatchEvent(new CompositionEvent('compositionstart', {bubbles: true}));
                        element.value = '中文输入法';
                        element.dispatchEvent(new InputEvent('input', {bubbles: true, isComposing: true}));
                    }""")
                    await expect(send).to_have_attribute("aria-disabled", "true")
                    assert await page.evaluate("key => localStorage.getItem(key)", draft_key) == "第一行草稿"
                    await field.press("Enter")
                    assert not messages
                    await field.evaluate("""element => {
                        element.value = '中文输入法';
                        element.dispatchEvent(new CompositionEvent('compositionend', {bubbles: true}));
                    }""")
                    await expect(send).to_have_attribute("aria-disabled", "false")
                    await field.press("End")
                    await field.press("Shift+Enter")
                    await field.press_sequentially("second line")
                    await launch_chat()
                    await expect(field).to_have_value("中文输入法\nsecond line")
                    await expect(send).to_have_attribute("aria-disabled", "false")
                    if mobile:
                        await field.press("End")
                        await field.press("Enter")
                        await expect(field).to_have_value("中文输入法\nsecond line\n")
                        assert not messages
                    async with page.expect_response(lambda response: response.url.endswith(SOURCE_SESSION)
                                                and response.request.method == "POST"):
                        if mobile:
                            await send.click()
                        else:
                            await field.press("Enter")
                    await expect(field).to_have_value("")
                    assert messages == ["中文输入法\nsecond line"] and not page_errors, (messages, page_errors)
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            draft_phase = os.environ.get("PAPER_DRAFT_CAPTURE")
            if phase := os.environ.get("PAPER_ACTION_CAPTURE") or (draft_phase and "after"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / ("paper-composer-draft" if draft_phase else "paper-composer-actions")
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    mobile = width == 390
                    page = await browser.new_page(viewport={"width": width, "height": 780}, has_touch=mobile, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=[], model_picker=True)
                    from base64 import b64decode
                    png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aXioAAAAASUVORK5CYII=")
                    uploads, controls, messages = [], [], []
                    outbox = f"/outbox/claude-code/{SOURCE_SESSION}"

                    async def actions(route):
                        url = urlsplit(route.request.url)
                        if route.request.method != "POST":
                            await route.fallback()
                            return
                        assert route.request.headers.get("authorization") == "Bearer " + TOKEN
                        if url.path.endswith("/chat/uploads"):
                            filename = "样例照片.png" if mobile else "样例附件.txt"
                            uploads.append(filename)
                            if draft_phase and len(uploads) == 1:
                                await route.fulfill(status=422, json={"detail": "样例上传失败"})
                                return
                            await route.fulfill(json=[{"path": "C:/fixture/" + filename, "name": filename,
                                "kind": "image" if mobile else "file"}])
                        elif url.path.endswith(outbox + "/controls"):
                            controls.append(route.request.post_data_json)
                            await route.fulfill(json={"item": None, "run": None})
                        elif url.path.endswith(outbox):
                            messages.append(route.request.post_data_json)
                            await route.fulfill(json={"item": None, "run": None})
                        else:
                            await route.fallback()

                    await page.route(re.compile(r"/api/lingnet/admin/(?:chat/uploads|outbox/claude-code/[^/?]+(?:/controls)?)(?:\?|$)"), actions)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    chat = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(chat).to_be_visible(timeout=30000)
                    if await chat.get_attribute("aria-pressed") != "true":
                        await chat.click()
                    if not mobile:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(10):
                            await resize.press("ArrowLeft")
                    composer = page.locator(".composer")
                    send = composer.get_by_role("button", name="发送", exact=True)
                    await expect(send).to_have_attribute("aria-disabled", "true")
                    queue = composer.get_by_role("button", name="添加队列项", exact=True)
                    pause = page.get_by_role("menuitem", name="暂停器", exact=True)
                    if phase != "before":
                        await queue.press("ArrowDown")
                        await expect(pause).to_be_focused()
                        await pause.press("End")
                        automation = page.get_by_role("menuitem", name="自动化", exact=True)
                        await expect(automation).to_be_focused()
                        await automation.press("Escape")
                        await expect(queue).to_be_focused()
                        await expect(pause).to_have_count(0)
                        assert not controls
                        await queue.evaluate("button => button.blur()")
                    await queue.click()
                    await expect(pause).to_be_visible()
                    await page.wait_for_timeout(200)
                    await page.screenshot(path=folder / f"{phase}-queue-{width}.png", animations="disabled")
                    async with page.expect_response(lambda response: response.url.endswith("/controls") and response.request.method == "POST"):
                        await pause.click()
                    assert controls == [{"kind": "pause", "control": {"resume_at": 0}}], controls
                    if mobile:
                        attach = composer.get_by_role("button", name="添加附件", exact=True)
                        await attach.click()
                        await expect(page.get_by_role("menuitem", name="拍照", exact=True)).to_be_visible()
                        await page.wait_for_timeout(200)
                        await page.screenshot(path=folder / f"{phase}-attachment-{width}.png", animations="disabled")
                        if phase != "before":
                            async with page.expect_file_chooser() as camera:
                                await page.get_by_role("menuitem", name="拍照", exact=True).click()
                            chooser = await camera.value
                            assert await chooser.element.get_attribute("capture") == "environment"
                            await chooser.set_files([])
                            await attach.click()
                        async with page.expect_file_chooser() as photo:
                            await page.get_by_role("menuitem", name="选择照片", exact=True).click()
                        chooser = await photo.value
                        assert await chooser.element.get_attribute("accept") == "image/*"
                        await chooser.set_files({"name": "样例照片.png", "mimeType": "image/png", "buffer": png})
                    else:
                        async with page.expect_file_chooser() as file:
                            await composer.get_by_role("button", name="添加图片或文件", exact=True).click()
                        chooser = await file.value
                        assert await chooser.element.get_attribute("accept") is None
                        await chooser.set_files({"name": "样例附件.txt", "mimeType": "text/plain", "buffer": b"fixture"})
                    await expect(send).to_have_attribute("aria-disabled", "false")
                    field = composer.get_by_role("textbox", name="消息", exact=True)
                    if draft_phase:
                        extras = composer.locator(".composer-extras")
                        card = extras.locator(".pending-item")
                        await expect(card).to_have_class(re.compile(r"\bfailed\b"))
                        if draft_phase == "after":
                            await expect(extras.locator(".lingnet-composer-draft-host .pending-item")).to_have_count(1)
                        await card.get_by_text("上传失败，点击重传", exact=True).click()
                        await expect(card).not_to_have_class(re.compile(r"\bfailed\b"))
                        assert len(uploads) == 2
                        if mobile:
                            await card.get_by_role("button", name="查看原图").click()
                            gallery = page.get_by_role("dialog", name="草稿原图")
                            await expect(gallery).to_be_visible()
                            await gallery.get_by_role("button", name="关闭原图").click()
                            await expect(card.get_by_text("[Image #1]", exact=True)).to_be_visible()
                        await chat.click()
                        await select_text(page.locator('#body [data-lang="zh"]'))
                        await page.get_by_role("button", name="引用", exact=True).click()
                        quote = extras.locator(".quote-item")
                        await expect(quote.get_by_text("引言", exact=True)).to_be_visible()
                        await expect(quote).to_contain_text("论文合成正文")
                        await page.evaluate("document.fonts.ready")
                        await extras.screenshot(path=folder / f"{draft_phase}-draft-{width}.png", animations="disabled")
                        await quote.get_by_title("移除这条引用", exact=True).click()
                        await expect(quote).to_have_count(0)
                        if draft_phase == "after":
                            await chat.click()
                            await select_text(page.locator('#body [data-lang="zh"]'))
                            await page.get_by_role("button", name="引用", exact=True).click()
                            await expect(quote).to_have_count(1)
                    await field.fill("测试附件与发送")
                    async with page.expect_response(lambda response: response.url.endswith(outbox) and response.request.method == "POST"):
                        await send.click()
                    assert len(messages) == 1, messages
                    if draft_phase == "after":
                        assert messages[0]["text"] == "> 论文合成正文\n> —— 引言\n\n测试附件与发送", messages
                        await expect(extras.locator(".lingnet-composer-draft-host")).to_have_count(0)
                    else:
                        assert messages[0]["text"] == "测试附件与发送", messages
                    assert len(uploads) == (2 if draft_phase else 1) and messages[0]["attachments"][0]["name"] == uploads[-1], (messages, uploads)
                    await expect(field).to_have_value("")
                    if not mobile and phase != "before":
                        await page.evaluate("""() => {
                          Object.defineProperty(navigator, 'onLine', {configurable: true, value: false});
                          window.dispatchEvent(new Event('offline'));
                        }""")
                        await expect(send).to_have_attribute("title", "先存到本机，联网后自动发送")
                        await field.fill("离线发送样例")
                        await send.click()
                        await expect(field).to_have_value("")
                        assert len(messages) == 1
                        async with page.expect_response(lambda response: response.url.endswith(outbox) and response.request.method == "POST"):
                            await page.evaluate("""() => {
                              delete navigator.onLine;
                              window.dispatchEvent(new Event('online'));
                            }""")
                        assert len(messages) == 2 and messages[1]["text"] == "离线发送样例", messages
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_MODEL_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-model-picker"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    writes = []
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=writes, model_picker=True)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    chat = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(chat).to_be_visible(timeout=30000)
                    if await chat.get_attribute("aria-pressed") != "true":
                        await chat.click()
                    if width == 1440:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(14):
                            await resize.press("ArrowLeft")
                        supplier = page.get_by_role("button", name=re.compile(r"^选择供应：(组合供应|样例供应)$"))
                        await supplier.click(timeout=30000)
                        await expect(page.get_by_role("button", name=re.compile(r"^1\. 样例供应"))).to_be_visible()
                        await page.wait_for_timeout(200)
                        await page.screenshot(path=folder / f"{phase}-supplier-{width}.png", animations="disabled")
                        if phase != "before":
                            await page.get_by_role("button", name=re.compile(r"^1\. 样例供应")).click()
                            await expect(page.get_by_text("当前账号不可切换组合供应", exact=True)).to_be_visible()
                        await page.get_by_role("button", name=re.compile(r"^样例供应 额度：")).first.click()
                        await expect(page.get_by_text("18.25", exact=True)).to_be_visible()
                        await expect(page.locator(".quota-pane canvas").first).to_be_visible()
                        await page.screenshot(path=folder / f"{phase}-quota-{width}.png", animations="disabled")
                        assert not writes
                        await page.get_by_role("button", name="‹ 返回").click()
                        async with page.expect_response(lambda response: response.url.endswith("/settings") and response.request.method == "PUT"):
                            await page.get_by_role("button", name="样例供应", exact=True).click()
                    model = page.get_by_role("button", name="选择模型：样例模型", exact=True)
                    await model.click(timeout=30000)
                    choice = page.get_by_role("button", name="备用模型", exact=True)
                    await expect(choice).to_be_visible()
                    await page.wait_for_timeout(200)
                    await page.screenshot(path=folder / f"{phase}-model-{width}.png", animations="disabled")
                    async with page.expect_response(lambda response: response.url.endswith("/settings") and response.request.method == "PUT"):
                        await choice.click()
                    assert writes[-1]["model"] == "fixture-alt"
                    if width == 1440:
                        effort = page.locator(".model-configuration .effort")
                        await effort.click()
                        high = page.get_by_role("option", name="高", exact=True)
                        await expect(high).to_be_visible()
                        await page.wait_for_timeout(200)
                        await page.screenshot(path=folder / f"{phase}-effort-{width}.png", animations="disabled")
                        async with page.expect_response(lambda response: response.url.endswith("/settings") and response.request.method == "PUT"):
                            await high.click()
                        assert writes[-1]["effort"] == "high"
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            workspace_phase = os.environ.get("PAPER_CHAT_WORKSPACE_CAPTURE")
            if phase := workspace_phase or os.environ.get("PAPER_COMPOSER_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-composer-controls"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    writes = []
                    await intercept(page, chat_allowed=True, article_tools=True, picker_tools=True, composer_settings=writes)
                    await page.add_init_script("""(() => {
                      const fetch = window.fetch.bind(window);
                      const streams = new Set();
                      window.reportFixtureContext = (seq, used, window) => {
                        const event = {type: 'context', ts: Date.now(), seq, used, window};
                        const frame = new TextEncoder().encode('data: ' + JSON.stringify(event) + String.fromCharCode(10, 10));
                        for (const stream of streams) stream.enqueue(frame);
                      };
                      window.fetch = (input, options) => {
                        if (!String(input).includes('/runs/paper-composer/events')) return fetch(input, options);
                        const stream = new ReadableStream({start(controller) {
                          streams.add(controller);
                          window.fixtureContextConnected = true;
                          options.signal.addEventListener('abort', () => {
                            streams.delete(controller);
                            controller.close();
                          }, {once: true});
                        }});
                        return Promise.resolve(new Response(stream, {headers: {'Content-Type': 'text/event-stream'}}));
                      };
                    })()""")
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    chat = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(chat).to_be_visible(timeout=30000)
                    if await chat.get_attribute("aria-pressed") != "true":
                        await chat.click()
                    if width == 1440:
                        resize = page.get_by_role("separator", name="调整右侧区域大小")
                        for _ in range(12):
                            await resize.press("ArrowLeft")
                    await page.wait_for_function("window.fixtureContextConnected")
                    await expect(page.get_by_title("定制本次提问的模式与偏好", exact=True)).to_be_visible()
                    await page.evaluate("window.reportFixtureContext(0, 82000, 100000)")
                    ring = page.get_by_role("img", name="上下文窗口 8.2万/10万 （82%）")
                    await expect(ring).to_be_visible()
                    if workspace_phase:
                        workspace = Path(os.environ["TEMP"]) / "codeyun" / "lingnet-chat-workspace"
                        workspace.mkdir(parents=True, exist_ok=True)
                        await page.locator('.lingnet-chat:visible').screenshot(path=workspace / f"{phase}-paper-{width}.png", animations="disabled")
                        await page.close()
                        continue
                    await ring.hover()
                    await expect(page.get_by_text("8.2万/10万 （82%）", exact=True)).to_be_visible()
                    await page.screenshot(path=folder / f"{phase}-context-{width}.png", animations="disabled")
                    await page.evaluate("window.reportFixtureContext(1, 97000, 100000)")
                    await expect(page.get_by_role("img", name="上下文窗口 9.7万/10万 （97%）")).to_have_class(re.compile(r"\bfull\b"))
                    await page.evaluate("window.reportFixtureContext(2, 97000, 0)")
                    unknown = page.get_by_role("img", name="上下文窗口 9.7万/未知")
                    await expect(unknown.locator("circle.used")).to_have_count(0)
                    await expect(unknown).to_be_visible()
                    mode = page.locator(".composer .mode")
                    if width == 390:
                        await page.close()
                        continue
                    await mode.click()
                    option = page.get_by_role("option", name="计划", exact=True)
                    await expect(option).to_be_visible()
                    await page.wait_for_timeout(200)
                    await page.screenshot(path=folder / f"{phase}-mode-{width}.png", animations="disabled")
                    assert not writes
                    if phase != "before":
                        await mode.press("Escape")
                        await expect(option).to_have_count(0)
                        await expect(mode).to_be_focused()
                        await mode.press("ArrowDown")
                        await mode.press("ArrowDown")
                    async with page.expect_response(lambda response: response.url.endswith("/settings") and response.request.method == "PUT"):
                        if phase == "before":
                            await option.click()
                        else:
                            await mode.press("Enter")
                    assert len(writes) == 1 and writes[0]["permission_mode"] == "plan", writes
                    if phase != "before":
                        await mode.press("ArrowDown")
                        await mode.press("End")
                        async with page.expect_response(lambda response: response.url.endswith("/settings") and response.request.method == "PUT"):
                            await mode.press("Enter")
                        assert [row["permission_mode"] for row in writes] == ["plan", "bypassPermissions"]
                        await expect(mode).to_have_class(re.compile(r"\bdanger\b"))
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_DIRECTORY_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-directory"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    await intercept(page, chat_allowed=True, picker_tools=True)
                    requested = []
                    release_late = asyncio.Event()

                    async def directory(route):
                        url = urlsplit(route.request.url)
                        if url.path.endswith("/projects"):
                            await route.fulfill(json={"paths": ["C:/fixture/project"]})
                            return
                        path = parse_qs(url.query).get("path", [""])[0]
                        requested.append(path)
                        if path == "C:/private":
                            await route.fulfill(status=403, json={"detail": "目录不可访问"})
                            return
                        if path == "C:/fixture/late":
                            await release_late.wait()
                        await route.fulfill(json={"path": path, "parent": "C:/fixture", "truncated": False,
                            "breadcrumbs": [], "roots": [], "directories": [{"name": "资料子目录",
                            "path": "C:/fixture/paper/reference"}]})

                    await page.route(re.compile(r"/api/lingnet/admin/directories(?:/projects)?(?:\?|$)"), directory)
                    await page.add_init_script("""localStorage.setItem('lingnet:directories:recent', '["C:/unscoped-recent"]');
                      localStorage.setItem('lingnet:directories:v2:recent:another-user', '["C:/foreign-recent"]');""")
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    chat = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(chat).to_be_visible(timeout=30000)
                    if await chat.get_attribute("aria-pressed") != "true":
                        await chat.click()
                    trigger = page.locator(".composer button.cwd")
                    await trigger.click(timeout=30000)
                    form = page.get_by_role("form", name="工作目录")
                    address = form.get_by_role("textbox", name="目录路径")
                    await expect(address).to_have_value("C:/fixture/paper")
                    await page.wait_for_timeout(200)
                    await page.screenshot(path=folder / f"{phase}-path-{width}.png", animations="disabled")
                    await address.fill("C:/private")
                    await address.press("Enter")
                    await expect(page.get_by_role("alert").filter(has_text="目录不可访问")).to_be_visible()
                    await expect(trigger).to_have_text("paper")
                    await form.get_by_role("button", name="常用和最近目录").click()
                    project = page.get_by_text("C:/fixture/project", exact=True)
                    await expect(project).to_be_visible()
                    if phase != "before":
                        await expect(page.get_by_text("C:/unscoped-recent", exact=True)).to_have_count(0)
                        await expect(page.get_by_text("C:/foreign-recent", exact=True)).to_have_count(0)
                    await project.click()
                    await expect(trigger).to_have_text("project")
                    await trigger.click()
                    await form.get_by_role("button", name="浏览本机目录").click()
                    dialog = page.get_by_role("dialog", name="选择目录")
                    await expect(dialog.get_by_role("button", name="资料子目录")).to_be_visible()
                    await page.wait_for_timeout(200)
                    await page.screenshot(path=folder / f"{phase}-browse-{width}.png", animations="disabled")
                    await dialog.get_by_role("button", name="资料子目录").click()
                    await dialog.get_by_role("button", name="选择此目录").click()
                    await expect(trigger).to_have_text("reference")
                    assert requested == ["C:/private", "C:/fixture/project", "C:/fixture/project", "C:/fixture/paper/reference"], requested
                    if phase != "before":
                        history = await page.evaluate("""() => JSON.parse(localStorage.getItem(
                          'lingnet:directories:v2:recent:codeyun-account%3A17') || '[]')""")
                        assert history == ["C:/fixture/paper/reference", "C:/fixture/project"], history
                        await trigger.click()
                        await address.fill("C:/fixture/late")
                        def is_late(message):
                            return parse_qs(urlsplit(message.url).query).get("path") == ["C:/fixture/late"]
                        try:
                            async with page.expect_request(is_late):
                                await address.press("Enter")
                            await page.keyboard.press("Escape")
                            await expect(form).to_have_count(0)
                            async with page.expect_response(is_late):
                                release_late.set()
                            await expect(trigger).to_have_text("reference")
                        finally:
                            release_late.set()
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_TURN_STYLE_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-turn-style"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    page = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce", has_touch=width == 390)
                    await intercept(page, chat_allowed=True, picker_tools=True)
                    await page.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    chat_button = page.get_by_role("button", name="AI 对话", exact=True)
                    await expect(chat_button).to_be_visible(timeout=30000)
                    if await chat_button.get_attribute("aria-pressed") != "true":
                        await chat_button.click()
                    trigger = page.get_by_title("定制本次提问的模式与偏好", exact=True)
                    await trigger.click(timeout=30000)
                    panel = page.locator('.turn-style-panel')
                    await expect(panel).to_be_visible()
                    await page.wait_for_timeout(200)
                    print(f"{phase} {width} default: {await panel.bounding_box()}")
                    await page.screenshot(path=folder / f"{phase}-default-{width}.png", animations="disabled")
                    await panel.get_by_role("radio", name="本会话").check()
                    await panel.get_by_role("radio", name="分析探讨").check()
                    await panel.get_by_role("slider", name="规划深度").press("End")
                    await panel.get_by_text("查看附加提示词").click()
                    await expect(panel.locator("pre")).to_contain_text("深度规划")
                    await expect(trigger).to_contain_text("探讨 · 2")
                    await page.wait_for_timeout(200)
                    print(f"{phase} {width} custom: {await panel.bounding_box()}")
                    await page.screenshot(path=folder / f"{phase}-custom-{width}.png", animations="disabled")
                    await trigger.click()
                    await expect(panel).to_be_hidden()
                    await trigger.click()
                    await expect(panel.locator("pre")).to_be_visible()
                    if phase.startswith("after"):
                        help_button = panel.get_by_role("button", name="说明").first
                        if width == 390:
                            await help_button.tap()
                        else:
                            await help_button.hover()
                        await expect(page.get_by_role("tooltip").get_by_text("每档对应具体行为要求", exact=False)).to_be_visible()
                        await help_button.press("Escape")
                        await expect(page.get_by_role("tooltip").get_by_text("每档对应具体行为要求", exact=False)).to_be_hidden()
                    await panel.get_by_role("button", name="规划深度恢复默认").click()
                    await expect(panel.get_by_role("slider", name="规划深度")).to_have_value("0.5")
                    await panel.get_by_role("button", name="恢复默认", exact=True).click()
                    await expect(trigger).to_contain_text("会话偏好")
                    await page.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_PICKER_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-session-picker"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1440, 390):
                    capture = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    await intercept(capture, chat_allowed=True, article_tools=True, picker_tools=True,
                                    panel_samples=phase.endswith("-panels"))
                    await capture.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    await expect(capture.get_by_text("概念解读", exact=True)).to_be_visible(timeout=30000)
                    chat_button = capture.get_by_role("button", name="AI 对话", exact=True)
                    if await chat_button.get_attribute("aria-pressed") != "true":
                        await chat_button.click()
                    await expect(capture.get_by_placeholder(re.compile("给 测试助手 发消息"))).to_be_visible(timeout=30000)
                    panel = capture.locator('[data-dock-tool="chat"]')
                    await expect(panel.get_by_text("引用回答", exact=True)).to_be_visible(timeout=30000)
                    if phase.endswith("-panels"):
                        await panel.get_by_role("button", name=re.compile(r"^用时")).click()
                        await expect(panel.get_by_text("fixture.txt", exact=True)).to_be_visible(timeout=30000)
                    selector = panel.get_by_role("combobox").first
                    await expect(selector).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-closed-{width}.png")
                    old_selector = panel.locator("header .el-select").first
                    await (old_selector if await old_selector.count() else selector).click()
                    await expect(capture.get_by_role("option", name=re.compile("既往论文讨论"))).to_be_visible()
                    await capture.wait_for_timeout(180)
                    await capture.screenshot(path=folder / f"{phase}-sessions-{width}.png")
                    await selector.press("Escape")
                    await panel.get_by_role("button", name="选择新会话类型", exact=True).click()
                    await expect(capture.get_by_role("menu").get_by_text("Codex", exact=True)).to_be_visible()
                    await capture.wait_for_timeout(180)
                    await capture.screenshot(path=folder / f"{phase}-types-{width}.png")
                    await capture.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_NAV_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-navigation"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1000, 390):
                    capture = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    await intercept(capture, article_nav=True)
                    await capture.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    await expect(capture.get_by_role("heading", name="示例论文", exact=True)).to_be_visible(timeout=30000)
                    await expect(capture.get_by_title("结论", exact=True)).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-heading-{width}.png")
                    await capture.get_by_role("link", name="跳到结论", exact=True).click()
                    await expect(capture.get_by_role("button", name="↩ 返回", exact=True)).to_be_visible()
                    await expect(capture.locator("#conclusion")).to_be_in_viewport()
                    await capture.screenshot(path=folder / f"{phase}-trail-{width}.png")
                    await capture.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_ARTICLE_TOOLS_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-article-tools"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1000, 390):
                    capture = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    await intercept(capture, chat_allowed=True, article_tools=True)
                    await capture.goto(BASE + PAPERS + "/sample", wait_until="commit")
                    await capture.get_by_text("概念解读", exact=True).click(timeout=30000)
                    await expect(capture.get_by_text("图内译文", exact=True)).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-article-{width}.png")
                    await capture.get_by_role("button", name="AI 对话", exact=True).click()
                    await expect(capture.get_by_placeholder(re.compile("给 测试助手 发消息"))).to_be_visible(timeout=30000)
                    await expect(capture.locator('[data-dock-tool="chat"]').get_by_text("引用回答", exact=True)).to_be_visible(timeout=30000)
                    await capture.screenshot(path=folder / f"{phase}-chat-{width}.png")
                    if width == 390:
                        await capture.get_by_role("button", name="关闭工具").click()
                    else:
                        await capture.get_by_role("button", name="AI 对话", exact=True).click()
                    await capture.locator("#body .qa-pin").click(timeout=30000)
                    await expect(capture.locator(".qa-pop").get_by_text("引用回答", exact=True)).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-quotes-{width}.png")
                    await capture.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_TOOLS_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-knowledge-tools"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1000, 390):
                    capture = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce")
                    await intercept(capture)
                    await capture.goto(BASE + PAPERS + "/pdf-sample", wait_until="commit")
                    await expect(capture.get_by_text("PDF 中文对照内容", exact=True)).to_be_visible(timeout=30000)
                    await capture.get_by_role("button", name="FAQ", exact=True).click()
                    await capture.get_by_role("button", name="论文为什么采用双栏？").click()
                    await expect(capture.get_by_text("译文", exact=True)).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-faq-{width}.png")
                    if width == 390:
                        await capture.get_by_role("button", name="关闭工具").click()
                    await capture.get_by_role("button", name="论文十问", exact=True).click()
                    await expect(capture.get_by_text("原文与译文", exact=True)).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-questions-{width}.png")
                    await capture.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("PAPER_READING_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "paper-reading-workspace"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1000, 390):
                    for paper, body in (("pdf-sample", "PDF 中文对照内容"), ("sample", "论文合成正文")):
                        capture = await browser.new_page(viewport={"width": width, "height": 780}, reduced_motion="reduce", service_workers="block")
                        await intercept(capture)
                        await capture.goto(BASE + PAPERS + "/" + paper, wait_until="commit")
                        await expect(capture.get_by_text(body, exact=True)).to_be_visible(timeout=30000)
                        if expect_workspace := os.environ.get("PAPER_READING_EXPECT_WORKSPACE"):
                            await expect(capture.locator("[data-react-workbench-dock]")).to_have_count(int(expect_workspace))
                        if paper == "pdf-sample":
                            await wait_for_pdf_canvas(capture)
                        await capture.screenshot(path=folder / f"{phase}-{paper}-{width}.png")
                        await capture.close()
                if os.environ.get("PAPER_READING_CAPTURE_ONLY"):
                    return
            page = await browser.new_page(viewport={"width": 1000, "height": 720})
            calls, readers = await intercept(page)
            await page.goto(BASE + PAPERS + "?c=fixture", wait_until="commit")
            title = page.get_by_role("link", name="回归测试论文")
            await expect(title).to_be_visible(timeout=30000)
            assert not readers, readers
            assert calls == [("GET", DISCOVERY, "group=mine")], calls

            await page.get_by_text("被引 1", exact=True).click()
            await expect(page.get_by_role("link", name="引用来源测试")).to_have_attribute("href", PAPERS + "/related")
            search = page.get_by_role("searchbox", name="搜索论文")
            await search.fill("no match")
            await expect(page.get_by_text("没有匹配的论文。")).to_be_visible()
            await search.fill("Fixture Author")
            await page.get_by_label("显示方式").select_option("table")
            await expect(page.get_by_role("table").get_by_role("link", name="回归测试论文")).to_be_visible()
            await page.get_by_label("显示方式").select_option("list")
            await page.get_by_role("button", name="移至引用文献").click()
            await expect(page.get_by_role("tab", name="我的论文 0")).to_be_visible()
            await page.get_by_role("tab", name="引用文献 1").click()
            await expect(title).to_be_visible()
            assert ("PUT", DISCOVERY + "/sample/membership", "") in calls

            await title.click()
            await expect(page.get_by_text("论文合成正文")).to_be_visible(timeout=30000)
            assert readers, "opening an article should load the separate reader"
            await page.get_by_role("button", name="目录", exact=True).click()
            await expect(page.get_by_role("link", name="引言", exact=True)).to_be_visible()
            assert not any(path.endswith("/pdf") for _, path, _ in calls), calls
            await page.get_by_role("link", name="← 论文库 · 测试合集").click()
            await expect(page).to_have_url(BASE + PAPERS + "?c=fixture")

            pdf_page = await browser.new_page(viewport={"width": 1000, "height": 720})
            pdf_calls, _ = await intercept(pdf_page)
            incompatible_chunks = []
            pdf_page.on("request", lambda request: incompatible_chunks.append(request.url)
                        if VUE.search(request.url) or TOOLS.search(request.url) else None)
            await pdf_page.goto(BASE + PAPERS + "/pdf-sample", wait_until="commit")
            await expect(pdf_page.locator("[data-react-workbench-dock]")).to_be_visible(timeout=30000)
            await expect(pdf_page.get_by_role("heading", name="PDF 版示例论文")).to_be_visible()
            await expect(pdf_page.get_by_role("link", name="示例作者")).to_have_attribute("href", "/paper-research/authors/fixture-author")
            await expect(pdf_page.get_by_text("PDF 中文对照内容", exact=True)).to_be_visible()
            await expect(pdf_page.get_by_role("link", name="原版 PDF")).to_have_attribute("href", re.compile("^blob:"))
            await wait_for_pdf_canvas(pdf_page)
            assert not incompatible_chunks, incompatible_chunks
            assert not any(path.endswith(("/html", "/chat/workdir", "/faq")) for _, path, _ in pdf_calls), pdf_calls
            await pdf_page.set_viewport_size({"width": 1000, "height": 380})
            await pdf_page.wait_for_function("""() => {
                const scroller = document.querySelector('.paper-src');
                return scroller?.scrollHeight > scroller?.clientHeight
                    && Math.abs(parseFloat(getComputedStyle(scroller, '::after').height) - scroller.clientHeight * 0.2) < 1;
            }""")
            await pdf_page.set_viewport_size({"width": 1000, "height": 720})
            await pdf_page.get_by_role("button", name="FAQ", exact=True).click()
            await expect(pdf_page.get_by_text("还没有精选问答。", exact=True)).to_be_visible()
            await expect(pdf_page.get_by_role("button", name="新增问答")).to_have_count(0)
            assert ("GET", "/api" + PAPERS + "/pdf-sample/faq", "") in pdf_calls
            await pdf_page.get_by_role("button", name="论文十问", exact=True).click()
            await expect(pdf_page.get_by_text("原文与译文", exact=True)).to_be_visible()
            await pdf_page.get_by_role("button", name="重新生成").click()
            await expect(pdf_page.get_by_text("重新生成失败：分析暂时不可用。当前内容已保留。", exact=True)).to_be_visible()
            await expect(pdf_page.get_by_text("原文与译文", exact=True)).to_be_visible()
            await pdf_page.get_by_role("button", name="重新生成").click()
            await expect(pdf_page.get_by_text("这是重新生成的回答。", exact=True)).to_be_visible()
            assert not incompatible_chunks, incompatible_chunks
            async with pdf_page.expect_response(lambda response: urlsplit(response.url).path.endswith("/chat/workdir")) as response:
                await pdf_page.get_by_role("button", name="AI 对话", exact=True).click()
            assert (await response.value).status == 403
            assert not incompatible_chunks, incompatible_chunks
            assert not await pdf_page.locator(".paper-src .ask-sel").count()
            await pdf_page.close()

            faq = await browser.new_page(viewport={"width": 1000, "height": 720})
            faq_calls, _ = await intercept(faq, edit_faq=True)
            await faq.goto(BASE + PAPERS + "/pdf-sample", wait_until="commit")
            await expect(faq.get_by_text("PDF 中文对照内容", exact=True)).to_be_visible(timeout=30000)
            await faq.get_by_role("button", name="FAQ", exact=True).click()
            await faq.get_by_role("button", name="新增问答", exact=True).click()
            await faq.get_by_label("问题", exact=True).fill("怎样核对论文？")
            editor = faq.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
            await editor.fill("逐段核对译文。")
            await faq.get_by_role("button", name="保存", exact=True).click()
            await expect(faq.get_by_role("button", name="怎样核对论文？")).to_be_visible()
            await expect(faq.get_by_text("逐段核对译文。", exact=True)).to_be_visible()
            await faq.get_by_role("button", name="编辑", exact=True).click()
            await faq.get_by_label("问题", exact=True).fill("如何核对论文？")
            await faq.get_by_role("button", name="保存修改", exact=True).click()
            await expect(faq.get_by_role("button", name="如何核对论文？")).to_be_visible()
            await faq.get_by_role("button", name="删除", exact=True).click()
            dialog = faq.get_by_role("dialog", name="删除 FAQ")
            await dialog.get_by_role("button", name="删除", exact=True).click()
            await expect(faq.get_by_role("button", name="如何核对论文？")).to_have_count(0)
            assert [method for method, path, _ in faq_calls if "/faq" in path and method != "GET"] == ["POST", "PUT", "DELETE"], faq_calls
            await faq.close()

            chat = await browser.new_page(viewport={"width": 1000, "height": 720})
            await intercept(chat, chat_allowed=True)
            await chat.goto(BASE + PAPERS + "/pdf-sample", wait_until="commit")
            await expect(chat.get_by_text("PDF 中文对照内容", exact=True)).to_be_visible(timeout=30000)
            chat_button = chat.get_by_role("button", name="AI 对话", exact=True)
            await chat_button.click()
            composer = chat.get_by_placeholder(re.compile("给 测试助手 发消息"))
            await expect(composer).to_be_visible(timeout=30000)
            await composer.fill("未发送的草稿")
            await chat_button.click()
            await expect(composer).to_be_hidden()
            await chat_button.click()
            await expect(composer).to_have_value("未发送的草稿")
            await chat_button.click()
            await select_text(chat.get_by_text("PDF 中文对照内容", exact=True))
            await chat.get_by_role("button", name="引用", exact=True).click()
            pdf_quote = chat.locator(".quote-item").filter(has_text="PDF 中文对照内容")
            await expect(pdf_quote.get_by_text("第 1 页", exact=True)).to_be_visible()
            await expect(composer).to_have_value("未发送的草稿")
            await chat.get_by_role("button", name="FAQ", exact=True).click()
            await chat.get_by_role("button", name="带来源的问答", exact=True).click()
            await chat.get_by_role("button", name="查看来源对话", exact=True).click()
            await expect(chat_button).to_have_attribute("aria-pressed", "true")
            await chat.wait_for_function("id => localStorage.getItem('codeyun.paperChat.session.pdf-sample') === 'claude-code/' + id",
                arg=SOURCE_SESSION)
            await chat.close()

            mobile_chat = await browser.new_page(viewport={"width": 390, "height": 780})
            await intercept(mobile_chat, chat_allowed=True)
            await mobile_chat.goto(BASE + PAPERS + "/pdf-sample", wait_until="commit")
            await expect(mobile_chat.get_by_text("PDF 中文对照内容", exact=True)).to_be_visible(timeout=30000)
            await mobile_chat.get_by_role("button", name="AI 对话", exact=True).click()
            mobile_composer = mobile_chat.get_by_placeholder(re.compile("给 测试助手 发消息"))
            await mobile_composer.fill("保留问题", timeout=30000)
            await mobile_chat.get_by_role("button", name="论文十问", exact=True).click()
            await expect(mobile_chat.get_by_text("原文与译文", exact=True)).to_be_visible()
            await mobile_chat.get_by_role("button", name="AI 对话", exact=True).click()
            await expect(mobile_composer).to_have_value("保留问题")
            await mobile_chat.get_by_role("button", name="关闭工具", exact=True).click()
            await expect(mobile_chat.get_by_text("PDF 中文对照内容", exact=True)).to_be_visible()
            await mobile_chat.close()

            picker_page = await browser.new_page(viewport={"width": 390, "height": 780})
            legacy_transcript = []
            chat_host = []
            picker_page.on("request", lambda request: legacy_transcript.append(request.url)
                          if re.search(r"/(?:MarkdownContent|ToolCard|ThinkingBlock|StickyPrompt|PromptRail)(?:-[^./]+)?\.(?:vue|js)(?:\?|$)", request.url) else None)
            picker_page.on("request", lambda request: chat_host.append(request.url)
                          if CHAT_HOST.search(request.url) or VUE.search(request.url) else None)
            await intercept(picker_page, chat_allowed=True, article_tools=True, picker_tools=True, panel_samples=True, directory_locked=True)
            history_requested = asyncio.Event()
            release_history = asyncio.Event()

            async def hold_history(route):
                query = parse_qs(urlsplit(route.request.url).query, keep_blank_values=True)
                assert query == {"offset": ["0"], "limit": ["50"], "q": ["C:/fixture/paper"], "ai": [""]}
                history_requested.set()
                await release_history.wait()
                await route.fallback()

            await picker_page.route(re.compile(r"/api/lingnet/admin/sessions/history\?"), hold_history)
            await picker_page.goto(BASE + PAPERS + "/sample", wait_until="commit")
            await expect(picker_page.get_by_text("概念解读", exact=True)).to_be_visible(timeout=30000)
            await picker_page.get_by_role("button", name="AI 对话", exact=True).click()
            try:
                await asyncio.wait_for(history_requested.wait(), timeout=30)
                assert not chat_host, chat_host
            finally:
                release_history.set()
            picker = picker_page.get_by_role("combobox", name="选择论文对话")
            await expect(picker).to_have_value("阅读问答", timeout=30000)
            transcript = picker_page.locator('[data-dock-tool="chat"]')
            await expect(transcript.locator(".lingnet-react-markdown").get_by_text("引用回答", exact=True)).to_be_visible()
            await transcript.locator(".assistant").filter(has_text="这是引用回答").click(button="right")
            message_menu = picker_page.get_by_role("menu", name="消息操作")
            await expect(message_menu.get_by_role("menuitem", name="存入 FAQ", exact=True)).to_be_visible()
            await picker_page.keyboard.press("Escape")
            await expect(message_menu).to_have_count(0)
            await transcript.locator("button.cwd").click()
            workdir = picker_page.get_by_role("dialog", name="工作目录")
            await expect(workdir.get_by_text("此会话的目录固定，换目录请新建会话")).to_be_visible()
            await expect(workdir.get_by_role("textbox", name="目录路径")).to_have_attribute("readonly", "")
            await expect(workdir.get_by_role("button", name="常用和最近目录")).to_be_disabled()
            await expect(workdir.get_by_role("button", name="浏览本机目录")).to_be_disabled()
            await picker_page.keyboard.press("Escape")
            await expect(workdir).to_have_count(0)
            assert any("/mountPaperReading" in url for url in chat_host), chat_host
            await transcript.get_by_role("button", name=re.compile(r"^用时")).click()
            await expect(transcript.locator(".lingnet-execution-step-host").get_by_text("fixture.txt", exact=True)).to_be_visible()
            assert not any(VUE.search(url) for url in chat_host), chat_host
            assert not legacy_transcript, legacy_transcript
            await picker.click()
            sessions = picker_page.get_by_role("listbox", name="论文对话")
            await expect(sessions.get_by_role("group", name="进行中")).to_be_visible()
            await expect(sessions.get_by_role("group", name="历史")).to_be_visible()
            await picker.fill("既往")
            await expect(sessions.get_by_role("option")).to_have_count(1)
            await picker.press("ArrowDown")
            await picker.press("Enter")
            await expect(picker).to_have_value("既往论文讨论")
            await picker_page.wait_for_function("id => localStorage.getItem('codeyun.paperChat.session.sample') === 'codex/' + id",
                arg=HISTORY_SESSION)
            await picker_page.get_by_role("button", name="选择新会话类型").press("ArrowDown")
            types = picker_page.get_by_role("menu", name="选择新会话类型")
            await expect(types.get_by_role("menuitemradio", name="DeepSeek")).to_be_disabled()
            await types.get_by_role("menuitemradio", name="测试助手").click()
            await picker_page.get_by_role("button", name="新建 测试助手 会话").click()
            await expect(picker).to_have_value("")
            await expect(picker).to_have_attribute("placeholder", "新会话")
            await picker_page.wait_for_function("localStorage.getItem('codeyun.paperChat.session.sample') === 'claude-code/'")
            await picker_page.close()

            no_backends = await browser.new_page(viewport={"width": 390, "height": 780})
            no_backends_host = []
            no_backends.on("request", lambda request: no_backends_host.append(request.url)
                           if CHAT_HOST.search(request.url) or VUE.search(request.url) else None)
            await intercept(no_backends, chat_allowed=True, article_tools=True, chat_backends_empty=True)
            async with no_backends.expect_response(re.compile(r"/api/lingnet/admin/sessions/history\?")) as history_response:
                await no_backends.goto(BASE + PAPERS + "/sample", wait_until="commit")
                await expect(no_backends.get_by_text("概念解读", exact=True)).to_be_visible(timeout=30000)
                chat_button = no_backends.get_by_role("button", name="AI 对话", exact=True)
                if await chat_button.get_attribute("aria-pressed") != "true":
                    await chat_button.click()
            assert (await history_response.value).ok
            await expect(no_backends.get_by_role("combobox", name="选择论文对话")).to_have_count(0)
            assert not no_backends_host, no_backends_host
            await no_backends.close()

            article = await browser.new_page(viewport={"width": 1000, "height": 780})
            article_legacy = []
            article.on("request", lambda request: article_legacy.append(request.url)
                       if VUE.search(request.url) or TOOLS.search(request.url) else None)
            article_calls, _ = await intercept(article, chat_allowed=True, article_tools=True, retry_image=True)
            await article.goto(BASE + PAPERS + "/sample", wait_until="commit")
            await article.get_by_role("button", name="加载失败，重试").click(timeout=30000)
            ocr = article.locator("#figure").get_by_text("图内译文", exact=True)
            await expect(ocr).to_be_visible()
            # The lazy explanation sits above the figure and moves it when it first renders.
            await expect(article.locator(".paper-explanation summary")).to_be_visible(timeout=30000)
            await ocr.hover()
            await expect(ocr).to_have_css("opacity", "0")
            await article.get_by_role("button", name="查看大图", exact=True).press("Enter")
            await expect(article.locator(".paper-zoom img")).to_have_attribute("src", re.compile("^blob:"))
            assert ("GET", "/api" + PAPERS + "/sample/html/assets/figure.svg", "full=1") in article_calls
            await article.locator(".paper-zoom img").click()

            explanation = article.locator(".paper-explanation")
            await explanation.get_by_text("概念解读", exact=True).click()
            await expect(explanation.get_by_text("正文", exact=True)).to_be_visible()
            await explanation.get_by_role("button", name="编辑", exact=True).click()
            await explanation.get_by_label("标题", exact=True).fill("更新后的解读")
            editor = article.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
            await editor.fill("更新后的解释。")
            await explanation.get_by_role("button", name="保存", exact=True).click()
            await expect(explanation.get_by_text("更新后的解读", exact=True)).to_be_visible()
            await expect(explanation.get_by_text("更新后的解释。", exact=True)).to_be_visible()
            await explanation.get_by_role("button", name="存入 FAQ", exact=True).click()
            await expect(explanation.get_by_role("button", name="存入 FAQ", exact=True)).to_have_count(0)
            await explanation.get_by_role("button", name="移除关联", exact=True).click()
            await expect(explanation).to_have_count(0)
            await article.get_by_role("button", name="FAQ", exact=True).click()
            await expect(article.get_by_role("button", name="更新后的解读", exact=True)).to_be_visible()
            assert not article_legacy, article_legacy

            await article.get_by_role("button", name="AI 对话", exact=True).click()
            await expect(article.get_by_placeholder(re.compile("给 测试助手 发消息"))).to_be_visible(timeout=30000)
            await article.get_by_role("button", name="AI 对话", exact=True).click()
            await select_text(article.locator('#body [data-lang="zh"]'))
            await article.get_by_role("button", name="引用", exact=True).click()
            article_quote = article.locator(".quote-item").filter(has_text="论文合成正文")
            await expect(article_quote.get_by_text("引言", exact=True)).to_be_visible()
            await article.get_by_role("button", name="AI 对话", exact=True).click()
            await article.locator("#body .qa-pin").click()
            quote = article.locator(".qa-pop")
            await expect(quote.get_by_text("引用回答", exact=True)).to_be_visible()
            await quote.get_by_role("button", name="在对话中打开").click()
            await expect(quote).to_have_count(0)
            await expect(article.get_by_role("button", name="AI 对话", exact=True)).to_have_attribute("aria-pressed", "true")
            await article.close()

            reading = await browser.new_page(viewport={"width": 1000, "height": 780})
            reading_errors = []
            reading.on("pageerror", lambda error: reading_errors.append(str(error)))
            reading.on("console", lambda message: reading_errors.append(message.text) if "synchronously unmount" in message.text else None)
            await intercept(reading, article_nav=True)
            await reading.goto(BASE + PAPERS + "/sample", wait_until="commit")
            await expect(reading.get_by_role("heading", name="示例论文", exact=True)).to_be_visible(timeout=30000)
            await expect(reading.get_by_text("示例大学", exact=True)).to_be_visible()
            author = reading.get_by_role("link", name="示例作者", exact=True)
            await expect(author).to_have_attribute("href", "/paper-research/authors/fixture-author")
            await expect(reading.get_by_text("被引 20", exact=True)).to_be_visible()
            await reading.get_by_role("link", name="[2]", exact=True).hover()
            card = reading.locator(".paper .tip.card")
            await expect(card.get_by_text("[2] 参考文献测试", exact=True)).to_be_visible()
            await expect(card.get_by_role("link", name="读原文")).to_have_attribute("href", PAPERS + "/sample/ref/2")
            await reading.keyboard.press("Escape")
            jump = reading.get_by_role("link", name="跳到结论", exact=True)
            before_y = (await jump.bounding_box())["y"]
            await jump.click()
            await expect(reading.locator("#conclusion")).to_be_in_viewport()
            await expect(reading.get_by_role("button", name=re.compile("第 1 步出发"))).to_be_visible()
            await reading.get_by_role("button", name="↩ 返回", exact=True).click()
            await expect(jump).to_be_in_viewport()
            assert abs((await jump.bounding_box())["y"] - before_y) < 2

            scroller = reading.locator(".paper-src")
            top = await scroller.evaluate("el => el.scrollTop")
            ruler = reading.locator(".paper-scroll-ruler")
            await ruler.get_by_role("button", name="跳到结论", exact=True).dispatch_event("wheel", {"deltaY": 80, "cancelable": True})
            assert await scroller.evaluate("el => el.scrollTop") == top + 80
            await ruler.get_by_role("button", name="跳到高亮", exact=True).click()
            await expect(reading.locator('mark[data-hl="nav-highlight"]')).to_be_in_viewport()
            await reading.wait_for_function("""() => {
                const scroller = document.querySelector('.paper-src');
                const top = scroller.getBoundingClientRect().top;
                const block = [...scroller.querySelectorAll('article > [id]')].find(node => node.getBoundingClientRect().bottom > top + 8);
                const saved = JSON.parse(localStorage.getItem('codehub.paperPos.sample'));
                return scroller.scrollTop > 100 && saved?.id === block?.id
                    && Math.abs(saved.off - (top - block.getBoundingClientRect().top)) < 2;
            }""")
            await reading.reload(wait_until="commit")
            await expect(reading.locator('mark[data-hl="nav-highlight"]')).to_be_in_viewport(timeout=15000)
            await scroller.evaluate("el => el.scrollTo(0, 0)")
            await reading.locator("#body").click(button="right")
            await reading.get_by_role("menuitemcheckbox", name="英文").click()
            await expect(reading.get_by_role("link", name="示例作者 Fixture Author")).to_be_visible()
            await expect(reading.get_by_text("Fixture University", exact=True)).to_be_visible()
            await ruler.get_by_role("button", name="跳到高亮", exact=True).click()
            await reading.locator('mark[data-hl="nav-highlight"]').click()
            note = reading.get_by_placeholder("写笔记（自动保存）")
            await note.fill("切页前最后一笔笔记")
            async with reading.expect_response(lambda response: response.request.method == "PUT" and urlsplit(response.url).path.endswith("/highlights/nav-highlight")) as saved:
                await reading.get_by_role("link", name="示例作者 Fixture Author").click()
            assert (await saved.value).ok
            await expect(reading).to_have_url(BASE + "/paper-research/authors/fixture-author")
            await expect(reading.locator(".paper-scroll-ruler, .jt-rail, .jt-back")).to_have_count(0)
            assert not reading_errors, reading_errors
            await reading.close()

            reference = await browser.new_page()
            reference_calls, reference_readers = await intercept(reference)
            legacy = []
            reference.on("request", lambda request: legacy.append(request.url) if VUE.search(request.url) else None)
            await reference.goto(BASE + PAPERS + "/sample/ref/2", wait_until="commit")
            await expect(reference.get_by_role("heading", name="[2] 参考文献测试")).to_be_visible(timeout=30000)
            await expect(reference.get_by_role("link", name="原版 PDF")).to_have_attribute("href", re.compile("^blob:"))
            await wait_for_pdf_canvas(reference)
            assert not reference_readers and not legacy, (reference_readers, legacy)
            assert not any(path.endswith("/zh") for _, path, _ in reference_calls), reference_calls
            await reference.get_by_role("link", name="← 返回论文").click()
            await expect(reference.get_by_text("论文合成正文")).to_be_visible(timeout=30000)

            denied = await browser.new_page()
            denied_calls, denied_readers = await intercept(denied, allowed=False)
            await denied.goto(BASE + PAPERS + "/sample/ref/2", wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_readers, (denied_calls, denied_readers)
            await denied.goto(BASE + PAPERS + "/pdf-sample", wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_readers, (denied_calls, denied_readers)
            await denied.goto(BASE + PAPERS + "/sample", wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_readers, (denied_calls, denied_readers)
        finally:
            await browser.close()
    print("paper filters, membership, lazy reading, deep links and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
