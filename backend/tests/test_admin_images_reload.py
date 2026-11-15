from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine
import pytest
from backend.models import NoteNode
from backend.core.access.auth import get_current_user_from_token
from backend.core.resources import image_management as images
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session

PREFIX='/api/admin/images'

@pytest.fixture
def host(tmp_path,monkeypatch):
    pictures=tmp_path/'pictures';pictures.mkdir()
    Image.new('RGB',(8,8),'red').save(pictures/'used.png')
    Image.new('RGBA',(8,8),'blue').save(pictures/'orphan.png')
    (pictures/'broken.png').write_bytes(b'not an image')
    monkeypatch.setattr(images,'ATTACHMENTS_ABS_PATH',str(pictures))
    index_calls=[]
    def index(session,filenames,**kwargs):
        index_calls.append((set(filenames),kwargs));return {f:17 for f in filenames}
    monkeypatch.setattr(images,'attachment_device_file_ids',index)
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    SQLModel.metadata.create_all(engine,tables=[NoteNode.__table__])
    actor=SimpleNamespace(is_active=True,is_superuser=True)
    with Session(engine) as session:
        note=NoteNode(id='n',user_id=1,content='<img src="/static/uploads/used.png">',updated_at=100)
        session.add(note);session.commit()
        app=FastAPI();app.dependency_overrides[get_current_user_from_token]=lambda:actor
        app.dependency_overrides[get_session]=lambda:session
        spec=next(s for s in LOCAL_APIS if s.prefix==PREFIX)
        original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
        source=tmp_path/spec.source;source.parent.mkdir(parents=True);source.write_text(original,encoding='utf-8')
        module=LocalApiReload(app,tmp_path,spec)
        app.add_middleware(LocalApiReloadMiddleware,modules=[module])
        with TestClient(app) as client:
            yield SimpleNamespace(client=client,app=app,actor=actor,pictures=pictures,source=source,
                original=original,module=module,session=session,note=note,index_calls=index_calls)
    engine.dispose()


def changed(source):
    return source.replace('return image_management.delete_orphan_images(request=request)',
        'return dict(image_management.delete_orphan_images(request=request), revision=2)')


def test_real_preview_confirm_and_references_keep_contract(host):
    c=host.client
    data=c.get(PREFIX+'/orphans').json()
    assert {r['filename'] for r in data['orphans']}=={'orphan.png','broken.png'}
    assert all(r['device_file_id']==17 for r in data['orphans'])
    assert host.index_calls[0][1]=={'ensure_missing':True}
    before=(host.pictures/'orphan.png').read_bytes()
    response=c.post(PREFIX+'/optimize-preview',json={'filename':'orphan.png'})
    assert response.status_code==200 and response.json()['preview_url'].startswith('data:image/jpeg;base64,')
    assert (host.pictures/'orphan.png').read_bytes()==before
    assert not list(host.pictures.glob('*.tmp'))
    for endpoint,filename in [('optimize-confirm','orphan.png'),('optimize-confirm-with-db','used.png')]:
        r=c.post(PREFIX+'/'+endpoint,json={'filename':filename})
        assert r.status_code==200
        result=r.json();assert result['new_filename']==filename.replace('.png','.jpg')
        if endpoint.endswith('with-db'):assert result['db_updates']==0
        assert not (host.pictures/filename).exists()
        with Image.open(host.pictures/result['new_filename']) as converted:assert converted.format=='JPEG'
    host.session.refresh(host.note)
    assert 'used.png' in host.note.content and host.note.updated_at==100


def test_invalid_and_decode_failure_preserve_files(host):
    for endpoint in ('optimize-preview','optimize-confirm','optimize-confirm-with-db'):
        assert host.client.post(PREFIX+'/'+endpoint,json={'filename':'../outside.png'}).status_code==400
        assert host.client.post(PREFIX+'/'+endpoint,json={'filename':'absent.png'}).status_code==404
        response=host.client.post(PREFIX+'/'+endpoint,json={'filename':'broken.png'})
        assert response.status_code==500
        assert 'processing failed' in response.json()['detail'] or 'Optimization failed' in response.json()['detail']
    assert (host.pictures/'broken.png').read_bytes()==b'not an image'
    assert not list(host.pictures.glob('*.tmp'))


def test_updated_deletion_failure_recovery_and_auth(host):
    host.source.write_text(changed(host.original),encoding='utf-8')
    r=host.client.post(PREFIX+'/delete',json={'filenames':['orphan.png','../outside','absent']})
    assert r.json()['revision']==2 and r.json()['deleted_count']==1
    assert len(r.json()['errors'])==2
    host.source.write_text('invalid python !!!',encoding='utf-8')
    assert host.client.post(PREFIX+'/delete',json={'filenames':[]}).json()['revision']==2
    assert host.module.describe()['state']=='rejected'
    host.actor.is_superuser=False
    assert host.client.post(PREFIX+'/delete',json={'filenames':['used.png']}).status_code==400
    assert (host.pictures/'used.png').exists()
    host.actor.is_superuser=True;host.actor.is_active=False
    assert host.client.get(PREFIX+'/orphans').status_code==400
    host.actor.is_active=True
    host.source.write_text(host.original+'\n# recover\n',encoding='utf-8')
    assert 'revision' not in host.client.post(PREFIX+'/delete',json={'filenames':[]}).json()
    assert host.module.describe()['state']=='active'
    host.app.dependency_overrides.pop(get_current_user_from_token)
    assert host.client.post(PREFIX+'/delete',json={'filenames':['used.png']}).status_code==401


def test_inflight_overwrite_finishes_once(host,monkeypatch):
    entered,release=threading.Event(),threading.Event();calls=[]
    original=images.confirm_image_optimization
    def confirm(request):
        calls.append(request.filename);entered.set();assert release.wait(10)
        return original(request)
    monkeypatch.setattr(images,'confirm_image_optimization',confirm)
    with ThreadPoolExecutor() as pool:
        request=pool.submit(host.client.post,PREFIX+'/optimize-confirm',json={'filename':'orphan.png'})
        try:
            assert entered.wait(5)
            host.source.write_text(changed(host.original),encoding='utf-8')
            assert host.client.post(PREFIX+'/delete',json={'filenames':[]}).json()['revision']==2
        finally:release.set()
        assert request.result().json()['new_filename']=='orphan.jpg'
    assert calls==['orphan.png']
    assert (host.pictures/'orphan.jpg').exists() and not (host.pictures/'orphan.png').exists()


@pytest.mark.parametrize('endpoint',['optimize-confirm','optimize-confirm-with-db'])
def test_failed_encoding_reclaims_partial_temp_and_keeps_original(host,monkeypatch,endpoint):
    original=(host.pictures/'orphan.png').read_bytes()
    def broken_save(self,path,**kw):
        Path(path).write_bytes(b'partial image')
        raise OSError('encoding failed')
    monkeypatch.setattr(Image.Image,'save',broken_save)
    response=host.client.post(PREFIX+'/'+endpoint,json={'filename':'orphan.png'})
    assert response.status_code==500 and 'encoding failed' in response.json()['detail']
    assert (host.pictures/'orphan.png').read_bytes()==original
    assert not (host.pictures/'orphan.jpg').exists()
    assert not list(host.pictures.glob('*.tmp'))
