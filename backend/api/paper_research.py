"""论文调研的论文库接口，复用 CodeYun 身份和权限。"""
from fastapi import APIRouter
from backend.core.paper_research import papers, paper_chat, paper_highlights

router = APIRouter()
for module in (papers, paper_chat, paper_highlights):
    router.include_router(module.router)
