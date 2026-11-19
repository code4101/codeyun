"""Route-free HTTP error mapping shared by the host and device Codex adapters.

The domain provider keeps its original exceptions. This adapter alone chooses
HTTP status/detail, including redaction of retryable cache-refresh failures.
Importing it neither registers routes nor dispatches desktop or summary work.
"""
from fastapi import HTTPException

from backend.core.ai.chat import OllamaClientError
from backend.core.codex.sessions import CodexCacheRefreshBusyError, CodexCacheSourceChangedError


def translate_codex_error(exc: Exception) -> HTTPException:
    """Translate known refresh deferrals without exposing source paths or SQL."""
    if isinstance(exc, (CodexCacheRefreshBusyError, CodexCacheSourceChangedError)):
        message = ("Codex 会话缓存暂忙，请稍后重试。" if isinstance(exc, CodexCacheRefreshBusyError)
                   else "Codex 会话源数据已变化，请稍后重试。")
        return HTTPException(status_code=503, detail={
            "code": exc.code, "message": message, "retryable": True,
        })
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, NotADirectoryError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (ValueError, OllamaClientError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail="读取 Codex 会话失败")

