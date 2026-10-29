from backend.core.fanxiu.data_annotation.tasks.domain_equipment import _quantity


def test_material_quantity_uses_shape_crop_when_full_frame_misses_counter():
    class Context:
        def __init__(self):
            self.crops = []

        def cur_frame(self, *, update):
            assert update
            return "frame"

        def ocr_fragments_in_shapes(self, scene, shapes, *, padding, crop, frame_data_url):
            assert (scene, shapes, padding, frame_data_url) == (819, ["材料数量"], 0, "frame")
            self.crops.append(crop)
            return [{"text": "1267/7"}] if crop else []

    context = Context()
    operation = _quantity(context, 819, "材料数量")
    try:
        next(operation)
    except StopIteration as finished:
        assert finished.value == (1267, 7)
    else:
        raise AssertionError("complete counter must not wait for another frame")
    assert context.crops == [False, True]
