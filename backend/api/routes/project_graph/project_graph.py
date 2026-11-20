"""Static assembly for standalone integration and contract tests. Web host uses audited source groups."""
from fastapi import APIRouter
router = APIRouter()
from backend.api.routes.project_graph.project_graph_files import router as project_graph_files_router
router.routes.extend(project_graph_files_router.routes)
from backend.api.routes.project_graph.project_graph_collaboration import router as project_graph_collaboration_router
router.include_router(project_graph_collaboration_router)
from backend.api.routes.project_graph.project_graph_agents import router as project_graph_agents_router
router.include_router(project_graph_agents_router)
from backend.api.routes.project_graph.project_graph_documents import router as project_graph_documents_router
router.include_router(project_graph_documents_router)
from backend.api.routes.project_graph.project_graph_agent_view import router as project_graph_agent_view_router
router.include_router(project_graph_agent_view_router)
from backend.core.runtime.project_graph import router as connections
router.include_router(connections)
