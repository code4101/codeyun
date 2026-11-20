from __future__ import annotations

from fastapi import FastAPI

from .ai_chat import register as register_ai_chat_standard_feature
from .ai_config import register as register_ai_config_standard_feature
from .ai_git_commit import register as register_ai_git_commit_standard_feature
from .ai_reduction import register as register_ai_reduction_standard_feature
from .codex_setup import register as register_codex_setup_standard_feature
from .music_tools import register as register_music_tools_standard_feature
from .sealed_docs import register as register_sealed_docs_standard_feature
from .vision_bridge import register as register_vision_bridge_standard_feature


def register(app: FastAPI) -> None:
    from backend.core.runtime.project_graph import router as graph_files_router
    app.include_router(graph_files_router, prefix='/api/project-graph/files', tags=['project-graph-files'])
    register_ai_chat_standard_feature(app)
    register_ai_config_standard_feature(app)
    register_ai_git_commit_standard_feature(app)
    register_ai_reduction_standard_feature(app)
    register_codex_setup_standard_feature(app)
    register_music_tools_standard_feature(app)
    register_sealed_docs_standard_feature(app)
    register_vision_bridge_standard_feature(app)
