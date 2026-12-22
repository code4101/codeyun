"""兑换宝阁公共导航：在已有商店中定位商品并打开经核对的详情。

调用者提供商店/购买框资产和商品名称、单价；本模块负责滚动、瞬态等待、
OCR 行对齐和详情核对，不分配预算、不设置数量、不点击购买。确认消费仍
由上层购买器根据 Runtime 身份与资源授权完成。错误保留商品和换页证据。
"""
from __future__ import annotations

import json
import re
from uuid import uuid4
from typing import Any

from backend.core.fanxiu.data_annotation.ocr_spatial import group_ocr_tokens as _group_ocr_tokens
from backend.core.fanxiu.runtime_gui import ocr_name_similarity
from backend.core.fanxiu.runtime_gui.exchange_shop import resolve_exchange_shop_item

COMMON_SHOP_DIALOG_SCENE = 566
# #519 实测：快速短滑不能移动此滚动容器；换页沿用已验证的慢滑参数。
SHOP_TRAVERSAL_RATIO = 0.9
SHOP_TRAVERSAL_DURATION_SECONDS = 0.8


def _compact(value: Any) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(value or ""))


def _verify_dialog(
    context: Any,
    *,
    name: str,
    unit_price: int,
    dialog_scene: int = COMMON_SHOP_DIALOG_SCENE,
    label: str = "兑换宝阁",
) -> None:
    title = context.ocr_text_in_shapes(
        dialog_scene,
        ("商品标题",),
        padding=10,
    )
    if ocr_name_similarity(_compact(name), _compact(title)) < 0.78:
        raise RuntimeError(f"{label}：购买框商品未对齐 {name}：{title}")
    values, text = context.ocr_numbers_in_shapes(
        dialog_scene,
        ("价格",),
        padding=8,
    )
    digits = re.sub(r"\D+", "", str(text or ""))
    if int(unit_price) not in {int(value) for value in values} and str(unit_price) not in digits:
        raise RuntimeError(
            f"{label}：{name} 单价未对齐 Runtime {unit_price}：{text}"
        )

