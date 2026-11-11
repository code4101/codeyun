"""Deep/malformed forwards cannot masquerade as verified text-only messages."""
import xml.etree.ElementTree as ET

from backend.core.messaging.wechat_content import required_material_error


def nested(body, count):
    for _ in range(count):
        root = ET.Element('msg')
        ET.SubElement(root, 'recordxml').text = body
        body = ET.tostring(root, encoding='unicode')
    return body


def error(body):
    message = {'message_type': 49, 'text': body,
               'attachments': {'kind': 'merged_forward', 'status': 'loaded', 'files': []}}
    return required_material_error([message], [message])


def test_deep_forward_file_is_required_before_model():
    assert '没有原件路径' in error(nested('<recordinfo><dataitem datatype="8"/></recordinfo>', 6))


def test_valid_nested_text_forward_does_not_require_files():
    assert error(nested('<recordinfo><dataitem datatype="1"/></recordinfo>', 6)) is None


def test_uninspected_depth_blocks_instead_of_claiming_text_only():
    assert '嵌套过深' in error(nested('<recordinfo/>', 17))


def test_malformed_nested_forward_blocks():
    assert '无法解析' in error(nested('<recordinfo><broken>', 1))
