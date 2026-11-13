"""PDF 版面解析、引用归并与翻译缓存的回归测试。

这些测试聚焦会影响论文阅读器输出的真实结构，不复制 PyMuPDF 的逐行实现。
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pymupdf

from backend.core.paper_research import paper_library, paper_translation, pdf_html


def _text_line(page: int, x: float, y: float, text: str, x1: float | None = None, size: float = 9) -> pdf_html.TextLine:
    return pdf_html.TextLine(
        page_index=page,
        rect=pdf_html.Rect(x, y, x1 if x1 is not None else x + 180, y + 10),
        text=text,
        size=size,
        bold=False,
        block_index=0,
        line_index=0,
    )


def test_caption_and_two_column_reading_order():
    assert pdf_html._caption_kind(_text_line(0, 10, 10, "Table1: Results")) == "table"
    assert pdf_html._caption_kind(_text_line(0, 10, 10, "Table 9. After switching ...", size=10)) is None

    page = pdf_html.Rect(0, 0, 600, 800)
    regions = [
        pdf_html.Region(0, "p", pdf_html.Rect(50, 220, 280, 260), "left bottom"),
        pdf_html.Region(0, "p", pdf_html.Rect(320, 100, 550, 140), "right top"),
        pdf_html.Region(0, "p", pdf_html.Rect(50, 100, 280, 140), "left top"),
        pdf_html.Region(0, "p", pdf_html.Rect(320, 220, 550, 260), "right bottom"),
    ]
    ordered = pdf_html._reading_order(regions, page)
    assert [region.text for region in ordered] == [
        "left top", "left bottom", "right top", "right bottom",
    ]


def test_reference_grouping_preserves_cross_column_continuation_order():
    page_rects = [pdf_html.Rect(0, 0, 600, 800), pdf_html.Rect(0, 0, 600, 800)]
    lines = [
        _text_line(0, 55, 700, "[1] Author, A. A complete first reference."),
        _text_line(0, 65, 50, "It continues at the top of the next column."),
        _text_line(0, 55, 740, "[2] Author, B. A second reference."),
        _text_line(1, 307, 60, "[3] Author, C. A third reference."),
    ]
    refs = pdf_html._split_references(lines, page_rects)
    assert [item["n"] for item in refs] == [1, 2, 3]
    assert "next column" in refs[0]["text"]
    assert refs[1]["text"].endswith("second reference.")


def test_real_pdf_title_bbox_and_vector_figure_are_parsed(tmp_path):
    pdf_path = tmp_path / "synthetic.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((50, 52), "A Synthetic Paper", fontsize=18)
        page.insert_text((50, 95), "Abstract", fontsize=12)
        page.insert_text((50, 120), "This paper demonstrates local PDF layout parsing.", fontsize=9)
        page.draw_rect(pymupdf.Rect(60, 210, 180, 290), color=(0, 0, 0), width=1)
        page.draw_rect(pymupdf.Rect(240, 210, 360, 290), color=(0, 0, 0), width=1)
        page.insert_text((60, 315), "Figure 1: Two nearby vector panels.", fontsize=8)
        pdf.set_metadata({"title": "A Synthetic Paper"})
        pdf.save(pdf_path)

    doc, stats = pdf_html.analyze_pdf(pdf_path, tmp_path / "assets")
    title = next(block for block in doc["blocks"] if block["t"] == "title")
    assert title["en"] == "A Synthetic Paper"
    assert title["pdf"]["bbox"]["h"] < 100
    assert stats["figures"] == 1
    figure = next(block for block in doc["blocks"] if block["t"] == "fig")
    assert figure["tag"].lower().startswith("figure 1")
    assert (tmp_path / "assets" / figure["imgs"][0]).is_file()


def test_translation_cache_skips_repeated_and_chinese_content(tmp_path, monkeypatch):
    monkeypatch.setattr(paper_translation, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(paper_translation, "_resource_arguments", lambda: {
        "provider_id": "custom-openai", "base_url": "https://example.test/v1",
        "api_key": "test", "extra_providers": (), "model": paper_translation.TRANSLATION_MODEL,
    })
    calls = []

    def fake_chat(**kwargs):
        calls.append(kwargs)
        payload = json.loads(kwargs["messages"][0]["content"])
        return {"content": json.dumps({
            "translations": [{"id": item["id"], "zh": f"译文：{item['source']}"} for item in payload],
        }, ensure_ascii=False)}

    monkeypatch.setattr(paper_translation, "chat_with_provider", fake_chat)

    def document():
        return {"blocks": [
            {"id": "title", "t": "title", "en": "Reasoning with code execution.", "zh": None},
            {"id": "p1", "t": "p", "en": "这是一个已经存在的中文段落。", "zh": None},
            {"id": "r1", "t": "ref", "en": "Reference text is not translated.", "zh": None},
        ]}

    first = document()
    first_stats = paper_translation.translate_document(first)
    second = document()
    second_stats = paper_translation.translate_document(second)

    assert first_stats["ai_items"] == 1
    assert second_stats["ai_items"] == 0
    assert second_stats["cache_hits"] == 1
    assert calls[0]["model"] == "gpt-6-luna"
    assert "temperature" not in calls[0]
    assert first["blocks"][1]["zh"] == "这是一个已经存在的中文段落。"
    assert first["blocks"][2]["zh"] is None
    cache = json.loads((tmp_path / "cache" / "paper-translation-v1.json").read_text(encoding="utf-8"))
    assert len(cache["items"]) == 1


def test_existing_html_is_preserved_and_force_rebuild_is_cached(tmp_path, monkeypatch):
    key = "demo"
    sources = tmp_path / key / "sources"
    html_dir = sources / "paper_html"
    html_dir.mkdir(parents=True)
    (sources / "paper.pdf").write_bytes(b"%PDF-1.7 synthetic")
    (sources / "paper.meta.json").write_text('{"title":"Synthetic"}', encoding="utf-8")
    original = {"blocks": [{"id": "sentinel", "t": "p", "en": "keep"}]}
    (html_dir / "doc.json").write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(paper_library, "paper_dir", lambda _key: tmp_path / _key)

    existing = pdf_html.build_paper_html(key)
    assert existing["status"] == "existing"
    assert json.loads((html_dir / "doc.json").read_text(encoding="utf-8")) == original

    parsed = {"blocks": [{"id": "title", "t": "title", "en": "Synthetic", "zh": None}]}
    monkeypatch.setattr(pdf_html, "analyze_pdf", lambda *args, **kwargs: (parsed, {"warnings": []}))
    monkeypatch.setattr(paper_translation, "translate_document", lambda doc: {
        "total": 1, "translated": 1, "cache_hits": 0, "ai_items": 1, "batches": 1,
    })
    monkeypatch.setattr(paper_translation, "translation_complete", lambda doc: True)

    built = pdf_html.build_paper_html(key, force=True)
    cached = pdf_html.build_paper_html(key)
    assert built["status"] == "built"
    assert cached["status"] == "cached"
    assert json.loads((html_dir / "doc.json").read_text(encoding="utf-8"))["blocks"][0]["id"] == "title"
