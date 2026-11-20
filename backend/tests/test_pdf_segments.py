from concurrent.futures import ThreadPoolExecutor
import hashlib

import pymupdf
import pytest
from fastapi import HTTPException
from sqlmodel import Session

from backend.core.library.pdf_segments import PdfSegmentPolicy, PdfSegmentStore
from backend.core.library import pdf_reading
from backend.tests.test_pdf_bookshelf_sharing import _engine, _seed_shared_shelf


def make_book(tmp_path):
    source = tmp_path / "book.pdf"
    with pymupdf.open() as pdf:
        for number in range(1, 13):
            page = pdf.new_page(width=300 + number, height=400)
            page.insert_text((30, 50), f"Original global page {number}")
            if number == 7:
                page.set_rotation(90)
        pdf.save(source)
    return source


def test_lazy_blocks_preserve_page_content_and_rotation(tmp_path):
    source = make_book(tmp_path)
    before = source.read_bytes()
    store = PdfSegmentStore(tmp_path / "assets", policy=PdfSegmentPolicy(target_bytes=10**8, max_pages=4))
    parts = store.prepare(source, "revision-a", 12, 7)
    assert [(p["start"], p["end"]) for p in parts] == [(5, 8)]
    assert len(list(store.root.glob("*.pdf"))) == 1  # The rest of the book was not split.
    with pymupdf.open(source) as original, pymupdf.open(parts[0]["path"]) as segment:
        for local in range(4):
            a, b = original[4 + local], segment[local]
            assert a.get_text() == b.get_text()
            assert a.rotation == b.rotation
            assert a.rect == b.rect
            assert a.get_pixmap().samples == b.get_pixmap().samples
    assert source.read_bytes() == before


def test_capacity_limit_adapts_and_marks_an_intrinsically_oversized_page(tmp_path):
    source = make_book(tmp_path)
    store = PdfSegmentStore(tmp_path / "assets", policy=PdfSegmentPolicy(target_bytes=10**8, max_bytes=900, max_pages=4))
    parts = store.prepare(source, "revision-a", 12, 7)
    assert parts[0]["start"] == 5 and parts[-1]["end"] == 8
    for part in parts:
        assert part["size_bytes"] <= 900 or part["start"] == part["end"] and part["oversized_page"]
    tiny = PdfSegmentStore(tmp_path / "tiny", policy=PdfSegmentPolicy(target_bytes=10**8, max_bytes=1, max_pages=4))
    assert all(p["oversized_page"] and p["start"] == p["end"] for p in tiny.prepare(source, "a", 12, 7))


def test_concurrent_readers_share_atomic_assets_and_eviction_regenerates(tmp_path):
    source = make_book(tmp_path)
    store = PdfSegmentStore(tmp_path / "assets", policy=PdfSegmentPolicy(target_bytes=10**8, max_pages=4), max_cache_bytes=1)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: store.prepare(source, "revision-a", 12, 7), range(4)))
    assert len({str(parts[0]["path"]) for parts in results}) == 1
    digest = hashlib.sha256(results[0][0]["path"].read_bytes()).hexdigest()
    store.prepare(source, "revision-a", 12, 11)  # Budget evicts the inactive previous block.
    assert not results[0][0]["path"].exists()
    regenerated = store.prepare(source, "revision-a", 12, 7)
    assert hashlib.sha256(regenerated[0]["path"].read_bytes()).hexdigest() == digest
    assert not list(store.root.glob("*.tmp"))


def test_manifest_and_segments_enforce_existing_book_permissions(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_reading, "_ensure_pdf_metadata", lambda *_: None)
    with Session(_engine()) as session:
        owner, viewer, outsider, document, _ = _seed_shared_shelf(session)
        document.source_entry_id = "codeyun-pdf-store"
        document.size_bytes = 145 * 1024**2
        document.metadata_json = {"page_count": 542}
        session.add(document); session.commit()
        manifest = pdf_reading.get_pdf_reading_manifest(101, session, viewer)
        assert manifest["mode"] == "segments"
        assert 1 <= manifest["block_pages"] <= 32
        assert manifest["target_bytes"] == 256 * 1024
        for user in [outsider, None]:
            with pytest.raises(HTTPException):
                pdf_reading.get_pdf_reading_manifest(101, session, user)
            with pytest.raises(HTTPException):
                pdf_reading.get_pdf_reading_segments(101, 30, session, user)


def test_policy_uses_book_density_and_rejects_invalid_pages(tmp_path):
    policy = PdfSegmentPolicy()
    assert policy.page_span(145 * 1024**2, 542) == 1
    assert policy.page_span(1024, 500) == 32
    assert policy.page_span(10**9, 1) == 1
    source = make_book(tmp_path)
    with pytest.raises(ValueError):
        PdfSegmentStore(tmp_path / "assets").prepare(source, "a", 12, 13)


def test_cached_segment_if_range_remains_partial_across_reads(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.routes.library import pdf_documents
    source = make_book(tmp_path)
    store = PdfSegmentStore(tmp_path / "assets", policy=PdfSegmentPolicy(target_bytes=10**8, max_pages=4))
    def materialize(*_):
        return store.prepare(source, "a", 12, 7)[0]["path"]
    monkeypatch.setattr(pdf_reading, "get_pdf_reading_segment_content", materialize)
    app = FastAPI()
    @app.get("/segment")
    def serve():
        return pdf_documents.get_pdf_reading_segment_content(1, 5, 8, "a", None, None)
    client = TestClient(app)
    first = client.get("/segment")
    path = materialize()
    before = path.stat().st_mtime_ns
    again = client.get("/segment", headers={"Range": "bytes=200-399", "If-Range": first.headers["etag"]})
    assert again.status_code == 206
    assert again.content == first.content[200:400]
    assert again.headers["etag"] == first.headers["etag"]
    assert path.stat().st_mtime_ns == before
