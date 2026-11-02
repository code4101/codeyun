"""One grant resolver for documents and graphs: same grants → same role everywhere."""
import itertools

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.api import note_docs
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
    assert inherited == {'user:2': 'editor'}  # Highest wins, capped at 编辑; parent denies stay there.
    assert access.resolve_role({}, USER, inherited=inherited) == 'editor'
    assert access.resolve_role({'user:2': 'viewer'}, USER, inherited=inherited) == 'viewer'
    assert access.resolve_role({'user:2': 'deny'}, USER, inherited=inherited) == 'deny'
    assert access.capabilities('editor', USER) == {'view': True, 'edit': True, 'manage': False}
    assert access.capabilities('editor', None) == {'view': True, 'edit': False, 'manage': False}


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
