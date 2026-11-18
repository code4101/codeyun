"""Music application contracts shared by HTTP and Local Job consumers.

MusicUpload is a bounded-read stream; transport authentication and multipart
parsing belong to the caller. MusicTaskContext is supplied by Local Job.
"""
from __future__ import annotations
from typing import Any, Protocol
from pydantic import BaseModel


class MusicUpload(Protocol):
    filename: str | None

    async def read(self, size: int = -1) -> bytes: ...


class MusicTaskContext(Protocol):
    task_id: str

    def heartbeat(
        self,
        *,
        stage: str | None = None,
        message: str | None = None,
        progress_current: int | None = None,
        progress_total: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None: ...


class MusicToolInfo(BaseModel):
    demucs_installed: bool
    demucs_python: str
    audio_separator_installed: bool
    audio_separator_exe: str
    work_root: str


class MusicScoreFile(BaseModel):
    key: str
    filename: str
    url: str
    size: int
    modified_at: float


class MusicScoreInfo(BaseModel):
    id: str
    title: str
    version: str
    kind: str
    source_stem: str | None = None
    tempo_bpm: float | None = None
    beats_per_bar: int | None = None
    measures: int | None = None
    files: list[MusicScoreFile]


class MusicScoreList(BaseModel):
    scores: list[MusicScoreInfo]


class MusicInstrumentRegistry(BaseModel):
    version: int
    generated_at: str
    sources: dict[str, str]
    source_counts: dict[str, int]
    total: int
    instruments: list[dict[str, Any]]


class OpenScoreWorkList(BaseModel):
    works: list[dict[str, Any]]


class MultitrackLibraryList(BaseModel):
    sources: list[dict[str, Any]]


class MusicAnalysisCapabilityList(BaseModel):
    capabilities: list[dict[str, Any]]


class MusicJobUpdate(BaseModel):
    filename: str


class MultitrackUrlImportRequest(BaseModel):
    url: str
    source_id: str | None = None
    filename: str | None = None


class MusicCreativeBrief(BaseModel):
    job_id: str
    title: str
    duration_seconds: float | None
    available_stems: list[str]
    audio_features: dict[str, Any]
    description_zh: str
    suno_prompt_zh: str
    suno_prompt_en: str
    prompt_variants: list[dict[str, str]]
    style_directions: list[dict[str, Any]]
    stem_insights: list[dict[str, str]]
    arrangement_plan: list[dict[str, str]]
    suno_fields: dict[str, Any]
    style_profile: dict[str, Any]
    style_presets: list[dict[str, Any]]
    creative_recipes: list[dict[str, Any]]
    tags: list[str]
    cautions: list[str]


class MusicCreativePromptRecord(BaseModel):
    id: str
    job_id: str
    name: str
    prompt_zh: str
    prompt_en: str | None = None
    source: str
    created_at: float
    audio_features: dict[str, Any] = {}


class MusicCreativePromptRecordList(BaseModel):
    records: list[MusicCreativePromptRecord]


class MusicCreativePromptSaveRequest(BaseModel):
    name: str
    prompt_zh: str
    prompt_en: str | None = None
    source: str = "manual"
    audio_features: dict[str, Any] = {}
