"""超管私有履历文档及其 LaTeX 归档。"""
import base64
import json
import re
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse, PlainTextResponse
from filelock import FileLock, Timeout
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.core.access.auth import get_current_active_superuser
from backend.core.settings import get_settings

router = APIRouter(dependencies=[Depends(get_current_active_superuser)])
PRIVATE_HEADERS = {'Cache-Control': 'private, no-store', 'Vary': 'Authorization'}
LATEX_VERSIONS = {
    '2015': '2015 · 毕业求职版',
    '2017': '2017/7/19 · 入职快乐前',
    'later': '较新版 · 含 2020 年经历',
}
RESUME_SEED_DIR = Path(__file__).resolve().parents[1] / 'core' / 'author_resume'
RESUME_LANES = {'experience': 'experiences', 'thought': 'thoughts'}


def resume_document_path() -> Path:
    return get_settings().data_dir / 'author-resume' / 'resume.json'


def _read_resume(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return json.loads((RESUME_SEED_DIR / 'resume.json').read_text(encoding='utf-8'))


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


def _date_coordinate(parts: tuple[int, ...]) -> date:
    return date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)


class ResumeEntryEdit(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    startDate: str
    endDate: str | None = None
    body: str = Field(min_length=1, max_length=20000)

    @field_validator('startDate', 'endDate')
    @classmethod
    def normalize_date(cls, value: str | None) -> str | None:
        return '/'.join(map(str, _date_parts(value))) if value is not None else None


def latex_archive_root() -> Path:
    return get_settings().data_dir / 'author-resume' / 'latex'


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
    if edit.endDate and _date_coordinate(_date_parts(edit.endDate)) < _date_coordinate(_date_parts(edit.startDate)):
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
            entry.update(startDate=edit.startDate, paragraphs=edit.body.replace('\r\n', '\n').split('\n\n'))
            if edit.endDate is None:
                entry.pop('endDate', None)
            else:
                entry['endDate'] = edit.endDate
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
