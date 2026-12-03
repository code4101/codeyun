"""d4：一次粘贴多文件、合并转发图片/文件 picks 回读、长文本分段、@多人。"""
import hashlib
from pathlib import Path

import pytest

from backend.core.messaging import wechat_media_delivery as md
from backend.core.messaging.wechat_vision import actions
from backend.tests.test_wechat_send_images import Context, scene  # noqa: F401


def file_row(local_id, path, **over):
    data = Path(path).read_bytes()
    appmsg = {'app_type': 6, 'title': Path(path).name, 'total_size': len(data), 'md5': hashlib.md5(data).hexdigest()}
    return {'local_id': local_id, 'local_type': 49, 'appmsg': {**appmsg, **over}}


def test_send_files_one_paste_one_click(scene, monkeypatch):  # noqa: F811
    monkeypatch.setattr(actions, 'draft_shows_file', lambda ctx, name: False)  # card name: logged only
    context = Context()
    paths = [Path('C:/a.txt'), Path('C:/b.png')]
    result = actions.send_files(context, '群', paths, copy_to_clipboard=context.pasted.append)
    assert context.pasted == [paths] and context.clicks.count(('草稿待发送', '发送按钮')) == 1
    assert result['card_name_seen'] == [False, None] and result['preview_similarity'] == [None, 10.0]


def test_files_in_order(tmp_path):
    a, b = tmp_path / 'a.txt', tmp_path / 'b.txt'
    a.write_text('one'), b.write_text('two')
    entries = [('file', a), ('file', b)]
    rows = [file_row(66, b), file_row(65, a)]
    assert [r['local_id'] for r in md.files_in_order(rows, entries)] == [65, 66]
    assert md.files_in_order(rows, entries[::-1]) is None  # wrong order
    assert md.files_in_order(rows[:1], entries) is None  # one missing
    assert md.files_in_order([file_row(65, a, total_size=1), file_row(66, b)], entries) is None  # size differs
    assert md.files_in_order([file_row(65, a, md5='0' * 32), file_row(66, b)], entries) is None  # md5 differs


def test_mixed_image_may_arrive_as_file(tmp_path):
    img, txt = tmp_path / 'p.png', tmp_path / 't.txt'
    img.write_bytes(b'png'), txt.write_text('t')
    md5 = hashlib.md5(b'png').hexdigest()
    as_image = {'local_id': 1, 'local_type': 3, 'message_content': f'<msg><img md5="{md5}" /></msg>'}
    for first in (as_image, file_row(1, img)):
        assert md.files_in_order([first, file_row(2, txt)], [('image', img), ('file', txt)])


def test_attachment_entry_kinds(tmp_path):
    from PIL import Image
    png, txt = tmp_path / 'a.png', tmp_path / 'a.txt'
    Image.new('RGB', (8, 8)).save(png)
    txt.write_text('x')
    assert md.attachment_entry(png) == ('image', png.resolve()) and md.attachment_entry(txt) == ('file', txt.resolve())


def test_send_file_exposes_human_name_and_cleans_temporary_link(tmp_path, monkeypatch):
    source = tmp_path / f"{'a' * 64}.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    observed = {}

    def fake_send(recipient, path, **kwargs):
        observed["name"] = Path(path).name
        observed["bytes"] = Path(path).read_bytes()
        observed["temporary_path"] = Path(path)
        return {"kind": "file", "path": str(path)}

    monkeypatch.setattr(md, "_send_attachment", fake_send)
    result = md.send_file(
        "wxid_reader",
        source,
        sender_account_id="wxid_bot",
        filename="界面设计模式 第2版 - Jenifer Tidwell.pdf",
    )

    assert observed["name"] == "界面设计模式 第2版 - Jenifer Tidwell.pdf"
    assert observed["bytes"] == source.read_bytes()
    assert not observed["temporary_path"].exists()
    assert result["path"] == str(source.resolve())
    assert result["filename"] == observed["name"]


def test_display_attachment_filename_blocks_paths_and_wrong_extension():
    assert md.display_attachment_filename("../../书名?.pdf", ".pdf") == "书名.pdf"
    assert md.display_attachment_filename("报告", ".pdf") == "报告.pdf"
    assert md.display_attachment_filename("CON.txt", ".txt") == "_CON.txt"


def test_forward_item_matches_image_and_file():
    image = {'kind': 'image', 'md5': 'ab' * 16}
    file = {'kind': 'file', 'file_name': 'r.txt', 'size': 12}
    items = [{'datatype': 2, 'full_md5': 'AB' * 16}, {'datatype': 8, 'file_name': 'r.txt', 'data_size': 12},
             {'datatype': 1, 'text': 'hello world'}]
    assert md.forward_items_match(items, [image, file, 'hello'])
    assert not md.forward_items_match(items, [file, image, 'hello'])
    assert not md.forward_items_match([items[0], {**items[1], 'data_size': 13}, items[2]], [image, file, 'hello'])


class Storage:
    def __init__(self, rows):
        self.rows = rows

    def list_messages(self, chat_id, local_id=None, limit=30, include_resources=False):
        return {'items': [r for r in self.rows if local_id is None or r['local_id'] == local_id]}

    def message_resources(self, chat_id, local_id):
        return {'items': []}


