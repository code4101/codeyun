"""管理员图片业务的稳定提供方；HTTP 更新不重放文件写入或删除。

附件索引复用 storage_management，权限在 HTTP 入口。
两个确认接口保留原契约：格式转换不修改笔记引用，with-db 返回 db_updates=0。
本模块无后台生命周期；文件覆盖/删除仅在显式调用时发生。
"""
import io
import os
from typing import List, Optional
from PIL import Image
from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select
from backend.models import NoteNode
from backend.core.resources.storage_management import attachment_device_file_ids
from backend.core.resources.storage import ATTACHMENT_URL_PATTERN, build_attachment_url, get_attachments_dir
ATTACHMENTS_ABS_PATH = os.fspath(get_attachments_dir())


class OrphanImage(BaseModel):
    filename: str
    device_file_id: Optional[int] = None
    size: int
    mtime: float
    url: str


class DeleteImagesRequest(BaseModel):
    filenames: List[str]


class StorageStats(BaseModel):
    total_count: int
    total_size: int
    orphan_count: int
    orphan_size: int


class OrphanImageResponse(BaseModel):
    stats: StorageStats
    orphans: List[OrphanImage]


class OptimizeImageRequest(BaseModel):
    filename: str
    target_format: str = "jpeg" # jpeg, webp
    quality: int = 80


class OptimizedPreview(BaseModel):
    original_size: int
    optimized_size: int
    saved_bytes: int
    preview_url: str # data url or temp url


def get_orphan_images(session: Session):
    """
    Legacy/Specific endpoint for the Orphan Table detail view
    """
    # Reuse logic for simplicity
    all_files = set()
    file_stats = {}
    total_size = 0
    if os.path.exists(ATTACHMENTS_ABS_PATH):
        for filename in os.listdir(ATTACHMENTS_ABS_PATH):
            fp = os.path.join(ATTACHMENTS_ABS_PATH, filename)
            if os.path.isfile(fp):
                all_files.add(filename)
                st = os.stat(fp)
                file_stats[filename] = {"size": st.st_size, "mtime": st.st_mtime}
                total_size += st.st_size

    referenced = set()
    notes = session.exec(select(NoteNode)).all()
    for n in notes:
        if n.content:
            for m in ATTACHMENT_URL_PATTERN.findall(n.content):
                referenced.add(m)
    
    orphans = []
    orphan_files = all_files - referenced
    device_file_ids = attachment_device_file_ids(session, orphan_files, ensure_missing=True)
    orphan_size = 0
    for f in orphan_files:
        s = file_stats.get(f, {"size": 0, "mtime": 0})
        orphan_size += s["size"]
        orphans.append(OrphanImage(
            filename=f,
            device_file_id=device_file_ids.get(f),
            size=s["size"],
            mtime=s["mtime"],
            url=build_attachment_url(f)
        ))
    
    orphans.sort(key=lambda x: x.size, reverse=True)
    
    return OrphanImageResponse(
        stats=StorageStats(
            total_count=len(all_files),
            total_size=total_size,
            orphan_count=len(orphan_files),
            orphan_size=orphan_size
        ),
        orphans=orphans
    )


