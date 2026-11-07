import pytest

from backend.core.fanxiu.runtime_gui.exchange_shop import resolve_exchange_shop_item, exchange_scroll_direction


LIST_BOX = {"x": 50, "y": 300, "w": 800, "h": 600}
ROW_BOXES = [
    {"x": 50, "y": 300 + index * 180, "w": 800, "h": 160}
    for index in range(3)
]


@pytest.mark.parametrize('title_y,title_h,expected', [
    (298, 39, 'up'),
    (490, 38, 'visible'),
    (1299, 39, 'down'),
])
def test_visible_title_clipped_by_list_bounds_requires_scroll(title_y, title_h, expected):
    items = [{'goods_id': 8230019, 'name': '封魔秘传自选匣'}]
    lines = [{'text': '封魔秘传自选匣', 'x': 204, 'y': title_y, 'w': 250, 'h': title_h}]
    bounds = {'x': 50, 'y': 330, 'w': 790, 'h': 990}
    assert exchange_scroll_direction(lines, items=items, goods_id=8230019,
                                     product_list_box=bounds) == expected
    assert exchange_scroll_direction(lines, items=items, goods_id=8230019) == 'visible'


def test_resolves_exact_normalized_name_inside_product_list() -> None:
    target = resolve_exchange_shop_item(
        [
            {"text": "玄灵丹·珍", "x": 210, "y": 510, "w": 150, "h": 30},
            {"text": "玄灵丹珍", "x": 210, "y": 100, "w": 150, "h": 30},
        ],
        product_list_box=LIST_BOX,
        product_row_boxes=ROW_BOXES,
        expected_name="玄灵丹·珍",
    )

    assert (target.x, target.y, target.row_index) == (285.0, 525.0, 2)


def test_scrolled_title_in_annotated_gap_uses_its_own_price():
    lines = [
        {"text": "玄灵丹珍", "x": 207, "y": 834, "w": 174, "h": 38},
        {"text": "所需：60", "x": 205, "y": 897, "w": 191, "h": 28},
        {"text": "10", "x": 373, "y": 1079, "w": 23, "h": 28},
    ]
    args = dict(product_list_box={"x": 49, "y": 328, "w": 792, "h": 976},
                product_row_boxes=[{"x": 54, "y": y, "w": 783, "h": 160}
                                   for y in (328, 508, 688, 868, 1048)],
                expected_name="玄灵丹·珍", scrolled_rows=True)
    assert resolve_exchange_shop_item(lines, expected_unit_price=60, **args).y == 853
    with pytest.raises(RuntimeError, match="唯一命中数为 0"):
        resolve_exchange_shop_item(lines, expected_unit_price=10, **args)


def test_duplicate_name_uses_left_current_price_not_crossed_out_original() -> None:
    target = resolve_exchange_shop_item(
        [
            {"text": "诛首秘法残页", "x": 210, "y": 330, "w": 180, "h": 30},
            {"text": "2500", "x": 220, "y": 385, "w": 60, "h": 25},
            {"text": "5000", "x": 520, "y": 385, "w": 60, "h": 25},
            {"text": "诛首秘法残页", "x": 210, "y": 510, "w": 180, "h": 30},
            {"text": "5000", "x": 220, "y": 565, "w": 60, "h": 25},
            {"text": "10000", "x": 520, "y": 565, "w": 75, "h": 25},
        ],
        product_list_box=LIST_BOX,
        product_row_boxes=ROW_BOXES,
        expected_name="诛首秘法残页",
        expected_unit_price=5000,
    )

    assert (target.x, target.y, target.row_index) == (300.0, 525.0, 2)
    assert target.current_unit_price == 5000


def test_crossed_out_original_price_alone_cannot_match_current_price() -> None:
    with pytest.raises(RuntimeError, match="唯一命中数为 0"):
        resolve_exchange_shop_item(
            [
                {"text": "诛首秘法残页", "x": 210, "y": 330, "w": 180, "h": 30},
                {"text": "5000", "x": 520, "y": 385, "w": 60, "h": 25},
            ],
            product_list_box=LIST_BOX,
            product_row_boxes=ROW_BOXES,
            expected_name="诛首秘法残页",
            expected_unit_price=5000,
        )


def test_item_or_currency_glyph_number_before_price_is_not_treated_as_price() -> None:
    target = resolve_exchange_shop_item(
        [
            {"text": "灵晶碎片仙", "x": 210, "y": 330, "w": 180, "h": 30},
            {"text": "2", "x": 330, "y": 385, "w": 8, "h": 20},
            {"text": "2000", "x": 370, "y": 385, "w": 60, "h": 25},
        ],
        product_list_box=LIST_BOX,
        product_row_boxes=ROW_BOXES,
        expected_name="灵晶碎片·仙",
        expected_unit_price=2000,
    )

    assert target.row_index == 1
    assert target.current_unit_price == 2000


def test_explicit_owned_state_suffix_is_not_part_of_runtime_product_name() -> None:
    target = resolve_exchange_shop_item(
        [
            {"text": "乌龙夺[已认主]", "x": 210, "y": 330, "w": 220, "h": 30},
            {"text": "5000", "x": 370, "y": 385, "w": 60, "h": 25},
        ],
        product_list_box=LIST_BOX,
        product_row_boxes=ROW_BOXES,
        expected_name="乌龙夺",
        expected_unit_price=5000,
    )

    assert target.row_index == 1
    assert target.current_unit_price == 5000


def test_duplicate_exact_rows_fail_closed_when_price_is_still_ambiguous() -> None:
    with pytest.raises(RuntimeError, match="唯一命中数为 2"):
        resolve_exchange_shop_item(
            [
                {"text": "玄灵丹·珍", "x": 210, "y": 330, "w": 150, "h": 30},
                {"text": "60", "x": 220, "y": 385, "w": 40, "h": 25},
                {"text": "玄灵丹·珍", "x": 210, "y": 510, "w": 150, "h": 30},
                {"text": "60", "x": 220, "y": 565, "w": 40, "h": 25},
            ],
            product_list_box=LIST_BOX,
            product_row_boxes=ROW_BOXES,
            expected_name="玄灵丹·珍",
            expected_unit_price=60,
        )
