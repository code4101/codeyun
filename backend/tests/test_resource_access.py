"""One grant resolver for documents and graphs: same grants → same role everywhere."""
import itertools

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.core.notes import documents as note_docs
from backend.core.access import resource_access as access
from backend.core.resources.catalog import resource_role
from backend.models import NoteNode, ResourceAccessGrant, User

USER = User(id=2, username='user2', hashed_password='', is_active=True)


@pytest.mark.parametrize('grants, user, expected', [
    ({}, USER, None),
    ({'anonymous': 'viewer'}, None, 'viewer'),
    ({'authenticated': 'viewer'}, None, None),  # 注册用户 never includes guests.
    ({'user:2': 'viewer', 'authenticated': 'editor'}, USER, 'editor'),  # Functions stack.
    ({'user:2': 'deny', 'authenticated': 'editor', 'anonymous': 'viewer'}, USER, 'deny'),  # A user deny wins.
    ({'authenticated': 'deny', 'anonymous': 'viewer'}, USER, 'viewer'),  # A shared deny only cancels itself.
])
def test_resolver_stacks_functions_and_user_deny_wins(grants, user, expected):
    assert access.resolve_role(grants, user) == expected


def test_own_grants_override_inherited_per_subject_and_inheritance_is_capped():
    inherited = access.merge_inherited([{'user:2': 'viewer', 'authenticated': 'deny'}, {'user:2': 'manager'}])
    assert inherited == {'user:2': access.ROLE_CAPABILITIES['editor']}  # Union, capped, capped at 编辑; parent denies stay there.
    assert access.resolve_role({}, USER, inherited=inherited) == 'editor'
    assert access.resolve_role({'user:2': 'viewer'}, USER, inherited=inherited) == 'viewer'
    assert access.resolve_role({'user:2': 'deny'}, USER, inherited=inherited) == 'deny'
    assert access.capabilities('editor', USER) == {'view': True, 'download': True, 'edit': True, 'manage': False}
    assert access.capabilities('editor', None) == {'view': True, 'download': True, 'edit': False, 'manage': False}


def test_null_capabilities_keep_legacy_role_meaning_and_explicit_ones_win():
    row = lambda role, caps=None: type('Row', (), {'subject_key': 'user:2', 'role': role, 'capabilities': caps})()
    assert access.row_grants([row('deny')]) == {'user:2': frozenset()}
    assert access.row_grants([row('viewer')]) == {'user:2': {'view', 'download'}}
    assert access.row_grants([row('editor')]) == {'user:2': {'view', 'download', 'edit'}}
    assert access.row_grants([row('manager')]) == {'user:2': {'view', 'download', 'edit', 'manage'}}
    assert access.row_grants([row('bogus')]) == {}
    # Explicit column: 查看 without 下载; 编辑 always includes 查看.
    assert access.row_grants([row('viewer', ['view'])]) == {'user:2': {'view'}}
    assert access.row_grants([row('viewer', ['edit'])]) == {'user:2': {'view', 'edit'}}
    assert access.role_of({'view'}) == 'viewer' and access.role_of(set()) == 'deny' and access.role_of(None) is None


def test_superuser_manages_and_guests_never_exceed_view_download():
    admin = User(id=3, username='admin', hashed_password='', is_active=True, is_superuser=True)
    assert access.resolve_role({'user:3': 'deny'}, admin) == 'manager'
    assert access.resolve_capabilities({'anonymous': 'editor'}, None) == {'view', 'download'}
    assert access.resolve_capabilities({'anonymous': 'editor'}, USER) == {'view', 'download'}
    assert access.resolve_capabilities({'anonymous': ['view']}, None) == {'view'}


SUBJECTS = ('user:2', 'authenticated', 'anonymous')
ROLES = (None, 'deny', 'viewer', 'editor')


def test_documents_and_graphs_resolve_the_same_grants_identically():
    engine = create_engine('sqlite://')
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([User(id=1, username='owner', hashed_password='', is_active=True),
                    User(id=2, username='user2', hashed_password='', is_active=True)])
        note = NoteNode(id=9001, user_id=1, numeric_id=9001, title='doc')
        db.add(note)
        db.commit()
        user = db.get(User, 2)
        for combo in itertools.product(ROLES, repeat=len(SUBJECTS)):
            grants = {subject: role for subject, role in zip(SUBJECTS, combo) if role}
            for row in db.query(ResourceAccessGrant).all():
                db.delete(row)
            db.commit()
            for subject, role in grants.items():
                for kind, rid in (('note', '9001'), ('project_graph', '77')):
                    db.add(ResourceAccessGrant(resource_type=kind, resource_id=rid, subject_key=subject,
                                               subject_type=subject.split(':')[0], role=role))
            db.commit()
            for caller in (user, None):
                doc_role = note_docs.note_doc_access(db, note, caller).role
                graph_role = resource_role(db, 'project_graph', 77, 1, caller)
                normalize = lambda role: 'none' if role in (None, 'none', 'deny') else role
                assert normalize(doc_role) == normalize(graph_role), (grants, caller)


def test_capabilities_migration_keeps_legacy_rows_and_their_meaning(tmp_path):
    from sqlmodel import text
    from backend.migrations.manager import v118_add_resource_access_capabilities
    engine = create_engine(f'sqlite:///{tmp_path / "legacy.db"}')
    with engine.begin() as db:  # The table as created before v118.
        db.execute(text('CREATE TABLE resourceaccessgrant (id VARCHAR PRIMARY KEY NOT NULL, resource_type VARCHAR NOT NULL, '
                        'resource_id VARCHAR NOT NULL, subject_key VARCHAR NOT NULL, subject_type VARCHAR NOT NULL, '
                        'subject_user_id INTEGER, role VARCHAR NOT NULL, created_at FLOAT NOT NULL, updated_at FLOAT NOT NULL, '
                        'updated_by_user_id INTEGER)'))
        db.execute(text("INSERT INTO resourceaccessgrant VALUES ('a','sheet','1','anonymous','anonymous',NULL,'viewer',1,1,NULL),"
                        "('b','workbook','2','user:2','user',2,'editor',1,1,NULL)"))
        before = db.execute(text('SELECT * FROM resourceaccessgrant ORDER BY id')).fetchall()
    for _ in range(2):  # Rerunnable.
        with Session(engine) as db:
            v118_add_resource_access_capabilities(db)
            db.commit()
    with Session(engine) as db:
        after = db.exec(text('SELECT id, resource_type, resource_id, subject_key, subject_type, subject_user_id, role, '
                             'created_at, updated_at, updated_by_user_id FROM resourceaccessgrant ORDER BY id')).fetchall()
        assert after == before
        rows = db.exec(select(ResourceAccessGrant).order_by(ResourceAccessGrant.id)).all()
        assert [row.capabilities for row in rows] == [None, None]
        assert access.row_grants(rows) == {'anonymous': {'view', 'download'}, 'user:2': {'view', 'download', 'edit'}}
