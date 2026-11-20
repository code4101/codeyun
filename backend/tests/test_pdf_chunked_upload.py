from pathlib import Path
import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.api.routes.library import pdf_documents
from backend.core.library import pdf_uploads
from backend.models import User


def _request_with_body(body: bytes) -> Request:
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request({"type": "http", "method": "PUT", "path": "/"}, receive)


def test_chunked_pdf_upload_stays_below_proxy_limit_and_is_user_scoped(tmp_path, monkeypatch):
    def temp_root(name: str):
        target = tmp_path / name
        target.mkdir(parents=True, exist_ok=True)
        return target

    monkeypatch.setattr(pdf_uploads, "codeyun_temp_root", temp_root)
    owner = User(id=7, username="owner", hashed_password="test")
    other_user = User(id=8, username="other", hashed_password="test")
    content = b"%PDF-1.7\n" + b"x" * (pdf_documents.PDF_UPLOAD_CHUNK_BYTES + 17)
    upload = pdf_documents.create_pdf_upload_session(
        pdf_documents.PdfUploadSessionCreateRequest(
            filename="book.pdf",
            size_bytes=len(content),
        ),
        current_user=owner,
    )

    first = asyncio.run(pdf_documents.append_pdf_upload_chunk(
        upload.upload_id,
        _request_with_body(content[:pdf_documents.PDF_UPLOAD_CHUNK_BYTES]),
        offset=0,
        current_user=owner,
    ))
    second = asyncio.run(pdf_documents.append_pdf_upload_chunk(
        upload.upload_id,
        _request_with_body(content[pdf_documents.PDF_UPLOAD_CHUNK_BYTES:]),
        offset=first.received_bytes,
        current_user=owner,
    ))

    assert upload.chunk_size == 512 * 1024
    assert second.received_bytes == len(content)
    _metadata, _metadata_path, content_path = pdf_documents._load_pdf_upload_session(
        upload.upload_id,
        owner,
    )
    assert content_path.read_bytes() == content
    with pytest.raises(HTTPException) as error:
        pdf_documents._load_pdf_upload_session(upload.upload_id, other_user)
    assert error.value.status_code == 404


def test_chunked_pdf_upload_rejects_wrong_offset(tmp_path, monkeypatch):
    def temp_root(name: str):
        target = tmp_path / name
        target.mkdir(parents=True, exist_ok=True)
        return target

    monkeypatch.setattr(pdf_uploads, "codeyun_temp_root", temp_root)
    owner = User(id=7, username="owner", hashed_password="test")
    upload = pdf_documents.create_pdf_upload_session(
        pdf_documents.PdfUploadSessionCreateRequest(filename="book.pdf", size_bytes=12),
        current_user=owner,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(pdf_documents.append_pdf_upload_chunk(
            upload.upload_id,
            _request_with_body(b"%PDF-"),
            offset=3,
            current_user=owner,
        ))
    assert error.value.status_code == 409


def test_hosted_copy_accepts_completed_chunk_file_with_part_suffix(tmp_path, monkeypatch):
    hosted_root = tmp_path / "hosted"
    hosted_root.mkdir()
    from backend.core.library import pdf_storage
    monkeypatch.setattr(pdf_storage, "_hosted_pdf_root", lambda _user_id: hosted_root)
    owner = User(id=7, username="owner", hashed_password="test")
    content_path = tmp_path / "completed-upload.part"
    content_path.write_bytes(b"%PDF-1.7\nchunked upload")

    hosted_path, size_bytes, content_hash = pdf_documents._copy_pdf_to_hosted_storage(
        content_path,
        owner,
    )

    assert Path(hosted_path).parent == hosted_root
    assert hosted_path.endswith(f"{content_hash}.pdf")
    assert size_bytes == content_path.stat().st_size
    assert pdf_documents.Path(hosted_path).read_bytes() == content_path.read_bytes()
