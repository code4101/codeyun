"""超管私有履历文档及其 LaTeX 归档。"""
import base64
import hashlib
import json
import re
from calendar import monthrange
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from filelock import FileLock, Timeout
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.core.access.auth import get_current_active_superuser
from backend.core.settings import get_settings, ROOT_DIR

router = APIRouter(dependencies=[Depends(get_current_active_superuser)])
PRIVATE_HEADERS = {'Cache-Control': 'private, no-store', 'Vary': 'Authorization'}
LATEX_VERSIONS = json.loads((ROOT_DIR / 'backend/core/resources/author_resume_latex.json').read_text(encoding='utf-8'))
RESUME_SEED_DIR = ROOT_DIR / 'backend' / 'assets' / 'author_resume'
RESUME_LANES = {'experience': 'experiences', 'thought': 'thoughts'}
RESUME_IMAGE_LIMIT = 10 * 1024 * 1024
RESUME_IMAGE_TYPES = {'JPEG': 'jpeg', 'PNG': 'png', 'WEBP': 'webp', 'GIF': 'gif'}


def resume_document_path() -> Path:
    return get_settings().data_dir / 'author-resume' / 'resume.json'


def _read_resume(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        document = json.loads((RESUME_SEED_DIR / 'resume.json').read_text(encoding='utf-8'))
    # 已保存的旧版正文照常读出；旧版单点在新区间模型中两端相同。
    for key in RESUME_LANES.values():
        for entry in document[key]:
            if not entry.get('endDate'):
                entry['endDate'] = entry['startDate']
    return document


def _write_resume(path: Path, document: dict) -> None:
    # Replace only after the complete document has been written.
    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
            temp = Path(file.name)
            json.dump(document, file, ensure_ascii=False, indent=2)
            file.write('\n')
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _date_parts(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r'[1-9][0-9]{3}(/[0-9]{1,2}){0,2}', value):
        raise ValueError('日期格式为 年、年/月 或 年/月/日')
    parts = tuple(map(int, value.split('/')))
    _date_coordinate(parts)
    return parts


def _date_coordinate(parts: tuple[int, ...], *, latest: bool = False) -> date:
    year = parts[0]
    month = parts[1] if len(parts) > 1 else (12 if latest else 1)
    day = parts[2] if len(parts) > 2 else (monthrange(year, month)[1] if latest else 1)
    return date(year, month, day)


class ResumeEntryEdit(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    startDate: str
    endDate: str
    body: str = Field(min_length=1, max_length=20000)

    @field_validator('startDate', 'endDate')
    @classmethod
    def normalize_date(cls, value: str) -> str:
        return '/'.join(map(str, _date_parts(value)))


def latex_archive_root() -> Path:
    return get_settings().data_dir / 'author-resume' / 'latex'


def resume_images_root() -> Path:
    return resume_document_path().parent / 'images'


@router.post('/author-resume/images', status_code=201)
def upload_resume_image(file: UploadFile = File(...)) -> dict:
    """Store raster images separately; only the private URL goes in Markdown."""
    content = file.file.read(RESUME_IMAGE_LIMIT + 1)
    if len(content) > RESUME_IMAGE_LIMIT:
        raise HTTPException(413, '图片不能超过 10 MB')
    try:
        with Image.open(BytesIO(content)) as image:
            extension = RESUME_IMAGE_TYPES.get(image.format or '')
            if not extension or image.width * image.height > 25_000_000:
                raise ValueError
            image.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, '请上传有效的 PNG、JPEG、WebP 或 GIF 图片（不超过 2500 万像素）') from exc
    name = f'{hashlib.sha256(content).hexdigest()}.{extension}'
    root = resume_images_root()
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    if not path.exists():
        temp = None
        try:
            with NamedTemporaryFile(dir=root, delete=False) as output:
                temp = Path(output.name)
                output.write(content)
            temp.replace(path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return {'url': f'/api/admin/author-resume/images/{name}'}


@router.get('/author-resume/images/{name}')
def get_resume_image(name: str) -> FileResponse:
    match = re.fullmatch(r'[0-9a-f]{64}\.(jpeg|png|webp|gif)', name)
    if not match:
        raise HTTPException(404)
    path = resume_images_root() / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type=f'image/{match[1]}',
                        headers={**PRIVATE_HEADERS, 'X-Content-Type-Options': 'nosniff'})


@router.get('/author-resume/access', include_in_schema=False, status_code=204)
def check_resume_access() -> Response:
    """Allow the Node reader to apply the same live superuser decision before opening any files."""
    return Response(status_code=204, headers=PRIVATE_HEADERS)


@router.get('/author-resume')
def get_author_resume(response: Response) -> dict:
    """包含照片 data URL，避免私有照片被打包成任何人可下载的静态资源。"""
    payload = _read_resume(resume_document_path())
    payload['portrait'] = 'data:image/jpeg;base64,' + base64.b64encode(
        (RESUME_SEED_DIR / 'portrait.jpg').read_bytes()
    ).decode('ascii')
    response.headers.update(PRIVATE_HEADERS)
    return payload


@router.patch('/author-resume/entries/{lane}/{entry_id}')
def edit_resume_entry(
    lane: Literal['experience', 'thought'], entry_id: str, edit: ResumeEntryEdit, response: Response,
) -> dict:
    if _date_coordinate(_date_parts(edit.endDate), latest=True) < _date_coordinate(_date_parts(edit.startDate)):
        raise HTTPException(422, '结束时间不能早于开始时间')
    path = resume_document_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(str(path.with_suffix('.lock')), timeout=3):
            document = _read_resume(path)
            entry = next((item for item in document[RESUME_LANES[lane]] if item['id'] == entry_id), None)
            if entry is None:
                raise HTTPException(404, '找不到这条简历')
            before = entry.copy()
            # Keep the existing document format. Joining with the same separator
            # reconstructs the full Markdown source, including blank lines in code.
            entry.update(startDate=edit.startDate, endDate=edit.endDate,
                         paragraphs=edit.body.replace('\r\n', '\n').split('\n\n'))
            if entry != before:
                _write_resume(path, document)
    except Timeout as exc:
        raise HTTPException(503, '简历正在保存，请重试') from exc
    response.headers.update(PRIVATE_HEADERS)
    return entry


@router.get('/author-resume/latex')
def list_latex_resumes(response: Response) -> list[dict]:
    response.headers.update(PRIVATE_HEADERS)
    versions = []
    root = latex_archive_root()
    for version, title in LATEX_VERSIONS.items():
        folder = root / version
        pages = sorted(
            int(path.stem.removeprefix('page-'))
            for path in folder.glob('page-*.png')
            if path.stem.removeprefix('page-').isascii()
            and path.stem.removeprefix('page-').isdecimal()
        )
        versions.append({
            'id': version, 'title': title, 'pages': pages,
            'sourceName': 'template.tex' if (folder / 'template.tex').is_file() else None,
        })
    return versions


def _latex_file(version: str, filename: str) -> Path:
    if version not in LATEX_VERSIONS:
        raise HTTPException(404)
    path = latex_archive_root() / version / filename
    if not path.is_file():
        raise HTTPException(404)
    return path


@router.get('/author-resume/latex/{version}/pages/{page}')
def get_latex_resume_page(version: str, page: int, size: Literal['preview', 'original'] = 'original') -> FileResponse:
    suffix, media_type = ('preview.webp', 'image/webp') if size == 'preview' else ('png', 'image/png')
    return FileResponse(_latex_file(version, f'page-{page}.{suffix}'), media_type=media_type, headers=PRIVATE_HEADERS)


@router.get('/author-resume/latex/{version}/source')
def get_latex_resume_source(version: str) -> PlainTextResponse:
    source = _latex_file(version, 'template.tex').read_text(encoding='utf-8')
    return PlainTextResponse(source, headers={**PRIVATE_HEADERS, 'X-Content-Type-Options': 'nosniff'})
