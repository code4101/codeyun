from io import BytesIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.routes.personal_data.author_resume import router
from backend.core.access.auth import get_current_user_from_token
from backend.models import User


def client_for(*, superuser: bool | None):
    app = FastAPI()
    app.include_router(router, prefix='/api/admin')
    if superuser is not None:
        app.dependency_overrides[get_current_user_from_token] = lambda: User(
            id=1, username='reader', hashed_password='unused',
            is_superuser=superuser, is_active=True,
        )
    return TestClient(app)


def test_guest_cannot_read_resume_or_photo():
    response = client_for(superuser=None).get('/api/admin/author-resume')
    assert response.status_code == 401
    assert 'experiences' not in response.text
    assert 'data:image' not in response.text


def test_regular_user_cannot_read_resume_or_photo():
    response = client_for(superuser=False).get('/api/admin/author-resume')
    assert response.status_code == 400  # Existing superuser dependency contract.
    assert 'experiences' not in response.text
    assert 'data:image' not in response.text


def test_superuser_receives_private_uncached_resume():
    response = client_for(superuser=True).get('/api/admin/author-resume')
    assert response.status_code == 200
    content = response.json()
    for lane in ('experiences', 'thoughts'):
        assert content[lane]
        assert all(row['startDate'] and row['endDate'] for row in content[lane])
    starts = {row['id']: row for row in content['experiences']}
    for item in ('college', 'college-year-2', 'college-year-3', 'college-year-4'):
        assert starts[item]['startDate'] == starts[item]['endDate']
    assert content['portrait'].startswith('data:image/jpeg;base64,')
    assert response.headers['cache-control'] == 'private, no-store'
    assert response.headers['vary'] == 'Authorization'


LATEX_API = '/api/admin/author-resume/latex'
RESUME_API = '/api/admin/author-resume'
EDIT_MEITU = RESUME_API + '/entries/experience/meitu'


@pytest.fixture
def resume_path(tmp_path, monkeypatch):
    path = tmp_path / 'author-resume' / 'resume.json'
    monkeypatch.setattr('backend.api.routes.personal_data.author_resume.resume_document_path', lambda: path)
    return path


@pytest.mark.parametrize(('superuser', 'status'), [(None, 401), (False, 400)])
def test_only_superuser_can_edit_resume(resume_path, superuser, status):
    res = client_for(superuser=superuser).patch(EDIT_MEITU, json={
        'startDate': '2015', 'endDate': '2015', 'body': 'Edited',
    })
    assert res.status_code == status
    assert not resume_path.exists()


def test_resume_edit_persists_date_and_body(resume_path):
    initial = client_for(superuser=True).get(RESUME_API).json()
    assert not resume_path.exists()
    res = client_for(superuser=True).patch(EDIT_MEITU, json={
        'startDate': '2015/03/14', 'endDate': '2015/03/14', 'body': '第一段\n\n第二段',
    })
    assert res.status_code == 200
    assert res.headers['cache-control'] == 'private, no-store'
    updated = res.json()
    assert updated['startDate'] == updated['endDate'] == '2015/3/14'
    assert updated['paragraphs'] == ['第一段', '第二段']
    assert resume_path.is_file()
    persisted = client_for(superuser=True).get(RESUME_API).json()
    initial['experiences'] = [updated if row['id'] == 'meitu' else row for row in initial['experiences']]
    assert persisted == initial


@pytest.mark.parametrize('patch', [
    {'startDate': '2015/2/29', 'endDate': '2015/3', 'body': 'Invalid day'},
    {'startDate': '2015/3/13', 'endDate': '2015/3/12', 'body': 'Reversed range'},
    {'startDate': '2015/4/1', 'endDate': '2015/3', 'body': 'Reversed month'},
    {'startDate': '2015', 'endDate': '2015', 'body': '   '},
    {'startDate': '2015', 'body': 'Missing end'},
    {'startDate': '2015', 'endDate': None, 'body': 'Missing end'},
])
def test_invalid_resume_edit_does_not_write(resume_path, patch):
    assert client_for(superuser=True).patch(EDIT_MEITU, json=patch).status_code == 422
    assert not resume_path.exists()


