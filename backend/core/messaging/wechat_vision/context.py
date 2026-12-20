"""WeChatContext: the AutomationContext of one pinned WeChat account.

Observation is explicit: :meth:`observe` captures every window of the account
once; all matching in a tick reuses those frames, and a located Shape is cached
so ``click_shape`` clicks where the match was actually found. ``View.is_match``
(pyxllib) decides a scene from its identity shapes through :meth:`match_shape`;
a ``main`` view is matched on the main window, a ``popup`` view on whichever
other window of the process satisfies it.

Navigation uses ``SceneNavigator`` over ``sceneJumpTarget`` edges: click the
edge's shape, then wait for the target scene. Waits are plain polling loops
with a deadline; the pyxllib generator actions remain available through
:meth:`run` for behavior-tree style code.
"""
from __future__ import annotations

import time
from typing import Any, Iterable

import numpy as np

from pyxllib.autogui import AutomationContext, CurView, SceneNavigator, Shape, View
from pyxllib.autogui.model import index_images

from . import assets
from .match import Match, clamp_box, crop, foreground_mask, locate, ocr_lines, text_matches
from .window import STANDARD_DPI, WeChatWindows, WindowFrame, input_top_for_height, raise_if_cancelled

DEFAULT_THRESHOLD = 90.0  # pixel similarity (%) for an image-matched shape
RESAMPLED_SMOOTH_SIGMA = 1.0  # non-96-DPI captures are resampled into the 96-DPI asset space
POLL_SECONDS = 0.25


class SceneNotFound(TimeoutError):
    """No expected scene appeared; ``frames`` holds the last observation for diagnosis."""

    def __init__(self, message: str, frames: list[WindowFrame]):
        super().__init__(message)
        self.frames = frames


