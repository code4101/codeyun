"""Public OCR adapter updates preserve token authority and running inference."""
import base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from backend.core.access.service_tokens import create_service_access_token, update_service_access_token
from backend.core.ocr import preview
from backend.core.runtime import ocr_service
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session
from backend.api.routes.runtime import services
from backend.api.routes.runtime import cluster_services


def test_ocr_hot_update_preserves_inflight_token_authority_and_cleanup(tmp_path, monkeypatch):
    spec = next(s for s in LOCAL_APIS if s.source.endswith('/service_ocr.py'))
    original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding='utf-8')
    source = tmp_path / spec.source
    source.parent.mkdir(parents=True)
    source.write_text(original, encoding='utf-8')
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    entered, release = threading.Event(), threading.Event()
    paths = []
    fail = [False]
    runtime = {'pid': 9876, 'loaded': True}

    def infer(path, *, shape_type, options):
        paths.append(Path(path))
        assert paths[-1].read_bytes() == b'image'
        if options.get('wait'):
            entered.set()
            assert release.wait(10)
        if fail[0]:
            raise preview.OcrPreviewError('inference unavailable')
        return {'engine': 'test-engine', 'shape_type': shape_type, 'shape_count': 0, 'document': {}}

    monkeypatch.setattr(preview, 'run_paddle_ocr_preview', infer)
    monkeypatch.setattr(ocr_service, 'get_ocr_service_status', lambda: runtime)
    def forbidden_reset(*args, **kwargs):
        raise AssertionError('adapter update must not reset the runtime')
    monkeypatch.setattr(ocr_service, 'reset_ocr_service', forbidden_reset)
    with Session(engine) as session:
        token = create_service_access_token(session, label='test')
        restricted = create_service_access_token(session, label='status', scopes=['services.ocr:status'])
        app = FastAPI()
        app.include_router(services.control_router, prefix='/api/service-control')
        controls = list(app.routes)
        app.dependency_overrides[get_session] = lambda: session
        module = LocalApiReload(app, tmp_path, spec)
        app.add_middleware(LocalApiReloadMiddleware, modules=[module])
        headers = {'Authorization': 'Bearer ' + token['plaintext_value']}
        body = {'image': base64.b64encode(b'image').decode(), 'options': {}}
        with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(client.post, spec.prefix + '/predict', headers=headers,
                                  json={**body, 'options': {'wait': True}})
            try:
                assert entered.wait(10)
                revised = original.replace('"ok": True,', '"ok": True, "revision": 2,')
                assert revised != original
                source.write_text(revised, encoding='utf-8')
                status = client.get(spec.prefix + '/status', headers=headers)
                assert status.json() == {'ok': True, 'revision': 2, 'service': runtime}
                assert module.error is None
            finally:
                release.set()
            assert 'revision' not in pending.result(timeout=10).json()
            assert not paths[-1].exists()
            assert client.post(spec.prefix + '/predict', headers=headers, json=body).json()['revision'] == 2
            assert not paths[-1].exists()
            source.write_text(revised + '\nraise RuntimeError("bad update")', encoding='utf-8')
            assert client.get(spec.prefix + '/status', headers=headers).json()['revision'] == 2
            assert module.describe()['state'] == 'rejected'
            assert client.post(spec.prefix + '/predict', json=body).status_code == 401
            assert client.post(spec.prefix + '/predict', json=body,
                               headers={'Token': restricted['plaintext_value']}).status_code == 403
            assert client.post(spec.prefix + '/predict', headers=headers, json={'image': '!!!'}).status_code == 400
            fail[0] = True
            assert client.post(spec.prefix + '/predict', headers=headers, json=body).status_code == 503
            assert all(not p.exists() for p in paths)
            source.write_text(original, encoding='utf-8')
            assert client.get(spec.prefix + '/status', headers=headers).json() == {'ok': True, 'service': runtime}
            assert module.error is None
            update_service_access_token(session, token['id'], enabled=False)
            assert client.get(spec.prefix + '/status', headers=headers).status_code == 403
            assert all(r in app.routes for r in controls)
            assert cluster_services.management is services.management
            assert cluster_services.management.reset_ocr is services.management.reset_ocr
            assert client.post('/api/service-control/ocr/reset').status_code == 401
    engine.dispose()
