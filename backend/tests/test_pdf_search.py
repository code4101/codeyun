import json
from types import SimpleNamespace

from backend.core.library import pdf_ocr, pdf_search


def test_search_scopes_paragraph_boundaries_coverage_and_pagination(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_ocr, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    source = tmp_path / "source.pdf"
    source.write_bytes(b"not read by search")
    folder = pdf_ocr.pdf_ocr_cache_directory(source, "revision")
    folder.mkdir(parents=True)
    def save(page, lines, groups):
        (folder / f"{page}.json").write_text(json.dumps({
            "lines": [{"line_id":str(i),"text":text} for i,text in enumerate(lines)],
            "layout":{"blocks":[{"line_ids":ids} for ids in groups]},
        }), encoding="utf-8")
    save(1, ["惟", "海", "下一段"], [["0","1"],["2"]])
    save(3, ["惟海" * 60], [["0"]])
    result = pdf_search.search_pdf_ocr(source, "revision", "惟海", 1, 5)
    assert result["total"] == 61 and len(result["hits"]) == 50
    assert result["indexed_pages"] == 2 and result["scope_pages"] == 5
    assert [{k:p[k] for k in ("page", "count")} for p in result["pages"]] == [{"page": 1, "count": 1}, {"page": 3, "count": 60}]
    assert result["hits"][0]["page"] == 1
    assert result["hits"][1]["occurrence"] == 0
    assert pdf_search.search_pdf_ocr(source,"revision","海下一",1,5)["total"] == 0
    assert pdf_search.search_pdf_ocr(source,"revision","惟海",1,2)["total"] == 1
    more = pdf_search.search_pdf_ocr(source,"revision","惟海",1,5,50)
    assert len(more["hits"]) == 11 and more["hits"][0]["occurrence"] == 49
    assert len(list(folder.glob("*.search.json"))) == 2
    assert pdf_search.search_pdf_ocr(source,"different","惟海",1,5)["indexed_pages"] == 0
    # Newly recognized pages and changed layouts become searchable without restarting.
    save(1,["替换文字"],[["0"]])
    assert pdf_search.search_pdf_ocr(source,"revision","替换",1,1)["total"] == 1

    save(4, ["惟海"], [["0"]])
    all_pages = pdf_search.search_pdf_ocr(source, "revision", "惟海", 1, 5)
    assert [{k:p[k] for k in ("page", "count")} for p in all_pages["pages"]] == [{"page": 3, "count": 60}, {"page": 4, "count": 1}]
    assert all(hit["page"] == 3 for hit in all_pages["hits"])
    assert pdf_search.search_pdf_ocr(source, "revision", "惟海", 4, 4)["hits"][0]["occurrence"] == 0

    assert all_pages["pages"][-1]["snippet"] == "惟海"


def test_pdf_text_routes_enforce_view_access(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool
    from sqlmodel import SQLModel, Session, create_engine

    from backend.api.routes.library.pdf_documents import router
    from backend.core.access.auth import get_optional_current_user_from_token
    from backend.core.library import pdf_storage
    from backend.core.library.storage import PDF_HOSTED_ENTRY_ID
    from backend.db import get_session
    from backend.models import PdfBookshelfPlacement, PdfDocument, ResourceAccessGrant, User

    settings = SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(pdf_ocr, "get_settings", lambda: settings)
    monkeypatch.setattr(pdf_storage, "get_settings", lambda: settings)
    source = tmp_path / "fixture.pdf"
    source.write_bytes(b"%PDF fixture")
    cache = pdf_ocr.pdf_ocr_cache_directory(source, "fixture")
    cache.mkdir(parents=True)
    (cache / "1.json").write_text(json.dumps({
        "lines": [{"line_id": "1", "text": "可检索的正文"}],
        "layout": {"version": pdf_ocr.LAYOUT_VERSION,
                   "blocks": [{"kind": "paragraph", "line_ids": ["1"], "text": "可检索的正文"}]},
    }), encoding="utf-8")

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine, tables=[model.__table__ for model in (
        User, PdfDocument, PdfBookshelfPlacement, ResourceAccessGrant,
    )])
    app = FastAPI()
    app.include_router(router, prefix="/api/pdf-documents")
    actor = None

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_optional_current_user_from_token] = lambda: actor
    try:
        with Session(engine) as session:
            owner = User(id=1, username="search-owner", hashed_password="fixture", is_active=True)
            outsider = User(id=2, username="search-outsider", hashed_password="fixture", is_active=True)
            session.add_all([owner, outsider, PdfDocument(numeric_id=7, owner_user_id=1,
                source_entry_id=PDF_HOSTED_ENTRY_ID, source_absolute_path=str(source),
                content_hash="fixture", metadata_json={"page_count": 1})])
            session.commit()
            session.refresh(owner)
            session.refresh(outsider)

        with TestClient(app) as client:
            url = "/api/pdf-documents/7/search"
            reading_url = "/api/pdf-documents/7/reading-pages"
            stats_url = "/api/pdf-documents/7/ocr-text-stats"
            reading_params = {"start": 1, "end": 1}
            params = {"q": "正文", "start": 1, "end": 1}
            assert client.get(url, params=params).status_code == 403
            assert client.get(reading_url, params=reading_params).status_code == 403
            assert client.get(stats_url).status_code == 403
            actor = outsider
            assert client.get(url, params=params).status_code == 403
            assert client.get(reading_url, params=reading_params).status_code == 403
            assert client.get(stats_url).status_code == 403
            actor = owner
            response = client.get(url, params=params)
            reading = client.get(reading_url, params=reading_params)
            assert response.status_code == 200, response.text
            assert response.json()["hits"][0]["snippet"] == "可检索的正文"
            assert reading.status_code == 200, reading.text
            assert reading.json()[0]["blocks"][0]["text"] == "可检索的正文"
            stats = client.get(stats_url)
            assert stats.status_code == 200, stats.text
            assert stats.json() == {"characters": 6, "recognized_pages": 1}

            with Session(engine) as session:
                session.add(ResourceAccessGrant(resource_type="pdf", resource_id="7",
                    subject_type="anonymous", subject_key="anonymous", role="viewer"))
                session.commit()
            actor = None
            shared = client.get(url, params=params)
            assert shared.status_code == 200, shared.text
            assert shared.json() == response.json()
            reading_shared = client.get(reading_url, params=reading_params)
            assert reading_shared.status_code == 200, reading_shared.text
            assert reading_shared.json() == reading.json()
            shared_stats = client.get(stats_url)
            assert shared_stats.status_code == 200, shared_stats.text
            assert shared_stats.json() == stats.json()
    finally:
        engine.dispose()
