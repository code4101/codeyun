from sqlalchemy import event
from sqlmodel import Session

from backend.models import ResourceAccessGrant
from backend.tests.test_project_graph_files import library, prg  # noqa: F401  (fixture reuse)


def test_head_reports_revision_and_access_without_loading_content(library):
    c, owner, engine = library
    rid = c.post('/files', json={'title': 'live', 'content': prg()}).json()['id']
    statements = []
    event.listen(engine, 'before_cursor_execute', lambda *a: statements.append(a[2]))
    head = c.get(f'/files/{rid}/head').json()
    assert head['revision'] == 1 and head['role'] == 'manager' and head['collaborative'] is False and head['updatedAt'] > 0
    graph_reads = [s for s in statements if 'graphresource' in s.lower()]
    assert graph_reads and all('content' not in s.lower() and 'original' not in s.lower() for s in graph_reads)
    assert c.put(f'/files/{rid}/content', json={'content': prg(b'next'), 'expectedRevision': 1}).json()['revision'] == 2
    assert c.get(f'/files/{rid}/head').json()['revision'] == 2


def test_head_acl_viewer_revocation_folder_and_deletion(library):
    c, owner, engine = library
    rid = c.post('/files', json={'title': 'shared', 'content': prg()}).json()['id']
    folder = c.post('/files', json={'title': 'dir', 'kind': 'folder'}).json()['id']
    assert c.get(f'/files/{folder}/head').status_code == 404
    owner['id'] = 2
    assert c.get(f'/files/{rid}/head').status_code == 404
    with Session(engine) as s:
        grant = ResourceAccessGrant(resource_type='project_graph', resource_id=str(rid),
            subject_key='user:2', subject_type='user', subject_user_id=2, role='viewer')
        s.add(grant); s.commit(); grant_id = grant.id
    assert c.get(f'/files/{rid}/head').json()['role'] == 'viewer'
    with Session(engine) as s:
        grant = s.get(ResourceAccessGrant, grant_id); grant.role = 'deny'; s.add(grant); s.commit()
    assert c.get(f'/files/{rid}/head').status_code == 404
    owner['id'] = 1
    assert c.delete(f'/files/{rid}').status_code == 200
    assert c.get(f'/files/{rid}/head').status_code == 404
