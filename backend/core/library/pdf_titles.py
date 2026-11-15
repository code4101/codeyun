"""Stable PDF title preparation and Local Job execution; HTTP updates never rebind workers."""
from __future__ import annotations
import re
import time
import json
from typing import Any
from fastapi import BackgroundTasks
from sqlmodel import Session, select
from backend.core.ai.chat import chat_with_provider
from backend.core.settings import get_settings
from backend.models import PdfDocument
from backend.core.library.resource_access import _require_pdf_numeric_id
from backend.core.library.pdf_reading import PDF_TITLE_NAMING_SCHEMA_VERSION, _fallback_pdf_display_title, _pdf_title_source_fingerprint, _sanitize_pdf_display_author, _sanitize_pdf_display_title

PDF_TITLE_NAMING_MODEL = "gpt-5.3-codex-spark"


PDF_TITLE_NAMING_PROVIDER_ID = "codex-cli"


def _extract_pdf_title_naming_payload(text: str) -> dict[int, dict[str, str]]:
    stripped = str(text or "").strip()
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", stripped, re.S)
        if not match:
            return {}
        try:
            payload = json.loads(match.group())
        except json.JSONDecodeError:
            return {}
    if not isinstance(payload, dict) or not isinstance(payload.get("titles"), list):
        return {}
    result: dict[int, dict[str, str]] = {}
    for item in payload["titles"]:
        if not isinstance(item, dict):
            continue
        try:
            pdf_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        title = str(item.get("title") or "").strip()
        if title:
            result[pdf_id] = {
                "title": title,
                "author": _sanitize_pdf_display_author(item.get("author")),
            }
    return result


def _generate_pdf_display_titles(documents: list[PdfDocument]) -> tuple[dict[int, Any], str]:
    source_items = [
        {
            "id": _require_pdf_numeric_id(document),
            "filename": document.title or "",
            "pdf_author": str((document.metadata_json or {}).get("pdf_author") or ""),
        }
        for document in documents
    ]
    prompt = (
        "请把下面的 PDF 原始文件名整理成真正图书馆书脊上会出现的精髓书名。\n"
        "规则：去掉 .pdf 等文件类型后缀；去掉网站、下载来源、ISBN、哈希、日期批次、上传者、扫描/精校身份等标识；"
        "去掉不属于书名的作者/译者/出版社尾注；保留卷册、上中下册、全几卷等属于书名辨识所必需的信息；"
        "不要擅自改写作品名。另提取作者：优先使用 PDF 元数据或文件名中明确出现的作者；"
        "对《资本论》这类作者唯一且高度确定的知名作品可补充作者，不能确定则返回空字符串。\n"
        "只返回 JSON：{\"titles\":[{\"id\":整数,\"title\":\"标准书名\",\"author\":\"作者\"}]}。\n"
        f"输入：{json.dumps(source_items, ensure_ascii=False)}"
    )
    response = chat_with_provider(
        provider_id=PDF_TITLE_NAMING_PROVIDER_ID,
        model=PDF_TITLE_NAMING_MODEL,
        messages=[{"role": "user", "content": prompt}],
        system_prompt="你是电子书图书馆编目员，只输出符合要求的 JSON。",
        response_format="json",
        timeout_seconds=120,
    )
    return (
        _extract_pdf_title_naming_payload(str(response.get("content") or "")),
        str(response.get("model") or PDF_TITLE_NAMING_MODEL),
    )


def _prepare_pdf_display_title_generation(session: Session, documents: list[PdfDocument]) -> list[int]:
    pending: list[PdfDocument] = []
    upgraded: list[PdfDocument] = []
    for document in documents:
        naming = dict((document.metadata_json or {}).get("title_naming") or {})
        is_current = (
            int(naming.get("schema_version") or 0) == PDF_TITLE_NAMING_SCHEMA_VERSION
            and naming.get("source_fingerprint") == _pdf_title_source_fingerprint(document)
            and bool(str(naming.get("display_title") or "").strip())
        )
        if is_current and naming.get("status") in {"pending", "ready"}:
            continue
        if is_current:
            metadata = dict(document.metadata_json or {})
            naming["status"] = "ready"
            metadata["title_naming"] = naming
            document.metadata_json = metadata
            session.add(document)
            upgraded.append(document)
            continue
        pending.append(document)

    if upgraded:
        session.commit()
        for document in upgraded:
            session.refresh(document)
    if not pending:
        return []

    now = time.time()
    pdf_ids: list[int] = []
    for document in pending:
        numeric_id = _require_pdf_numeric_id(document)
        pdf_ids.append(numeric_id)
        metadata = dict(document.metadata_json or {})
        metadata["title_naming"] = {
            "schema_version": PDF_TITLE_NAMING_SCHEMA_VERSION,
            "source_fingerprint": _pdf_title_source_fingerprint(document),
            "display_title": _fallback_pdf_display_title(document.title or ""),
            "status": "pending",
            "source": "fallback",
            "model": None,
            "generated_at": now,
        }
        document.metadata_json = metadata
        session.add(document)
    session.commit()
    for document in pending:
        session.refresh(document)
    return pdf_ids


def run_pdf_title_generation(bind: Any, pdf_ids: list[int]) -> None:
    with Session(bind) as session:
        documents = list(session.exec(
            select(PdfDocument).where(PdfDocument.numeric_id.in_(pdf_ids))
        ).all())
        if not documents:
            return

        generated: dict[int, Any] = {}
        model = PDF_TITLE_NAMING_MODEL
        source = "fallback"
        error = ""
        try:
            generated, model = _generate_pdf_display_titles(documents)
            source = "ai"
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:240]}"

        now = time.time()
        for document in documents:
            numeric_id = _require_pdf_numeric_id(document)
            generated_entry = generated.get(numeric_id)
            if isinstance(generated_entry, dict):
                generated_title = generated_entry.get("title")
                generated_author = generated_entry.get("author")
            else:
                # Keep compatibility with older callers and cached test doubles.
                generated_title = generated_entry
                generated_author = ""
            metadata = dict(document.metadata_json or {})
            metadata["title_naming"] = {
                "schema_version": PDF_TITLE_NAMING_SCHEMA_VERSION,
                "source_fingerprint": _pdf_title_source_fingerprint(document),
                "display_title": _sanitize_pdf_display_title(generated_title, document.title or ""),
                "display_author": _sanitize_pdf_display_author(
                    generated_author or metadata.get("pdf_author")
                ),
                "status": "ready",
                "source": source if numeric_id in generated else "fallback",
                "model": model if numeric_id in generated else None,
                "generated_at": now,
                **({"error": error} if error else {}),
            }
            document.metadata_json = metadata
            session.add(document)
        session.commit()


def schedule_pdf_title_generation(
    background_tasks: BackgroundTasks,
    session: Session,
    documents: list[PdfDocument],
) -> list[int]:
    pdf_ids = _prepare_pdf_display_title_generation(session, documents)
    if pdf_ids:
        if get_settings().is_test:
            background_tasks.add_task(
                run_pdf_title_generation,
                session.get_bind(),
                pdf_ids,
            )
            return pdf_ids
        from backend.core.jobs.local_runtime import submit_local_job

        submit_local_job(
            job_type="pdf.display-title-generation",
            payload={"pdf_ids": pdf_ids},
        )
    return pdf_ids