def test_forward_pick_resolves_file_and_text(monkeypatch):
    rows = [{'local_id': 5, 'local_type': 49, 'appmsg': {'app_type': 6, 'title': 'r.txt', 'total_size': 12}},
            {'local_id': 6, 'local_type': 1, 'message_text': '这是一条足够长的唯一文本消息用于定位'}]
    storage = Storage(rows)
    gui, expect = md.forward_pick(storage, 'g', {'local_id': 5})
    assert gui == {'file': 'r.txt'} and expect['size'] == 12
    gui, expect = md.forward_pick(storage, 'g', {'local_id': 6})
    assert isinstance(gui, str) and expect['kind'] == 'text' and gui in rows[1]['message_text']
    assert md.forward_pick(storage, 'g', 'key') == ('key', 'key')
    with pytest.raises(ValueError):
        md.forward_pick(storage, 'g', {'local_id': 9})
    monkeypatch.setattr(md, 'image_sources', lambda resources: ('thumb', 'orig'))
    storage.rows.append({'local_id': 7, 'local_type': 3, 'message_content': f'<msg><img md5="{"c" * 32}" /></msg>'})
    gui, expect = md.forward_pick(storage, 'g', {'local_id': 7})
    assert gui == {'image': 'thumb', 'original': 'orig'} and expect == {'kind': 'image', 'md5': 'c' * 32, 'local_id': 7}


def test_record_items_feed_forward_match():
    xml = ('<msg><appmsg><type>19</type><recorditem><![CDATA[<recordinfo><datalist>'
           '<dataitem datatype="2"><fullmd5>' + 'd' * 32 + '</fullmd5></dataitem>'
           '<dataitem datatype="8"><datatitle>r.txt</datatitle><datasize>12</datasize></dataitem>'
           '</datalist></recordinfo>]]></recorditem></appmsg></msg>')
    expects = [{'kind': 'image', 'md5': 'd' * 32}, {'kind': 'file', 'file_name': 'r.txt', 'size': 12}]
    assert md.forward_items_match(md.forward_record_items({'message_content': xml}, expects), expects)


def test_split_long_text():
    assert md.split_long_text('短句') == ['短句']
    text = '第一段。' * 300 + '\n' + 'Second part. ' * 120
    segments = md.split_long_text(text, 1500)
    assert len(segments) > 1 and all(len(s) <= 1500 for s in segments)
    assert all(s.startswith(f'({i}/{len(segments)}) ') for i, s in enumerate(segments, 1))
    assert segments[0].endswith(('。', '.'))
    rebuilt = ''.join(s.split(') ', 1)[1] for s in segments).replace(' ', '').replace('\n', '')
    assert rebuilt == text.replace('\n', '').replace(' ', '')
    assert all(len(s) <= 60 for s in md.split_long_text('a' * 500, 60))  # hard cut without sentence ends
    with pytest.raises(ValueError):
        md.split_long_text(' \n ')


def test_send_long_text_stops_at_first_failure(monkeypatch):
    sent = []

    def send_text(recipient, text, **kwargs):
        if len(sent) == 1:
            raise TimeoutError('readback')
        sent.append(text)
        return {'local_id': len(sent), 'server_id': 's', 'text': text}
    monkeypatch.setattr(md, 'send_text', send_text)
    with pytest.raises(TimeoutError) as caught:
        md.send_long_text('g', '一句话。' * 100, sender_account_id='me', limit=100)
    assert caught.value.segments_sent == 1 and caught.value.committed is True


class MentionContext(Context):
    def __init__(self):
        super().__init__()
        self.typed = []

    def type_text(self, hwnd, text):
        self.typed.append(text)

    def click_box(self, *args):
        pass

    def wait_until(self, *args, **kwargs):
        pass


def test_mention_send_two_members(scene, monkeypatch):  # noqa: F811
    popup = type('P', (), {'hwnd': 9})()
    monkeypatch.setattr(actions, '_wait_popup', lambda ctx, pred, timeout=4.0: popup)
    monkeypatch.setattr(actions, 'mention_rows', lambda lines, name: [{'x': 0, 'y': 0, 'w': 1, 'h': 1}])
    MentionContext.ocr = lambda self, frame: []
    MentionContext.observe = lambda self: []
    context = MentionContext()
    result = actions.mention_send(context, '群', ['甲', '乙'], 'hi')
    assert context.typed == ['@', '@', 'hi'] and result['mentioned'] == ['甲', '乙']
    with pytest.raises(ValueError):
        actions.mention_send(MentionContext(), '群', ['甲', '甲'], 'hi')


def test_split_long_text_keeps_line_breaks_and_rejoins():
    from backend.core.messaging import wechat_media_delivery as md
    paras = [f"第{i}段" + "字" * 380 + "。" for i in range(7)]
    text = "\n".join(paras[:3]) + "\n\n" + "\n".join(paras[3:])
    segments = md.split_long_text(text, 1600)
    assert [s[:5] for s in segments] == ["(1/2)", "(2/2)"]
    bodies = [s.split(" ", 1)[1] for s in segments]
    assert all(len(s) <= 1600 for s in segments) and "\n" in bodies[0]
    assert "\n".join(bodies) == text
    assert md.split_long_text("一\n\n二\n") == ["一\n\n二"]


def test_image_match_perceptual_after_recompression(tmp_path):
    from PIL import Image, ImageDraw
    from backend.core.messaging import wechat_media_delivery as md
    big = Image.new("RGB", (1600, 1067), "white")
    draw = ImageDraw.Draw(big)
    for i in range(0, 1600, 97):
        draw.rectangle([i, (i * 7) % 900, i + 60, (i * 7) % 900 + 150], fill=((i * 3) % 255, 80, 200 - i % 200))
    src, small, other = tmp_path / "a.png", tmp_path / "b.jpg", tmp_path / "c.jpg"
    big.save(src)
    big.resize((1280, 854)).save(small, quality=60)
    Image.new("RGB", (1280, 854), "black").save(other)
    assert md.image_match(src, src) == "md5"
    assert md.image_match(src, small) == "perceptual"
    assert md.image_match(src, other) is None
    big.resize((1280, 1280)).save(other)
    assert md.image_match(src, other) is None  # aspect differs
