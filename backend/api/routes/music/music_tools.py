"""Music HTTP adapter. Application state and execution live in core.music.service.

The old helper/DTO exports below preserve imports, not private-global assignment.
Writes retain authentication; multipart defaults and file responses are HTTP-only.
"""
from __future__ import annotations
import mimetypes
from pathlib import Path
import stat
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from backend.core.access.auth import get_current_active_user
from backend.core.music import service
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.core.music.contracts import (
    MusicTaskContext,
    MusicToolInfo,
    MusicScoreFile,
    MusicScoreInfo,
    MusicScoreList,
    MusicInstrumentRegistry,
    OpenScoreWorkList,
    MultitrackLibraryList,
    MusicAnalysisCapabilityList,
    MusicJobUpdate,
    MultitrackUrlImportRequest,
    MusicCreativeBrief,
    MusicCreativePromptRecord,
    MusicCreativePromptRecordList,
    MusicCreativePromptSaveRequest,
)

# Legacy imports share the same functions, constants and per-process lock.
from backend.core.music.service import (
    SUPPORTED_AUDIO_EXTENSIONS,
    SUPPORTED_VIDEO_EXTENSIONS,
    SUPPORTED_MEDIA_EXTENSIONS,
    STEM_ORDER,
    MULTITRACK_AUDIO_EXTENSIONS,
    MAX_MULTITRACK_IMPORT_FILES,
    MAX_MULTITRACK_DOWNLOAD_BYTES,
    SEPARATED_STEMS_BY_ENGINE,
    MUSIC_TOOLS_ROOT,
    TRANSCRIPTION_ROOT,
    INSTRUMENT_REGISTRY_PATH,
    DEMUCS_PYTHON,
    DEMUCS_MODEL,
    AUDIO_SEPARATOR_EXE,
    AUDIO_SEPARATOR_PYTHON,
    BASIC_PITCH_PYTHON,
    AUDIO_SEPARATOR_MODEL,
    AUDIO_SEPARATOR_MODEL_DIR,
    PIANO_TRANSCRIPTION_SCRIPT,
    HUMMING_TRANSCRIPTION_TIMEOUT_SECONDS,
    ORPHANED_JOB_GRACE_SECONDS,
    _index_lock,
    MUSIC_LOCAL_JOB_TYPE,
    _serialize_music_local_task,
    _submit_music_local_task,
    _normalize_engine,
    _expected_stems_for_job,
    _storage_root,
    _jobs_root,
    _index_path,
    _load_index,
    _write_index,
    _write_json_atomic,
    _upsert_job,
    _get_indexed_job,
    _update_indexed_job,
    _list_indexed_jobs,
    _has_all_separated_stems,
    _refresh_indexed_job_runtime_state,
    _safe_filename,
    _safe_stem_key,
    _clean_track_label,
    _resolve_ffmpeg,
    _job_dir,
    _custom_stems_path,
    _load_custom_stems,
    _write_custom_stems,
    _creative_prompt_path,
    _load_creative_prompt_records,
    _save_creative_prompt_record,
    _stem_file,
    _stem_output_file,
    _clear_generated_audio_outputs,
    _clear_generated_score_outputs,
    _public_file,
    _list_job_files,
    _score_manifest_id,
    _score_manifest_candidates,
    _get_score_manifest,
    _score_file_payload,
    _score_files,
    _score_info,
    _score_file,
    _probe_audio_duration,
    _analyze_audio_features,
    _spectral_music_profile,
    _estimate_key_from_chroma,
    _profile_similarity,
    _brightness_label,
    _estimate_transient_density,
    _estimate_pulse_strength,
    _density_label,
    _estimate_bpm,
    _energy_label,
    _mood_label,
    _arrangement_shape,
    _summarize_energy_sections,
    _segment_average,
    _section_energy_label,
    _creative_style_directions,
    _stem_label,
    _stem_insights,
    _arrangement_plan,
    _suno_fields,
    _creative_style_profile,
    _creative_recipes,
    _creative_style_presets,
    _creative_brief_for_job,
    _clear_separated_stem_files,
    _extract_video_audio,
    _multitrack_library_sources,
    _guess_multitrack_role,
    _convert_audio_to_mp3,
    _mix_multitrack_original,
    _download_multitrack_zip,
    _filename_from_content_disposition,
    _import_multitrack_zip,
    _run_piano_stem_transcription,
    _run_humming_transcription,
    _run_demucs,
    _run_audio_separator_6s,
    run_music_local_job_payload,
)

