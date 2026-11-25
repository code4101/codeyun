"""Verify React calendar summary grids using synthetic diary data."""

import asyncio
from datetime import datetime
from pathlib import Path
from runpy import run_path

from playwright.async_api import async_playwright, expect


fixture = run_path(str(Path(__file__).with_name("notesCenter.browser.py")))
BASE, PATH, attach = (fixture[key] for key in ("BASE", "PATH", "attach"))
SUMMARY_API = "**/api/notes/query-program/calendar-summary"
MEMOS_API = "**/api/notes/calendar/year-month-memos"


async def attach_summary_data(page):
    await attach(page)
    timestamp = int(datetime.now().replace(day=15, hour=12, minute=0, second=0).timestamp())
    note = {
        "id": 991, "version": 1, "weight": 3, "title": "汇总样例一", "can_edit": False,
        "created_at": timestamp, "updated_at": timestamp, "start_at": timestamp, "custom_fields": [],
        "private_level": 0, "note_form": "book",
    }
    extra = {**note, "id": 992, "title": "汇总样例二", "start_at": timestamp + 60}
    saved = {"memos": {}, "year_titles": {}}
    more = asyncio.Event()
    requests = []

    async def summary(route):
        assert route.request.headers.get("authorization") == "Bearer diary-fixture"
        buckets = []
        for item in route.request.post_data_json["buckets"]:
            if not (item["start_at"] <= timestamp <= item["end_at"]):
                buckets.append({"key": item["key"], "nodes": [], "total_nodes": 0})
                continue
            if item.get("exclude_ids"):
                requests.append(item)
                await more.wait()
                nodes = [extra]
            else:
                nodes = [note]
            buckets.append({"key": item["key"], "nodes": nodes, "total_nodes": 2})
        await route.fulfill(json={"buckets": buckets, "nodes": [], "total_nodes": 2})

    async def memos(route):
        if route.request.method == "PUT":
            assert route.request.headers.get("authorization") == "Bearer diary-fixture"
            saved.update(route.request.post_data_json)
        await route.fulfill(json=saved)

    await page.route(SUMMARY_API, summary)
    await page.route(MEMOS_API, memos)
    return more, requests


async def choose_scale(page, scale):
    await page.get_by_role("radiogroup", name="日历视图").get_by_role("radio", name=scale, exact=True).check()


async def verify_toolbar(page):
    month = page.get_by_label("选择月份")
    initial = await month.input_value()
    await month.fill("2005-12")
    await page.get_by_role("button", name="下个月", exact=True).click()
    await expect(month).to_have_value("2006-01")
    await page.get_by_role("button", name="今天", exact=True).click()
    await expect(month).to_have_value(initial)

    await choose_scale(page, "年")
    year = page.get_by_label("选择年份")
    await year.fill("2005")
    await year.press("Enter")
    await page.get_by_role("button", name="下一年", exact=True).click()
    await expect(year).to_have_value("2006")
    await year.fill(initial[:4])
    await year.press("Enter")
    await expect(year).to_have_value(initial[:4])

    limit = page.get_by_title("双击编辑显示条数")
    original_limit = await limit.inner_text()
    await limit.dblclick()
    edit = page.get_by_role("textbox", name="显示条数")
    await expect(edit).to_be_focused()
    await edit.fill("7")
    await edit.press("Escape")
    await expect(limit).to_have_text(original_limit)
    await expect(limit).to_be_focused()
    await limit.press("Enter")
    await edit.fill("7")
    await edit.press("Enter")
    await expect(limit).to_have_text("7")
    await limit.dblclick()
    await edit.fill(original_limit)
    await edit.press("Enter")
    await expect(limit).to_have_text(original_limit)


