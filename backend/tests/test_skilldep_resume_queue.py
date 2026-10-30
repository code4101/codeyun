from backend.core.skilldep_materials.resume_queue import LOGIN_NOTE, mark_login_partial


class Hub:
    device_id, device_name = 'dev', 'Dev'

    def __init__(self):
        self.recs = {}

    def register(self, mid, rec):
        self.recs[mid] = rec

    def acquisitions(self, mid):
        return [self.recs[mid]] if mid in self.recs else []


def test_login_hit_stays_partial_with_note_once():
    hub = Hub()
    rec = {'device_id': 'dev', 'status': 'partial', 'path': 'F:/x', 'size_bytes': 5, 'manifest_path': 'F:/m.json',
           'manifest_sha256': 'ab', 'availability': 'windows_local', 'scope': {'items': 3, 'note': '停止：验证码页'}}
    item = {'material_id': 'sd-1', 'record': rec}
    res = mark_login_partial(hub, item)
    got = hub.recs['sd-1']
    assert res['registered'] and got['status'] == 'partial' and got['path'] == 'F:/x'
    assert got['scope'] == {'items': 3, 'note': f'停止：验证码页；{LOGIN_NOTE}'}
    again = mark_login_partial(hub, {'material_id': 'sd-1', 'record': got})
    assert again['skipped']