router = APIRouter()
SIGNED_IN = [Depends(get_current_active_user)]
MUSIC_FILE_MEDIA_TYPE = "application/vnd.codeyun.music-file+json"
MUSIC_SCORE_VIEW_MEDIA_TYPE = "application/vnd.codeyun.music-score-view+json"
MUSIC_SCORE_VIEW_MAX_BYTES = 4 * 1024 * 1024


def _music_score_snapshot(job_id: str, value: object) -> JSONResponse | None:
    snapshot = {"job_id": job_id, "value": value}
    if uses_safe_json_numbers(snapshot):
        response = JSONResponse(snapshot, media_type=MUSIC_SCORE_VIEW_MEDIA_TYPE)
        if len(response.body) <= MUSIC_SCORE_VIEW_MAX_BYTES:
            return response
    return None


@router.get("/info", response_model=MusicToolInfo)
def get_music_tool_info():
    return service.get_music_tool_info()


@router.get("/instrument-registry", response_model=MusicInstrumentRegistry)
def get_music_instrument_registry():
    return service.get_music_instrument_registry()


@router.get("/open-scores", response_model=OpenScoreWorkList)
def list_open_scores():
    return service.list_open_scores()


@router.get("/open-scores/{work_id}")
def get_open_score(work_id: str):
    return service.get_open_score(work_id=work_id)


@router.get("/multitrack-library", response_model=MultitrackLibraryList)
def list_multitrack_library():
    return service.list_multitrack_library()


@router.post("/multitrack-import", dependencies=SIGNED_IN)
async def import_multitrack_zip(file: UploadFile = File(...), source_id: str = Form("")):
    return await service.import_multitrack_zip(file=file, source_id=source_id)


@router.post("/multitrack-import-url", dependencies=SIGNED_IN)
def import_multitrack_zip_url(payload: MultitrackUrlImportRequest):
    return service.import_multitrack_zip_url(payload=payload)


@router.get("/jobs")
def list_music_jobs():
    return service.list_music_jobs()


@router.get("/jobs/{job_id}")
def get_music_job(job_id: str):
    return service.get_music_job(job_id=job_id)


@router.patch("/jobs/{job_id}", dependencies=SIGNED_IN)
def update_music_job(job_id: str, payload: MusicJobUpdate):
    return service.update_music_job(job_id=job_id, payload=payload)


@router.get("/jobs/{job_id}/scores", response_model=MusicScoreList)
def list_music_job_scores(job_id: str, request: Request = None):
    reader = getattr(service, "list_music_job_score_inputs", None)
    if reader is None or request is None or not accepts_local_gateway_snapshot(request, MUSIC_SCORE_VIEW_MEDIA_TYPE):
        return service.list_music_job_scores(job_id=job_id)
    scores = reader(job_id)
    return _music_score_snapshot(job_id, scores) or service.render_music_job_score_list(job_id, scores)


@router.get("/jobs/{job_id}/score", response_model=MusicScoreInfo)
def get_music_job_score(job_id: str, kind: str | None = None, request: Request = None):
    reader = getattr(service, "get_music_job_score_inputs", None)
    if reader is None or request is None or not accepts_local_gateway_snapshot(request, MUSIC_SCORE_VIEW_MEDIA_TYPE):
        return service.get_music_job_score(job_id=job_id, kind=kind)
    score = reader(job_id, kind=kind)
    return _music_score_snapshot(job_id, score) or service.render_music_job_score(job_id, score)