async def verify_year(page, more, requests):
    await choose_scale(page, "年")
    calendar = page.locator(".calendar-summary-layout .year-container")
    original_button = page.get_by_role("button", name="汇总样例一", exact=False)
    original = calendar.get_by_role("button", name="汇总样例一", exact=False)
    await expect(original).to_be_visible(timeout=30000)
    await expect(calendar.locator(".year-month-row")).to_have_count(12)
    await expect(calendar.get_by_text("1/2 个节点")).to_be_visible()
    await expect(page.locator(".calendar-summary-layout .el-loading-mask")).to_be_hidden()

    resizer = calendar.get_by_role("separator", name="调整月份标题列宽度")
    await resizer.press("ArrowRight")
    await expect(resizer).to_have_attribute("aria-valuenow", "126")
    box = await resizer.bounding_box()
    await page.mouse.move(box["x"] + 2, box["y"] + 10)
    await page.mouse.down()
    await page.mouse.move(box["x"] + 22, box["y"] + 10, steps=4)
    await page.mouse.up()
    await expect(resizer).to_have_attribute("aria-valuenow", "146")
    await resizer.dblclick(position={"x": 2, "y": 12})
    await expect(resizer).to_have_attribute("aria-valuenow", "118")

    header = calendar.locator(".year-summary-heading")
    await header.get_by_role("button", name="写标题").dblclick()
    title = header.get_by_role("textbox", name="年标题")
    await expect(title).to_be_focused()
    await title.fill("年度阅读记录")
    await title.press("Enter")
    saved = header.get_by_role("button", name="年度阅读记录")
    await expect(saved).to_be_visible()
    await saved.dblclick()
    await title.fill("不应保存的草稿")
    await title.press("Escape")
    await expect(saved).to_be_visible()

    month = calendar.locator(".year-month-row").filter(has=original_button)
    await month.get_by_role("button", name="写总结").dblclick()
    memo = month.get_by_role("textbox", name="阅读日记、总结")
    await expect(memo).to_be_focused()
    await memo.fill("本月阅读总结")
    await memo.press("Control+Enter")
    await expect(month.get_by_role("button", name="本月阅读总结")).to_be_visible()

    load_more = month.get_by_role("button", name="+1", exact=True)
    await load_more.click()
    await expect(load_more).to_be_disabled()
    more.set()
    await expect(month.get_by_role("button", name="汇总样例二", exact=False)).to_be_visible()
    await expect(original).to_be_visible()
    await expect(calendar.get_by_text("2/2 个节点")).to_be_visible()
    assert [str(note_id) for note_id in requests[0]["exclude_ids"]] == ["991"], requests
    assert requests[0]["limit"] == 1, requests


async def verify_scale_drilldown(page):
    await choose_scale(page, "卷")
    picker = page.get_by_label("选择分卷")
    current_volume = await picker.input_value()
    alternate_volume = await picker.locator("option").first.get_attribute("value")
    assert alternate_volume and alternate_volume != current_volume
    await picker.select_option(alternate_volume)
    await expect(picker).to_have_value(alternate_volume)
    await picker.select_option(current_volume)
    await expect(picker).to_have_value(current_volume)
    volume = page.locator(".calendar-summary-layout .volume-container")
    await expect(volume.get_by_role("button", name="汇总样例一")).to_be_visible(timeout=30000)
    await expect(volume.get_by_role("button", name="年度阅读记录")).to_be_visible()
    await volume.locator(".volume-month-label").first.click()
    await expect(page.locator(".calendar-month-grid")).to_be_visible()

    await choose_scale(page, "纪")
    era = page.locator(".calendar-summary-layout .era-container")
    complete_year = era.locator(".era-year-item").filter(has_text="汇总样例一")
    await expect(complete_year.get_by_role("button", name="汇总样例一")).to_be_visible(timeout=30000)
    await complete_year.locator(".era-year-button").click()
    annual = page.locator(".calendar-summary-layout .year-container")
    await expect(annual.get_by_role("button", name="年度阅读记录")).to_be_visible()
    await expect(annual.get_by_role("button", name="本月阅读总结")).to_be_visible()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        more = None
        try:
            page = await browser.new_page(viewport={"width": 1180, "height": 800})
            more, requests = await attach_summary_data(page)
            await page.goto(BASE + PATH, wait_until="commit")
            await expect(page.locator(".calendar-month-grid")).to_be_visible(timeout=30000)
            await verify_toolbar(page)
            await verify_year(page, more, requests)
            await verify_scale_drilldown(page)
        finally:
            if more is not None:
                more.set()
            await browser.close()
    print("React calendar toolbar, summary grids, editing, resizing and incremental loads passed")


if __name__ == "__main__":
    asyncio.run(main())