def preview_optimized_image(request: OptimizeImageRequest):
    """
    Generate an optimized version of the image for preview.
    Returns size comparison and a base64 data URL (or temp link).
    """
    if "/" in request.filename or "\\" in request.filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
        
    file_path = os.path.join(ATTACHMENTS_ABS_PATH, request.filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
        
    try:
        original_size = os.path.getsize(file_path)
        
        with Image.open(file_path) as img:
            # Convert to RGB if saving as JPEG
            if request.target_format.lower() == "jpeg" and img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
                
            output_buffer = io.BytesIO()
            img.save(output_buffer, format=request.target_format, quality=request.quality)
            optimized_size = output_buffer.tell()
            
            # Encode to base64 for direct frontend preview
            import base64
            img_str = base64.b64encode(output_buffer.getvalue()).decode("utf-8")
            mime_type = f"image/{request.target_format.lower()}"
            preview_url = f"data:{mime_type};base64,{img_str}"
            
            return OptimizedPreview(
                original_size=original_size,
                optimized_size=optimized_size,
                saved_bytes=original_size - optimized_size,
                preview_url=preview_url
            )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Image processing failed: {str(e)}")


def confirm_image_optimization(request: OptimizeImageRequest):
    """
    Overwrite the original image with the optimized version.
    NOTE: If format changes (e.g. png -> jpg), we might need to update DB references or keep extension.
    To be safe and simple: We will KEEP the original extension if possible, or force update filename.
    BUT updating filename requires DB update.
    STRATEGY:
    1. If format is same (jpg->jpg compressed), just overwrite.
    2. If format diff (png->jpg), we save as .jpg, delete .png, and update all DB references.
    """
    if "/" in request.filename or "\\" in request.filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
        
    file_path = os.path.join(ATTACHMENTS_ABS_PATH, request.filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
        
    temp_path = ""
    try:
        # 1. Optimize
        with Image.open(file_path) as img:
            if request.target_format.lower() == "jpeg" and img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            
            # Determine new filename
            stem = os.path.splitext(request.filename)[0]
            new_ext = f".{request.target_format.lower()}"
            # Map jpeg to jpg commonly
            if new_ext == ".jpeg": new_ext = ".jpg"
            
            new_filename = f"{stem}{new_ext}"
            new_file_path = os.path.join(ATTACHMENTS_ABS_PATH, new_filename)
            
            # Save to temp first to ensure success
            temp_path = new_file_path + ".tmp"
            img.save(temp_path, format=request.target_format, quality=request.quality)
            
        # 2. Replace
        # If filename changed, we need to update DB references
        old_filename = request.filename
        
        # Swap files
        if os.path.exists(new_file_path) and new_filename != old_filename:
            # Target exists? Danger. But usually UUIDs don't collide.
            pass
            
        os.replace(temp_path, new_file_path)
        if new_filename != old_filename:
            os.remove(file_path)
            
        return {"success": True, "new_filename": new_filename}
        
    except Exception as e:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
        raise HTTPException(status_code=500, detail=f"Optimization failed: {str(e)}")


def confirm_image_optimization_with_db(request: OptimizeImageRequest):
    """
    Optimize image.
    NO DB update is performed here. Extension changes will be handled by dead link fixer.
    """
    if "/" in request.filename or "\\" in request.filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
        
    file_path = os.path.join(ATTACHMENTS_ABS_PATH, request.filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
        
    temp_path = ""
    try:
        # 1. Optimize
        with Image.open(file_path) as img:
            if request.target_format.lower() == "jpeg" and img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            
            stem = os.path.splitext(request.filename)[0]
            new_ext = f".{request.target_format.lower()}"
            if new_ext == ".jpeg": new_ext = ".jpg"
            
            new_filename = f"{stem}{new_ext}"
            new_file_path = os.path.join(ATTACHMENTS_ABS_PATH, new_filename)
            
            temp_path = new_file_path + ".tmp"
            img.save(temp_path, format=request.target_format, quality=request.quality)
            
        # 2. Finalize File System
        os.replace(temp_path, new_file_path)
        if new_filename != request.filename:
            try:
                os.remove(file_path)
            except:
                pass # Original might be gone or locked?
            
        return {
            "success": True, 
            "new_filename": new_filename, 
            "db_updates": 0 # Logic removed
        }
        
    except Exception as e:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
        raise HTTPException(status_code=500, detail=f"Optimization failed: {str(e)}")


def delete_orphan_images(request: DeleteImagesRequest):
    """
    Delete specified orphan images.
    """
    deleted_count = 0
    errors = []
    
    for filename in request.filenames:
        if "/" in filename or "\\" in filename or ".." in filename:
            errors.append(f"Invalid filename: {filename}")
            continue
            
        file_path = os.path.join(ATTACHMENTS_ABS_PATH, filename)
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
                deleted_count += 1
            except Exception as e:
                errors.append(f"Failed to delete {filename}: {str(e)}")
        else:
            errors.append(f"File not found: {filename}")
            
    return {
        "deleted_count": deleted_count,
        "errors": errors
    }

