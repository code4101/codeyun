from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.web_content import web_outline
from backend.core.web_content import reading as reading_web
from backend.core.web_content.reading import (
    ReadingWebError,
    _absolutize_markdown_links,
    normalize_article_source_url,
    read_webpage_article,
)


def test_normalize_github_blob_url_to_raw_content():
    assert normalize_article_source_url(
        "https://github.com/ruanyf/weekly/blob/master/docs/issue-419.md"
    ) == "https://raw.githubusercontent.com/ruanyf/weekly/master/docs/issue-419.md"
    assert normalize_article_source_url("https://example.com/article") == "https://example.com/article"


def test_read_webpage_article_keeps_markdown_and_resolves_relative_links(monkeypatch):
    requested: list[str] = []

    def fake_fetch(url: str):
        requested.append(url)
        return (
            "# 科技周刊第419期\n\n[往期](issue-418.md)\n\n![图](images/cover.png)",
            "https://raw.githubusercontent.com/ruanyf/weekly/master/docs/issue-419.md",
            "text/plain; charset=utf-8",
        )

    monkeypatch.setattr(reading_web, "fetch_public_html", fake_fetch)
    result = read_webpage_article(
        "https://github.com/ruanyf/weekly/blob/master/docs/issue-419.md"
    )

    assert requested == [
        "https://raw.githubusercontent.com/ruanyf/weekly/master/docs/issue-419.md"
    ]
    assert result["title"] == "科技周刊第419期"
    assert result["format"] == "markdown"
    assert "https://raw.githubusercontent.com/ruanyf/weekly/master/docs/issue-418.md" in result["content"]
    assert "https://raw.githubusercontent.com/ruanyf/weekly/master/docs/images/cover.png" in result["content"]
    assert result["truncated"] is False


def test_absolutize_markdown_links_keeps_anchors_and_absolute_urls():
    markdown = "[锚点](#part) [站点](https://example.org/a) [相对](guide.md)"
    assert _absolutize_markdown_links(markdown, "https://example.org/docs/article.md") == (
        "[锚点](#part) [站点](https://example.org/a) "
        "[相对](https://example.org/docs/guide.md)"
    )


def test_read_web_article_endpoint_returns_reader_payload(monkeypatch):
    monkeypatch.setattr(
        web_outline,
        "read_webpage_article",
        lambda _url: {
            "url": "https://example.org/article",
            "final_url": "https://example.org/article",
            "title": "示例文章",
            "format": "markdown",
            "content": "# 示例文章\n\n正文",
            "truncated": False,
        },
    )
    app = FastAPI()
    app.include_router(web_outline.router, prefix="/api/web-outline")

    response = TestClient(app).post(
        "/api/web-outline/read",
        json={"url": "https://example.org/article"},
    )

    assert response.status_code == 200
    assert response.json()["title"] == "示例文章"
    assert response.json()["format"] == "markdown"


def test_read_web_article_endpoint_reports_unavailable_source(monkeypatch):
    def fail(_url: str):
        raise ReadingWebError("此公开网页暂时无法读取")

    monkeypatch.setattr(web_outline, "read_webpage_article", fail)
    app = FastAPI()
    app.include_router(web_outline.router, prefix="/api/web-outline")

    response = TestClient(app).post(
        "/api/web-outline/read",
        json={"url": "https://example.org/unavailable"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "此公开网页暂时无法读取"