class WeChatContext(AutomationContext):
    def __init__(self, windows: WeChatWindows, tree: list[dict[str, Any]] | None = None, *,
                 root=None, threshold: float = DEFAULT_THRESHOLD):
        self.windows = windows
        self.root = root
        self.tree = assets.load_tree(root) if tree is None else tree
        check_layout(self.tree, required=tree is None)
        self.threshold = threshold
        self.images = index_images(self.tree)
        self.navigator = SceneNavigator(self.tree)
        self.frames: list[WindowFrame] = []
        self._references: dict[str, np.ndarray] = {}
        self._located: dict[int, tuple[WindowFrame, Match]] = {}
        self._ocr: dict[tuple[int, tuple[int, int, int, int]], list[dict]] = {}
        self._layout_repaired = False

    # -- observation --------------------------------------------------------

    def observe(self) -> list[WindowFrame]:
        self.frames = self.windows.capture()
        self._located.clear()
        self._ocr.clear()
        return self.frames

    @property
    def main_frame(self) -> WindowFrame:
        if not self.frames:
            self.observe()
        return self.frames[0]

    def popup_frames(self) -> list[WindowFrame]:
        if not self.frames:
            self.observe()
        return self.frames[1:]

    def _candidate_frames(self, view: View) -> list[WindowFrame]:
        """Windows a view can appear in; ``windowClass`` narrows popups before any (OCR) matching."""
        raw = view.raw or {}
        if raw.get('window', 'main') == 'main':
            return [self.main_frame]
        suffix = str(raw.get('windowClass') or '')
        return [frame for frame in self.popup_frames() if frame.cls.endswith(suffix)]

    # -- static annotations ---------------------------------------------------

    def get_views(self, group: str = '', recursive: bool = False) -> list[View]:
        nodes = self.tree
        if group:
            folder = next((node for node in self.tree if node.get('type') == 'folder' and node.get('title') == group), None)
            nodes = folder.get('children', []) if folder else []
        result: list[View] = []

        def visit(items: Iterable[dict], depth: int) -> None:
            for item in items:
                if item.get('type') == 'image':
                    result.append(View(item))
                if item.get('children') and (recursive or item.get('type') == 'folder' or depth == 0):
                    visit(item['children'], depth + 1)
        visit(nodes, 0)
        return result

    def view(self, selector: View | int | str) -> View:
        if isinstance(selector, View):
            return selector
        if isinstance(selector, int) or str(selector).isdigit():
            node = self.images.get(int(selector))
        else:
            node = next((node for node in self.images.values() if node.get('title') == selector), None)
        if node is None:
            raise KeyError(f'微信资产中没有场景：{selector}')
        return View(node)

    def shape(self, view: View | int | str, title: str) -> Shape:
        found = self.view(view).get_shape(title)
        if found is None:
            raise KeyError(f'场景「{self.view(view).title}」没有标注「{title}」')
        return found

    def _reference(self, view: View) -> np.ndarray:
        if view.filename not in self._references:
            self._references[view.filename] = assets.read_image(view.filename, self.root)
        return self._references[view.filename]

    def _shape_box(self, shape: Shape, size: tuple[int, int]) -> tuple[int, int, int, int]:
        """Annotated box in pixels, anchored to the window edges, clamped to a ``size`` frame.

        Captures are already normalized to the assets' 96-DPI units. Window
        resizing moves anchors and extends pane regions without scaling icons. ``anchor``
        (``right``/``bottom``/``bottom-right``) keeps the distance to that edge
        of the reference frame; the default keeps the top-left offset.
        """
        box = shape.box()
        x, y, w, h = box['x'], box['y'], box['w'], box['h']
        anchor = str(shape.raw.get('anchor') or '')
        ref_w, ref_h = _reference_size(shape)
        if 'right' in anchor:
            x = size[0] - (ref_w - x)
        if 'bottom' in anchor:
            y = size[1] - (ref_h - y)
        view_title = shape.parent_view.title
        if view_title == '聊天面板' and shape.title == '消息区':
            # The transcript fills the space above the composer, with the
            # reference gutters; do not OCR or scroll inside the draft.
            w += size[0] - ref_w
            h += input_top_for_height(size[1]) - input_top_for_height(ref_h)
        elif (view_title, shape.title) in {('聊天面板', '输入框'), ('草稿待发送', '输入内容区')}:
            w += size[0] - ref_w
            bottom = y + h
            y = max(y, input_top_for_height(size[1]) + 8)
            h = max(0, bottom - y)
        return clamp_box((x, y, w, h), size)

    # -- matching -----------------------------------------------------------

    def locate_in(self, shape: Shape, frame: WindowFrame) -> Match | None:
        """Where ``shape`` is in ``frame`` if all of its enabled conditions hold."""
        raw = shape.raw
        box = self._shape_box(shape, frame.size)
        found: Match | None = None
        if shape.image_match_role.value:
            reference = crop(self._reference(shape.parent_view), self._shape_box(shape, _reference_size(shape)))
            if reference.shape[:2] != (box[3], box[2]):
                return None  # the window is too small to contain the annotated box
            radius = int(raw.get('jitterRadius') or 0) if raw.get('jitterEnabled') else 0
            mask = foreground_mask(reference) if raw.get('maskMode') == 'foreground' else None
            smooth = 0.0 if frame.dpi == STANDARD_DPI else RESAMPLED_SMOOTH_SIGMA
            found = locate(reference, frame.image, box, tolerance=int(raw.get('pixelTolerance') or 20),
                           radius=radius, mask=mask, smooth=smooth)
            if found.similarity < float(raw.get('minSimilarity') or self.threshold):
                return None
        if shape.ocr_match_role.value:
            target = str(raw.get('ocrText') or '')
            lines = self.ocr(frame, found.box if found else box)
            hits = [line for line in lines if text_matches(line['text'], target, raw.get('ocrMatchMode') or 'contains')]
            if not hits and not text_matches(''.join(line['text'] for line in lines), target, raw.get('ocrMatchMode') or 'contains'):
                return None
            if found is None:
                found = Match(box, 100.0)
        return found if found is not None else Match(box, 100.0)

    def match_shape(self, shape: Shape) -> bool:
        for frame in self._candidate_frames(shape.parent_view):
            found = self.locate_in(shape, frame)
            if found is not None:
                self._located[id(shape.raw)] = (frame, found)
                return True
        return False

    def scenes(self, *, update: bool = False) -> list[tuple[View, WindowFrame]]:
        """Every annotated scene visible now, with the window it was seen in."""
        if update or not self.frames:
            self.observe()
        visible = []
        for view in self.get_views('', recursive=True):
            for frame in self._candidate_frames(view):
                if self._view_matches(view, frame):
                    visible.append((view, frame))
                    break
        return visible

    def _view_matches(self, view: View, frame: WindowFrame) -> bool:
        identity = [shape for shape in view.get_shapes(include_groups=False) if shape.is_scene_identity]
        if not identity:
            return False
        located = {}
        for shape in identity:
            found = self.locate_in(shape, frame)
            if found is not None:
                located[id(shape.raw)] = (frame, found)
                if shape.scene_identity_role.name == 'decisive':
                    self._located.update(located)
                    return True
            elif shape.scene_identity_role.name == 'required':
                return False
        if any(shape.scene_identity_role.name == 'required' for shape in identity):
            self._located.update(located)
            return True
        return False

    def is_visible(self, view: View | int | str, *, update: bool = False) -> WindowFrame | None:
        view = self.view(view)
        if update or not self.frames:
            self.observe()
        return next((frame for frame in self._candidate_frames(view) if self._view_matches(view, frame)), None)

    def get_cur_view(self, update: bool = False) -> CurView | None:
        """Most specific scene of the main window (most identity shapes)."""
        main = [(view, frame) for view, frame in self.scenes(update=update) if frame.main]
        if not main:
            return None
        view, frame = max(main, key=lambda item: sum(shape.is_scene_identity for shape in item[0].get_shapes()))
        return CurView(view=view, frame=frame, scene_id=view.id)

    # -- OCR ------------------------------------------------------------------

    def ocr(self, frame: WindowFrame, box: tuple[int, int, int, int] | None = None, *, pad: int = 4) -> list[dict]:
        """OCR lines inside ``box`` (whole window when omitted), in window pixels; cached per tick."""
        if box is None:
            box = (0, 0, *frame.size)
        x, y, w, h = clamp_box((box[0] - pad, box[1] - pad, box[2] + 2 * pad, box[3] + 2 * pad), frame.size)
        key = (frame.hwnd, (x, y, w, h))
        if key not in self._ocr:
            self._ocr[key] = ocr_lines(crop(frame.image, (x, y, w, h)), (x, y))
        return self._ocr[key]

    def find_text(self, text: str, *, frame: WindowFrame | None = None, box=None, mode: str = 'exact') -> list[dict]:
        """OCR lines matching ``text`` (default exact) in one window or every window."""
        frames = [frame] if frame is not None else self.frames or self.observe()
        return [{**line, 'hwnd': item.hwnd} for item in frames for line in self.ocr(item, box)
                if text_matches(line['text'], text, mode)]

    # -- actions --------------------------------------------------------------

    def click_shape(self, view: View, shape: Shape, *, double: bool = False) -> None:
        located = self._located.get(id(shape.raw))
        if located is None:
            if not self.match_shape(shape):
                raise SceneNotFound(f'未找到「{view.title}/{shape.title}」，未点击', self.frames)
            located = self._located[id(shape.raw)]
        frame, found = located
        if isinstance(self.windows, WeChatWindows):
            self.windows.verify_frame_geometry(frame)
        self.windows.click(frame.hwnd, *found.center, double=double)

    def click(self, view: View | int | str, title: str, *, double: bool = False) -> None:
        view = self.view(view)
        self.click_shape(view, self.shape(view, title), double=double)

    def click_box(self, frame: WindowFrame, box, *, double: bool = False) -> None:
        x, y, w, h = box
        if isinstance(self.windows, WeChatWindows):
            self.windows.verify_frame_geometry(frame)
        self.windows.click(frame.hwnd, x + w / 2, y + h / 2, double=double)

    def repair_layout_once(self) -> bool:
        """Lazy repair: re-measure and align once when no known scene is recognized at all.

        Opening reuses a recorded alignment without capturing, so a miss with
        zero recognized scenes may be layout drift the record could not see.
        At most once per context; any recognized scene means the miss is not layout.
        """
        if self._layout_repaired or not hasattr(self.windows, 'ensure_aligned'):
            return False
        if self.scenes(update=True):
            return False
        self._layout_repaired = True
        self.windows.ensure_aligned(force=True, reason='scene_not_found')
        self._located.clear()
        self._ocr.clear()
        self.observe()
        return True

    def wait_for(self, *views: View | int | str, timeout: float = 5.0, absent: bool = False) -> tuple[View, WindowFrame] | None:
        """Poll until any of ``views`` is visible (or, with ``absent``, all are gone)."""
        targets = [self.view(view) for view in views]
        deadline = time.monotonic() + timeout
        while True:
            self.observe()
            hits = [(view, frame) for view in targets if (frame := self.is_visible(view)) is not None]
            if absent and not hits:
                return None
            if hits and not absent:
                return hits[0]
            if time.monotonic() >= deadline:
                if not absent and self.repair_layout_once():
                    deadline = time.monotonic() + timeout
                    continue
                names = '、'.join(view.title for view in targets)
                raise SceneNotFound(f'等待{"离开" if absent else ""}场景超时：{names}', self.frames)
            time.sleep(POLL_SECONDS)

    def wait_until(self, predicate, *, timeout: float = 5.0, message: str = '等待条件超时'):
        """Poll ``predicate(context)`` on fresh frames until it returns a truthy value."""
        deadline = time.monotonic() + timeout
        while True:
            self.observe()
            value = predicate(self)
            if value:
                return value
            if time.monotonic() >= deadline:
                raise SceneNotFound(message, self.frames)
            time.sleep(POLL_SECONDS)

    def go_scene(self, view: View | int | str, *, timeout: float = 5.0) -> View:
        """Follow ``sceneJumpTarget`` edges from any visible scene to ``view`` (shortest route)."""
        target = self.view(view)
        if self.is_visible(target, update=True):
            return target
        visible = self.scenes()
        routes = [route for current, _ in visible
                  if current.id is not None and (route := self.navigator.find_scene_route(current.id, target.id)) is not None]
        if not routes:
            if self.repair_layout_once():
                return self.go_scene(target, timeout=timeout)
            seen = '、'.join(current.title for current, _ in visible) or '未识别'
            raise SceneNotFound(f'没有从当前画面（{seen}）到「{target.title}」的标注路径', self.frames)
        for edge in min(routes, key=len):
            source = View(edge['image'])
            self.click_shape(source, Shape(edge['shape'], parent_view=source))
            self.wait_for(*edge['target_ids'], timeout=timeout)
        return target

    def run(self, action, *, timeout: float = 30.0):
        """Drive a pyxllib generator action (e.g. ``wait_scene``) to completion."""
        deadline = time.monotonic() + timeout
        try:
            while True:
                raise_if_cancelled(self.windows)
                next(action)
                if time.monotonic() >= deadline:
                    raise SceneNotFound('行为树动作超时', self.frames)
                time.sleep(POLL_SECONDS)
        except StopIteration as stop:
            return stop.value


def check_layout(tree: list[dict[str, Any]], *, required: bool = True) -> None:
    """Fail closed when the assets were captured under another standard layout.

    The stored assets must carry ``standardLayout`` equal to the code's
    ``STANDARD_LAYOUT``; synthetic in-memory trees may omit it.
    """
    import json
    from .window import STANDARD_LAYOUT
    recorded = assets.tree_layout(tree)
    if recorded is None and not required:
        return
    expected = json.loads(json.dumps(STANDARD_LAYOUT))
    if recorded != expected:
        raise RuntimeError(f'微信资产树的标准布局 {recorded} 与代码 STANDARD_LAYOUT {expected} 不一致，'
                           '请在标准布局下重采资产后再运行')


def _reference_size(shape: Shape) -> tuple[int, int]:
    raw = shape.parent_view.raw or {}
    return int(raw.get('width') or 1), int(raw.get('height') or 1)
