"""WeChat asset tree: annotated scenes in the fanxiu frame-tree JSON format.

Layout under the CodeYun data directory (not the repository; annotations are
runtime data like fanxiu's)::

    data/wechat/vision/asset-tree.json   list of folder/image nodes
    data/wechat/vision/images/0001.png   reference frames, number = scene id

Image nodes carry the fanxiu keys (``title``, ``filename``, ``width``,
``height``, ``shapes``) plus WeChat keys: ``window`` is ``main`` for the
account's main window or ``popup`` for any other top-level window of the same
process (search results, image viewer, chat-record viewer, dialogs), and the
optional ``windowClass`` is a Win32 class-name suffix that restricts which
popups the view is tried on (``ToolSaveBits`` floating panels vs
``QWindowIcon`` viewer windows) so OCR identities never run on the wrong window.

Shape boxes are normalized (x, y, w, h in 0..1 of the reference frame). Keys
read by :mod:`.context`: ``sceneIdentityRole``, ``imageMatchRole``,
``ocrMatchRole``/``ocrText``/``ocrMatchMode``, ``pixelTolerance``,
``jitterEnabled``/``jitterRadius`` (local search), ``anchor`` (window edge the box
keeps its distance to: ``right``/``bottom``/``bottom-right``), ``maskMode``
(``foreground``: compare icon strokes only, for translucent backdrops) and ``sceneJumpTarget``
(scene number reached by clicking; ``0`` = not a navigation shape, so the
navigator does not infer an implicit return edge).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any

import cv2
import numpy as np


def vision_root() -> Path:
    from backend.core.settings import get_settings
    return get_settings().data_dir / 'wechat' / 'vision'


def tree_path(root: Path | None = None) -> Path:
    return (root or vision_root()) / 'asset-tree.json'


def image_path(filename: str, root: Path | None = None) -> Path:
    name = Path(filename).name
    if name != filename or not name:
        raise ValueError(f'非法资产文件名：{filename!r}')
    return (root or vision_root()) / 'images' / name


def load_tree(root: Path | None = None) -> list[dict[str, Any]]:
    path = tree_path(root)
    if not path.is_file():
        return []
    tree = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(tree, list):
        raise RuntimeError(f'微信资产树格式错误：{path}')
    return tree


def save_tree(tree: list[dict[str, Any]], root: Path | None = None) -> Path:
    """Atomic write so a crash never leaves a half-written tree."""
    path = tree_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        json.dump(tree, handle, ensure_ascii=False, indent=1)
    os.replace(temp, path)
    return path


def read_image(filename: str, root: Path | None = None) -> np.ndarray:
    data = np.fromfile(image_path(filename, root), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise FileNotFoundError(f'微信资产图片缺失：{filename}')
    return image


def iter_images(tree: list[dict[str, Any]]):
    for node in tree:
        if node.get('type') == 'image':
            yield node
        yield from iter_images(node.get('children') or [])


def next_number(tree: list[dict[str, Any]], root: Path | None = None) -> int:
    from pyxllib.autogui.model import image_number
    used = {image_number(node) for node in iter_images(tree)}
    images = (root or vision_root()) / 'images'
    used |= {int(path.stem) for path in images.glob('*.png') if path.stem.isdigit()} if images.is_dir() else set()
    return max((number for number in used if number is not None), default=0) + 1


def store_image(image: np.ndarray, number: int, root: Path | None = None) -> str:
    filename = f'{number:04d}.png'
    path = image_path(filename, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode('.png', image)
    if not ok:
        raise RuntimeError('参考帧编码失败')
    encoded.tofile(path)
    return filename


def make_shape(title: str, box: tuple[float, float, float, float], size: tuple[int, int], *,
               identity: str = 'off', image: str | None = None, ocr_text: str = '', ocr_mode: str = 'contains',
               tolerance: int = 20, jitter: int = 0, jump: str = '0', anchor: str = '',
               mask: str = '', description: str = '') -> dict[str, Any]:
    """Build one shape from a pixel box ``(x, y, w, h)`` of a ``size`` frame."""
    width, height = size
    x, y, w, h = box
    image_role = image if image is not None else ('off' if ocr_text else identity if identity != 'off' else 'required')
    return {
        'kind': 'shape', 'title': title, 'description': description,
        'x': x / width, 'y': y / height, 'w': w / width, 'h': h / height,
        'sceneIdentityRole': identity, 'imageMatchRole': image_role,
        'ocrEnabled': bool(ocr_text), 'ocrText': ocr_text, 'ocrMatchMode': ocr_mode,
        'ocrMatchRole': 'required' if ocr_text else 'off',
        'pixelTolerance': tolerance, 'jitterEnabled': jitter > 0, 'jitterRadius': jitter,
        'sceneJumpTarget': jump, 'anchor': anchor, 'maskMode': mask, 'children': [],
    }


def upsert_view(tree: list[dict[str, Any]], *, title: str, filename: str, size: tuple[int, int], window: str,
                shapes: list[dict[str, Any]], folder: str = '场景', layer: int | None = None,
                window_class: str = '', description: str = '') -> dict[str, Any]:
    """Insert or replace the image node titled ``title`` inside top-level ``folder``."""
    if window not in {'main', 'popup'}:
        raise ValueError('window 只能是 main 或 popup')
    for node in iter_images(tree):
        if node.get('title') == title and node.get('filename') != filename:
            raise ValueError(f'场景标题已存在且对应其他参考帧：{title}')
    parent = next((node for node in tree if node.get('type') == 'folder' and node.get('title') == folder), None)
    if parent is None:
        parent = {'type': 'folder', 'title': folder, 'children': []}
        tree.append(parent)
    node = {'id': f'image-{Path(filename).stem}', 'type': 'image', 'title': title, 'filename': filename,
            'width': size[0], 'height': size[1], 'window': window, 'description': description,
            'shapes': shapes, 'children': []}
    if layer is not None:
        node['layer'] = layer
    if window_class:
        node['windowClass'] = window_class
    children = parent.setdefault('children', [])
    for index, existing in enumerate(children):
        if existing.get('type') == 'image' and existing.get('filename') == filename:
            node['children'] = existing.get('children') or []
            children[index] = node
            return node
    children.append(node)
    return node


def remove_view(tree: list[dict[str, Any]], title: str, root: Path | None = None) -> str:
    """Delete the image node titled ``title`` (and its reference frame); returns the filename."""
    def visit(items: list[dict[str, Any]]) -> str | None:
        for index, node in enumerate(items):
            if node.get('type') == 'image' and node.get('title') == title:
                if node.get('children'):
                    raise ValueError(f'场景「{title}」还有子节点，不能删除')
                del items[index]
                return node['filename']
            found = visit(node.get('children') or [])
            if found:
                return found
        return None
    filename = visit(tree)
    if filename is None:
        raise KeyError(f'没有场景：{title}')
    image_path(filename, root).unlink(missing_ok=True)
    return filename


LAYOUT_KEY = 'standardLayout'


def tree_layout(tree: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Standard window layout recorded on the root scene folder, as plain JSON values."""
    root = next((node for node in tree if node.get('type') == 'folder'), None)
    return (root or {}).get(LAYOUT_KEY)


def set_tree_layout(tree: list[dict[str, Any]], layout: dict[str, Any], folder: str = '场景') -> None:
    """Record ``layout`` on the root folder so assets and layout are versioned together."""
    root = next((node for node in tree if node.get('type') == 'folder' and node.get('title') == folder), None)
    if root is None:
        root = {'type': 'folder', 'title': folder, 'children': []}
        tree.insert(0, root)
    root[LAYOUT_KEY] = json.loads(json.dumps(layout))