@router.get("/jobs/{job_id}/creative-brief", response_model=MusicCreativeBrief)
def get_music_job_creative_brief(job_id: str):
    return service.get_music_job_creative_brief(job_id=job_id)


@router.get("/jobs/{job_id}/creative-prompts", response_model=MusicCreativePromptRecordList)
def list_music_job_creative_prompts(job_id: str):
    return service.list_music_job_creative_prompts(job_id=job_id)


@router.post("/jobs/{job_id}/creative-prompts", response_model=MusicCreativePromptRecord, dependencies=SIGNED_IN)
def save_music_job_creative_prompt(job_id: str, payload: MusicCreativePromptSaveRequest):
    return service.save_music_job_creative_prompt(job_id=job_id, payload=payload)


@router.post("/separate", dependencies=SIGNED_IN)
async def start_music_separation(file: UploadFile = File(...), engine: str = Form("demucs")):
    return await service.start_music_separation(file=file, engine=engine)


@router.post("/humming-transcribe", dependencies=SIGNED_IN)
async def start_humming_transcription(
    file: UploadFile = File(...),
    tempo_bpm: float = Form(96.0),
    beats_per_bar: int = Form(4),
):
    return await service.start_humming_transcription(file=file, tempo_bpm=tempo_bpm, beats_per_bar=beats_per_bar)


@router.post("/jobs/{job_id}/rerun", dependencies=SIGNED_IN)
def rerun_music_job(job_id: str, engine: str = Form("audio_separator_6s")):
    return service.rerun_music_job(job_id=job_id, engine=engine)


@router.get("/tasks/{task_id}")
def get_music_separation_task(task_id: str):
    return service.get_music_separation_task(task_id=task_id)


@router.post("/tasks/{task_id}/cancel", dependencies=SIGNED_IN)
def cancel_music_separation_task(task_id: str):
    return service.cancel_music_separation_task(task_id=task_id)


def _music_file_response(request: Request | None, path: Path, root: Path, *, media_type: str | None = None):
    media_type = media_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if request is not None and accepts_local_gateway_snapshot(request, MUSIC_FILE_MEDIA_TYPE):
        # The gateway receives only paths relative to the configured artifact root.
        try:
            resolved = path.resolve(strict=True)
            relative = resolved.relative_to(root.resolve())
            file_stat = resolved.stat()
        except (OSError, ValueError):
            pass
        else:
            if stat.S_ISREG(file_stat.st_mode):
                file = FileResponse(path, media_type=media_type, filename=path.name, stat_result=file_stat)
                return JSONResponse(
                    {"path": relative.as_posix(), "mtime_ns": str(file_stat.st_mtime_ns),
                     "content_type": file.headers["content-type"], "disposition": file.headers["content-disposition"],
                     "size": file_stat.st_size, "modified": file.headers["last-modified"], "etag": file.headers["etag"]},
                    media_type=MUSIC_FILE_MEDIA_TYPE,
                    headers={"Cache-Control": "private, no-store", "Vary": "Accept"},
                )
    return FileResponse(path, media_type=media_type, filename=path.name)


@router.get("/jobs/{job_id}/audio/{stem}")
def get_music_job_audio(request: Request, job_id: str, stem: str):
    path = service.get_music_job_audio_path(job_id=job_id, stem=stem)
    return _music_file_response(request, path, service.music_storage_path() / "jobs")


@router.get("/jobs/{job_id}/score/file/{filename}")
def get_music_job_score_file(request: Request, job_id: str, filename: str):
    path = service.get_music_job_score_file_path(job_id=job_id, filename=filename)
    return _music_file_response(request, path, service.TRANSCRIPTION_ROOT)


@router.get("/jobs/{job_id}/log")
def get_music_job_log(job_id: str, request: Request = None):
    path = service.get_music_job_log_path(job_id=job_id)
    return _music_file_response(request, path, service.music_storage_path() / "jobs",
                                media_type="text/plain; charset=utf-8")
