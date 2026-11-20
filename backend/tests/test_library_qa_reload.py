from backend.core.library import pdf_storage, storage as library_storage
"""Real PDF reads and Q&A replacement share providers without starting OCR."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading
import ast
import pymupdf
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from backend.models import (User, PdfDocument, PdfUserState, PdfBookshelfPlacement,
    PdfLibraryBookshelf, ResourceAccessGrant, LibraryQaConversation)
from backend.core.library import pdf_reading, pdf_ocr, pdf_outline, pdf_search, reader_qa
from backend.core.access.auth import get_current_active_user
from backend.db import get_session
from backend.core.services.reload_policy import LOCAL_APIS
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware

PREFIX = '/api/library-qa'

@pytest.fixture
def host(tmp_path, monkeypatch):
    path = tmp_path / 'book.pdf'
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40,40), 'Test page')
        pdf.set_toc([[1, 'Chapter', 1]])
        pdf.save(path)
    monkeypatch.setattr(pdf_reading, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(pdf_storage, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(library_storage, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(pdf_ocr, 'pdf_ocr_cache_directory', lambda *args: tmp_path / 'ocr')
    monkeypatch.setattr(pdf_ocr, 'recognize_pdf_page', lambda *a, **kw: pytest.fail('read must never start OCR'))
    engine = create_engine(f"sqlite:///{tmp_path / 'qa.sqlite'}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine, tables=[m.__table__ for m in (User, PdfDocument, PdfUserState,
        PdfBookshelfPlacement, PdfLibraryBookshelf, ResourceAccessGrant, LibraryQaConversation)])
    with Session(engine, expire_on_commit=False) as session:
        owner = User(id=1, username='owner', hashed_password='test')
        other = User(id=2, username='other', hashed_password='test')
        doc = PdfDocument(id=1, numeric_id=1, owner_user_id=1, title='Book',
            source_entry_id=pdf_reading.PDF_HOSTED_ENTRY_ID, source_absolute_path=str(path),
            metadata_json={'page_count': 1})
        session.add_all([owner, other, doc]); session.commit()
    actor = [owner]; lifecycle = []
    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append('start'); yield; lifecycle.append('stop')
    app = FastAPI(lifespan=lifespan)
    def db_session():
        with Session(engine) as session: yield session
    app.dependency_overrides[get_session] = db_session
    app.dependency_overrides[get_current_active_user] = lambda: actor[0]
    spec = next(s for s in LOCAL_APIS if s.prefix == PREFIX)
    original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding='utf-8')
    source = tmp_path / spec.source; source.parent.mkdir(parents=True)
    source.write_text(original, encoding='utf-8')
    module = LocalApiReload(app, tmp_path, spec)
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, app=app, source=source, original=original, module=module,
            actor=actor, owner=owner, other=other, engine=engine, path=path, lifecycle=lifecycle)
    assert lifecycle == ['start', 'stop']
    engine.dispose()


def revised(source):
    return source.replace('context = load_reading_context(payload, session, current_user)',
        "context = load_reading_context(payload, session, current_user)\n    context['warnings'].append('new adapter')")


def test_real_pdf_readers_keep_permissions_and_never_start_ocr(host, monkeypatch):
    from backend.api.routes.library import pdf_documents
    monkeypatch.setattr(pdf_documents, 'get_settings', pdf_reading.get_settings)
    with Session(host.engine) as session:
        doc = session.get(PdfDocument, 1)
        with pdf_reading._materialize_pdf_for_metadata(session, doc) as materialized:
            assert materialized == host.path and materialized.is_file()
        assert isinstance(pdf_documents._pdf_page_preview_cache_path(doc, 1), Path)
        assert pdf_reading.get_pdf_outline(1, session, host.owner)['entries'][0]['title'] == 'Chapter'
        assert pdf_documents.get_pdf_outline(1, session, host.owner) == pdf_reading.get_pdf_outline(1, session, host.owner)
        assert pdf_reading.get_pdf_reading_pages(1, 1, 1, session, host.owner) == [dict(page=1, available=False, blocks=[])]
        assert pdf_reading.search_pdf_document(1, 'test', 1, 1, 0, session, host.owner)['hits'] == []
        for read in [lambda: pdf_reading.get_pdf_outline(1,session,host.other),
                     lambda: pdf_reading.get_pdf_reading_pages(1,1,1,session,host.other),
                     lambda: pdf_reading.search_pdf_document(1,'test',1,1,0,session,host.other)]:
            with pytest.raises(HTTPException) as e: read()
            assert e.value.status_code == 403
        with pytest.raises(HTTPException) as e:
            pdf_reading.get_pdf_reading_pages(1,1,25,session,host.owner)
        assert e.value.status_code == 422


def test_new_answer_failure_recovery_and_conversation_cas(host):
    payload = {'resource_type':'pdf','resource_id':'1','question':'Explain this'}
    c = host.client
    first = c.post(PREFIX+'/ask', json=payload)
    assert first.status_code == 200 and first.json()['sources'] == []
    schema = host.app.openapi(); cache = pdf_outline._read_outline.cache_info()
    scope = {'resource_type':'pdf','resource_id':'1'}
    saved = c.put(PREFIX+'/conversation',json={**scope,'turns':[{'role':'user','content':'hello'}]})
    assert saved.status_code == 200 and saved.json()['revision'] == 1
    host.source.write_text(revised(host.original),encoding='utf-8')
    new = c.post(PREFIX+'/ask',json=payload)
    assert 'new adapter' in new.json()['context']['warnings']
    assert pdf_outline._read_outline.cache_info().hits > cache.hits
    assert host.app.openapi() == schema
    assert c.get(PREFIX+'/conversation',params=scope).json()['revision'] == 1
    assert c.put(PREFIX+'/conversation',json=scope).status_code == 409
    host.source.write_text('invalid python !!!',encoding='utf-8')
    assert c.post(PREFIX+'/ask',json=payload).json() == new.json()
    assert host.module.describe()['state'] == 'rejected'
    host.actor[0] = host.other
    assert c.post(PREFIX+'/ask',json=payload).status_code == 403
    host.actor[0] = host.owner
    host.source.write_text(host.original+'\n# recovery\n',encoding='utf-8')
    assert 'new adapter' not in c.post(PREFIX+'/ask',json=payload).json()['context']['warnings']
    assert host.module.describe()['state'] == 'active' and host.lifecycle == ['start']


def test_inflight_answer_finishes_once_with_old_context(host, monkeypatch):
    entered, release = threading.Event(), threading.Event(); calls = []
    original = reader_qa.answer_question
    def answer(context,*args,**kwargs):
        calls.append(context)
        entered.set(); assert release.wait(10)
        return original(context,*args,**kwargs)
    monkeypatch.setattr(reader_qa,'answer_question',answer)
    # Rebuild a generation importing the patched shared function before the request.
    host.source.write_text(host.original+'\n# blocked test\n',encoding='utf-8')
    payload = {'resource_type':'pdf','resource_id':'1','question':'Explain'}
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(host.client.post,PREFIX+'/ask',json=payload)
        try:
            assert entered.wait(5)
            host.source.write_text(revised(host.original),encoding='utf-8'); host.module.refresh()
        finally: release.set()
        response = pending.result()
    assert response.status_code == 200 and len(calls) == 1
    assert 'new adapter' not in response.json()['context']['warnings']
    assert 'new adapter' in host.client.post(PREFIX+'/ask',json=payload).json()['context']['warnings']
    assert len(calls) == 2 and host.lifecycle == ['start']


def test_read_providers_and_qa_do_not_import_http_handlers():
    from backend.core.library import rich_text_reading
    from backend.api.routes.library import library_qa
    for module in [rich_text_reading,pdf_reading,library_qa]:
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding='utf-8'))):
            if isinstance(node,ast.ImportFrom): assert not (node.module or '').startswith('backend.api')
