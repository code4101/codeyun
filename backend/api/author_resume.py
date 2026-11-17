"""作者履历的私有读接口：数据和照片均只通过超管认证后返回。"""
import base64
import json
from pathlib import Path

from fastapi import APIRouter, Depends, Response

from backend.core.access.auth import get_current_active_superuser

router = APIRouter(dependencies=[Depends(get_current_active_superuser)])


@router.get('/author-resume')
def get_author_resume(response: Response) -> dict:
    """包含照片 data URL，避免私有照片被打包成任何人可下载的静态资源。"""
    root = Path(__file__).resolve().parents[1] / 'core' / 'author_resume'
    payload = json.loads((root / 'resume.json').read_text(encoding='utf-8'))
    payload['portrait'] = 'data:image/jpeg;base64,' + base64.b64encode(
        (root / 'portrait.jpg').read_bytes()
    ).decode('ascii')
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Vary'] = 'Authorization'
    return payload