def test_month_end_preserves_precision(resume_path):
    response = client_for(superuser=True).patch(EDIT_MEITU, json={
        'startDate': '2015/03/14', 'endDate': '2015/03', 'body': 'Worked during March.',
    })
    assert response.status_code == 200
    assert response.json()['endDate'] == '2015/3'


def test_resume_markdown_and_private_image_round_trip(resume_path):
    image = BytesIO()
    Image.new('RGB', (2, 2), 'blue').save(image, format='PNG')
    image_bytes = image.getvalue()
    endpoint = RESUME_API + '/images'
    upload = {'file': ('photo.png', image_bytes, 'image/png')}
    assert client_for(superuser=None).post(endpoint, files=upload).status_code == 401
    assert client_for(superuser=False).post(endpoint, files=upload).status_code == 400
    admin = client_for(superuser=True)
    result = admin.post(endpoint, files=upload)
    assert result.status_code == 201
    url = result.json()['url']
    assert admin.post(endpoint, files=upload).json()['url'] == url
    assert client_for(superuser=None).get(url).status_code == 401
    assert client_for(superuser=False).get(url).status_code == 400
    downloaded = admin.get(url)
    assert downloaded.content == image_bytes
    assert downloaded.headers['content-type'] == 'image/png'
    assert downloaded.headers['cache-control'] == 'private, no-store'

    markdown = f'**实习记录**\n\n![照片]({url})\n\n```txt\n第一行\n\n第三行\n```'
    payload = {'startDate': '2015/3/13', 'endDate': '2015/3/23', 'body': markdown}
    assert admin.patch(EDIT_MEITU, json=payload).status_code == 200
    entries = admin.get(RESUME_API).json()['experiences']
    assert '\n\n'.join(next(row for row in entries if row['id'] == 'meitu')['paragraphs']) == markdown


def test_resume_image_requires_actual_raster_content(resume_path):
    response = client_for(superuser=True).post(RESUME_API + '/images', files={
        'file': ('fake.png', b'not a bitmap', 'image/png'),
    })
    assert response.status_code == 422
    assert not (resume_path.parent / 'images').exists()


@pytest.mark.parametrize('suffix', ['', '/2015/pages/1', '/2015/pages/1?size=preview', '/2015/source'])
@pytest.mark.parametrize(('superuser', 'status'), [(None, 401), (False, 400)])
def test_latex_catalog_and_assets_are_private(superuser, status, suffix):
    assert client_for(superuser=superuser).get(LATEX_API + suffix).status_code == status


def test_latex_catalog_and_assets(tmp_path, monkeypatch):
    monkeypatch.setattr('backend.api.routes.personal_data.author_resume.latex_archive_root', lambda: tmp_path)
    old = tmp_path / '2015'
    old.mkdir()
    (old / 'page-1.png').write_bytes(b'example PNG')
    (old / 'page-1.preview.webp').write_bytes(b'example WebP')
    (old / 'template.tex').write_text(r'\section{Education}', encoding='utf-8')
    middle = tmp_path / '2017'
    middle.mkdir()
    (middle / 'page-1.png').write_bytes(b'example PNG')

    client = client_for(superuser=True)
    catalog = client.get(LATEX_API)
    assert catalog.status_code == 200
    versions = {item['id']: item for item in catalog.json()}
    assert list(versions) == ['2015', '2017', 'later']
    assert versions['2015']['pages'] == [1]
    assert versions['2015']['sourceName'] == 'template.tex'
    assert versions['2017']['pages'] == [1]
    assert versions['2017']['sourceName'] is None
    page = client.get(LATEX_API + '/2015/pages/1')
    source = client.get(LATEX_API + '/2015/source')
    assert page.headers['content-type'] == 'image/png'
    assert page.content == b'example PNG'
    preview = client.get(LATEX_API + '/2015/pages/1?size=preview')
    assert preview.headers['content-type'] == 'image/webp'
    assert preview.content == b'example WebP'
    assert source.headers['content-type'].startswith('text/plain')
    assert source.text == r'\section{Education}'
    assert all(res.headers['cache-control'] == 'private, no-store' for res in [catalog, page, preview, source])
    assert client.get(LATEX_API + '/2017/source').status_code == 404
    assert client.get(LATEX_API + '/2015/pages/2').status_code == 404
    assert client.get(LATEX_API + '/unknown/source').status_code == 404
