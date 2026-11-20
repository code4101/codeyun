import base64, io, json
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from backend.core.video import study as video_study
from backend.api.routes.video.video_study import router
from backend.core.access.auth import get_current_user_from_token


def test_keyframes_persist_link_subtitles_and_isolate_owners(tmp_path, monkeypatch):
 monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
 vid='BV17C4P6CE5f';root=video_study.study_directory(vid);root.mkdir(parents=True)
 (root/'media.json').write_text(json.dumps({'title':'Video','duration':100}))
 (root/'subtitles.json').write_text(json.dumps({'source':'test','segments':[{'start':5,'end':10,'text':'Caption'}]}))
 app=FastAPI();app.include_router(router,prefix='/api/video-study');client=TestClient(app)
 url=f'/api/video-study/{vid}/keyframes'
 assert client.get(url).status_code==401
 owner=SimpleNamespace(id=1)
 app.dependency_overrides[get_current_user_from_token]=lambda:owner
 blob=io.BytesIO();Image.new('RGB',(160,90),'red').save(blob,'JPEG')
 image='data:image/jpeg;base64,'+base64.b64encode(blob.getvalue()).decode()
 assert client.post(url,json={'action':'create','time':101,'image':image}).status_code==422
 assert client.post(url,json={'action':'create','time':6,'image':'data:image/jpeg;base64,bad'}).status_code==422
 r=client.post(url,json={'action':'create','time':6,'image':image}).json()['items'][0]
 assert r['subtitle']=='Caption' and r['sentence_start']==5
 assert client.get(r['image_url']).headers['content-type']=='image/jpeg'
 assert client.get(r['image_url'].replace(vid,'BV1234567890')).status_code==403
 owner.id=2
 assert client.get(url).json()['items']==[]
 assert client.post(url,json={'action':'delete','frame_id':r['id']}).status_code==422
 owner.id=1
 assert client.post(url,json={'action':'update','frame_id':r['id'],'note':'Remember'}).json()['items'][0]['note']=='Remember'
 assert client.get(url).json()['items'][0]['note']=='Remember'
 assert client.post(url,json={'action':'delete','frame_id':r['id']}).json()['items']==[]
 assert client.get(r['image_url']).status_code==404
