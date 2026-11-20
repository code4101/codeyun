"""可替换管理员图片 HTTP 层，图片业务与文件操作由稳定提供方持有。"""
from fastapi import APIRouter, Depends
from sqlmodel import Session
from backend.db import get_session
from backend.core.access.auth import get_current_active_superuser
from backend.core.resources import image_management
from backend.core.resources.image_management import (
    OrphanImageResponse, DeleteImagesRequest, OptimizeImageRequest, OptimizedPreview,
)
router = APIRouter(tags=['admin'],dependencies=[Depends(get_current_active_superuser)],
                   responses={404:{'description':'Not found'}})

@router.get("/orphans", response_model=OrphanImageResponse)
def get_orphan_images(session: Session = Depends(get_session)):
    'Legacy/Specific endpoint for the Orphan Table detail view'
    return image_management.get_orphan_images(session=session)


@router.post("/optimize-preview", response_model=OptimizedPreview)
def preview_optimized_image(request: OptimizeImageRequest):
    'Generate an optimized version of the image for preview.\nReturns size comparison and a base64 data URL (or temp link).'
    return image_management.preview_optimized_image(request=request)


@router.post("/optimize-confirm", response_model=dict)
def confirm_image_optimization(request: OptimizeImageRequest):
    'Overwrite the original image with the optimized version.\nNOTE: If format changes (e.g. png -> jpg), we might need to update DB references or keep extension.\nTo be safe and simple: We will KEEP the original extension if possible, or force update filename.\nBUT updating filename requires DB update.\nSTRATEGY:\n1. If format is same (jpg->jpg compressed), just overwrite.\n2. If format diff (png->jpg), we save as .jpg, delete .png, and update all DB references.'
    return image_management.confirm_image_optimization(request=request)


@router.post("/optimize-confirm-with-db", response_model=dict)
def confirm_image_optimization_with_db(request: OptimizeImageRequest):
    'Optimize image.\nNO DB update is performed here. Extension changes will be handled by dead link fixer.'
    return image_management.confirm_image_optimization_with_db(request=request)


@router.post("/delete", response_model=dict)
def delete_orphan_images(request: DeleteImagesRequest):
    'Delete specified orphan images.'
    return image_management.delete_orphan_images(request=request)


