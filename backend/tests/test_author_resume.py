from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.author_resume import router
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
    assert len(content['experiences']) == 6
    assert len(content['thoughts']) == 4
    assert content['portrait'].startswith('data:image/jpeg;base64,')
    assert response.headers['cache-control'] == 'private, no-store'
    assert response.headers['vary'] == 'Authorization'