def open_exchange_shop_product(
    context: Any,
    *,
    name: str,
    unit_price: int,
    max_scrolls: int,
    shop_scene: int,
    product_list_shape: str = "商品列表",
    product_row_shapes: tuple[str, ...] = (
        "商品行1",
        "商品行2",
        "商品行3",
        "商品行4",
        "商品行5",
    ),
    dialog_scene: int = COMMON_SHOP_DIALOG_SCENE,
    label: str = "兑换宝阁",
    prefer_current_viewport: bool = False,
    traversal_ratio: float = SHOP_TRAVERSAL_RATIO,
    traversal_duration_seconds: float = SHOP_TRAVERSAL_DURATION_SECONDS,
    row_ocr_aliases: tuple[str, ...] = (),
):
    """Find the next planned product by live row identity before clicking it.

    The row remove/reorder contract differs across activity shop variants, so
    callers must pass the shop geometry instead of assuming Runtime order maps
    onto GUI rows. Every click is gated by live name+unit-price alignment.
    ``prefer_current_viewport`` first checks a fresh visible page; a miss still
    uses the complete bounded traversal below. It never reuses old row positions.
    A failed traversal saves the first 128 rejected OCR observations and formal
    row geometry under CodeYun's temp directory; the exception names that file.
    This preserves origin-page evidence instead of reporting only the last miss.
    """

    if not 0 < traversal_ratio <= 1 or traversal_duration_seconds <= 0:
        raise ValueError("商品滚动比例须在(0,1]，时长须为正数")

    view = context.view(shop_scene)
    product_list = view.get_shape(product_list_shape)
    rows = [view.get_shape(shape) for shape in product_row_shapes]
    if product_list is None or any(row is None for row in rows):
        raise RuntimeError(f"{label}：缺少 #{shop_scene} 商品列表正式几何")

    observations: list[dict[str, Any]] = []
    compact_aliases = {_compact(alias) for alias in row_ocr_aliases}

    def record_miss(tokens, *, page: int, stage: str, reason: str) -> None:
        # Keep the origin observations when a caller permits a long traversal.
        # Successful navigation performs no diagnostic file I/O or extra OCR.
        if len(observations) < 128:
            observations.append({
                "page": page, "stage": stage, "reason": reason,
                "tokens": list(tokens),
            })

    def resolve_visible_product(tokens, *, expected_price=unit_price):
        # Preserve both linked product lines and standalone numeric prices;
        # the same resolver gates the optional shortcut and normal traversal.
        tokens = tuple(tokens)
        grouped_lines = _group_ocr_tokens(tokens)
        lines = tuple(
            {**line, "text": name} if _compact(line.get("text")) in compact_aliases else line
            for line in grouped_lines
        ) + tuple(
            token for token in tokens
            if re.fullmatch(r"\d+", _compact(token.get("text")))
        )
        return resolve_exchange_shop_item(
            lines, product_list_box=product_list.box(),
            product_row_boxes=[row.box() for row in rows],
            expected_name=name, expected_unit_price=expected_price,
            # A drag leaves titles between the original annotated row bands.
            # Anchor the price window to the live title, using annotations only
            # for column bounds/scale, including on a reused current viewport.
            scrolled_rows=True,
        )

    if prefer_current_viewport:
        shortcut_tokens = tuple(context.full_frame_ocr_tokens(update=True))
        try:
            target = resolve_visible_product(shortcut_tokens)
        except RuntimeError as exc:
            # A transient/occluded/missing row is a shortcut miss, not proof
            # that the product is absent. The original traversal owns recovery.
            record_miss(shortcut_tokens, page=-1, stage="current_viewport", reason=str(exc))
        else:
            context.click_frame_point(shop_scene, target.x, target.y)
            landed = yield from context.wait_scene(
                [dialog_scene], wait=15.0,
                label=f"{label}：当前可见页等待 {name} 购买框",
            )
            _verify_dialog(
                context, name=name, unit_price=unit_price,
                dialog_scene=dialog_scene, label=label,
            )
            return landed

    # A completed purchase may remove or reorder rows.  Re-establish the list
    # origin before resolving every next action, then scan from top to bottom.
    # ``scroll_shape_content`` follows the same direction contract as the
    # auto-configurator: ``up`` returns to the top and ``down`` advances to
    # later rows.
    for _attempt in range(max(0, int(max_scrolls)) + 1):
        changed = yield from context.scroll_shape_content(
            shop_scene,
            product_list_shape,
            direction="up",
            ratio=traversal_ratio,
            duration=traversal_duration_seconds,
            unchanged_confirmations=2,
        )
        if not changed:
            break
    else:
        raise RuntimeError(f"{label}：商品列表在有界次数内未能归顶")

    last_error = ""
    page_changes = 0
    for scroll_index in range(max(0, int(max_scrolls)) + 1):
        # The shop title/wallet become ready before its rows finish rerendering
        # after a purchase.  Re-sample the same viewport before scrolling so a
        # transient empty/old frame cannot skip a target that appears at row 1.
        for recognition_attempt in range(3):
            raw_tokens = tuple(context.full_frame_ocr_tokens(update=True))
            # Product names need their linked Paddle parent line, while a
            # price may share that line with ``所需：``.  Preserve raw pure-
            # numeric word tokens for price disambiguation instead of
            # weakening the resolver to accept arbitrary embedded numbers.
            try:
                target = resolve_visible_product(raw_tokens)
            except RuntimeError as exc:
                last_error = str(exc)
                record_miss(
                    raw_tokens, page=scroll_index,
                    stage=f"full_frame_{recognition_attempt}", reason=last_error,
                )
                if recognition_attempt < 2:
                    # A list drag can leave a persistent item-description
                    # tooltip over row 1.  Clear it through the formal inert
                    # shop title before deciding that the product is absent.
                    context.click_shape_center(shop_scene, "兑换宝阁标题")
                    yield from context.wait_action_settle(0.35)
                continue
            context.click_frame_point(shop_scene, target.x, target.y)
            landed = yield from context.wait_scene(
                [dialog_scene],
                wait=15.0,
                label=f"{label}：等待 {name} 购买框",
            )
            _verify_dialog(
                context, name=name, unit_price=unit_price, dialog_scene=dialog_scene, label=label
            )
            return landed

        # Full-frame OCR can merge the item title with rotating effect text
        # below it (observed: 咒残页 -> 九转炽阳).  A cropped pass over the
        # formal list restores the product line while retaining global row
        # coordinates.  Keep this as a fallback so the common fast path stays
        # cheap.
        context.click_shape_center(shop_scene, "兑换宝阁标题")
        yield from context.wait_action_settle(0.35)
        cropped_tokens = tuple(context.ocr_tokens_in_shapes(
            shop_scene,
            (product_list_shape,),
            padding=0,
            crop=True,
        ))
        try:
            target = resolve_visible_product(cropped_tokens)
        except RuntimeError as exc:
            last_error = str(exc)
            record_miss(cropped_tokens, page=scroll_index, stage="cropped", reason=last_error)
        else:
            context.click_frame_point(shop_scene, target.x, target.y)
            landed = yield from context.wait_scene(
                [dialog_scene],
                wait=15.0,
                label=f"{label}：等待 {name} 购买框",
            )
            _verify_dialog(
                context, name=name, unit_price=unit_price, dialog_scene=dialog_scene, label=label
            )
            return landed

        if scroll_index >= max_scrolls:
            break
        page_ratio = traversal_ratio
        try:
            title = resolve_visible_product(cropped_tokens, expected_price=None)
        except RuntimeError:
            pass
        else:
            # The name alone can guide a scroll, never a click. A full swipe
            # can skip a bottom row before its price is entirely visible.
            viewport = product_list.box()
            if title.y >= viewport["y"] + viewport["h"] - rows[-1].box()["h"]:
                page_ratio = min(page_ratio, 0.35)
        changed = yield from context.scroll_shape_content(
            shop_scene,
            product_list_shape,
            direction="down",
            ratio=page_ratio,
            duration=traversal_duration_seconds,
            unchanged_confirmations=2,
        )
        if not changed:
            break
        page_changes += 1
    # 换页次数是本轮遍历的实际证据：0 次说明列表没有位移，
    # 此时"未找到"不能当作"商品不存在"，两者必须能被区分。
    from backend.core.temp_paths import codeyun_temp_root

    try:
        evidence_path = codeyun_temp_root("fanxiu-shop-navigation") / f"failure_{uuid4().hex}.json"
        evidence_path.write_text(json.dumps({
            "shop_scene": shop_scene, "expected_name": name,
            "expected_unit_price": unit_price, "page_changes": page_changes,
            "last_error": last_error, "last_page": scroll_index,
            "product_list_box": product_list.box(),
            "product_row_boxes": [row.box() for row in rows],
            "observations": observations,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        diagnostic = f"；导航证据：{evidence_path}"
    except OSError as exc:
        # A disk failure must not hide the original navigation failure.
        diagnostic = f"；导航证据写入失败：{exc}"
    raise RuntimeError(
        f"{label}：有界滚动后未找到商品 {name}({unit_price})："
        f"换页 {page_changes} 次，{last_error}{diagnostic}"
    )
