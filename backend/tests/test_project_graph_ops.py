"""Pure compile_ops: atomic PG operations → object changes."""
import pytest

from backend.core.project_graph import agent_view as view
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.collaboration import validate_objects
from backend.core.project_graph.ops import compile_ops

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'
N = '33333333-3333-4333-8333-333333333333'
E = '44444444-4444-4444-8444-444444444444'
E2 = '55555555-5555-4555-8555-555555555555'


def graph():
    a, b = view.new_node(A, 'A', [], 0, 0, 1), view.new_node(B, 'B', [], 400, 0, 1)
    return {A: a, B: b, '@order': {'value': [A, B]}}


def landed(objects, changes):
    result = {**objects, **{k: v for k, v in changes.items() if v is not None}}
    for key in [k for k, v in changes.items() if v is None]:
        result.pop(key)
    validate_objects(result)
    return result


def test_create_node_with_parent_position_and_order():
    objects = graph()
    changes, results = compile_ops(objects, [dict(op='create_node', id=N, title='新', parentId=A, edgeId=E, x=10, y=20)], 5)
    assert set(changes) == {N, E, '@order'}
    assert changes[N]['collisionBox']['shapes'][0]['location'] == {'_': 'Vector', 'x': 10.0, 'y': 20.0}
    assert changes[E]['associationList'] == [{'$graphRef': A}, {'$graphRef': N}]
    assert changes['@order']['value'] == [A, B, N, E]
    assert results[0]['x'] == 10.0 and results[0]['edgeId'] == E
    landed(objects, changes)
    with pytest.raises(ValueError):
        compile_ops(objects, [dict(op='create_node', id=A)], 5)
    with pytest.raises(LookupError):
        compile_ops(objects, [dict(op='create_node', id=N, parentId='missing', edgeId=E)], 5)


def test_update_move_and_unchanged_patch():
    objects = graph()
    changes, _ = compile_ops(objects, [dict(op='update_node', id=A, patch={'title': 'A2'}),
                                       dict(op='move_nodes', moves=[dict(id=A, x=1, y=2), dict(id=B, x=3, y=4)])], 9)
    assert set(changes) == {A, B}
    assert changes[A]['text'] == 'A2' and changes[A]['updatedAt'] == 9
    assert changes[B]['collisionBox']['shapes'][0]['location']['x'] == 3.0
    assert objects[A]['text'] == 'A' and objects[A]['collisionBox']['shapes'][0]['location']['x'] == 0
    assert compile_ops(objects, [dict(op='update_node', id=A, patch={'title': 'A'})], 9) == ({}, [{'id': A, 'changed': False}])
    with pytest.raises(ValueError):
        compile_ops(objects, [dict(op='update_node', id=A, patch={'details': []})], 9)
    with pytest.raises(ValueError):
        compile_ops(objects, [dict(op='move_node', id=A, x='1', y=0)], 9)
    with pytest.raises(LookupError):
        compile_ops(objects, [dict(op='move_node', id=N, x=1, y=0)], 9)


def test_attach_and_detach_document():
    objects = graph()
    changes, results = compile_ops(objects, [dict(op='attach_doc', nodeId=A, docId='42')], 3)
    assert refs.document_ref(changes[A]) == '42' and results == [{'nodeId': A, 'docId': '42', 'changed': True}]
    linked = landed(objects, changes)
    assert compile_ops(linked, [dict(op='attach_doc', nodeId=A, docId=42)], 3)[0] == {}
    detached, _ = compile_ops(linked, [dict(op='attach_doc', nodeId=A, docId=None)], 4)
    assert detached[A]['details'] == []
    inline = {**objects, A: {**objects[A], 'details': [{'type': 'p', 'children': [{'text': '正文'}]}]}}
    with pytest.raises(PermissionError):
        compile_ops(inline, [dict(op='attach_doc', nodeId=A, docId='42')], 3)
    with pytest.raises(ValueError):
        compile_ops(objects, [dict(op='attach_doc', nodeId=A, docId='abc')], 3)


def test_edges_and_cascading_node_delete():
    objects = graph()
    changes, _ = compile_ops(objects, [dict(op='create_edge', id=E, source=A, target=B, label='x'),
                                       dict(op='update_edge', id=E, patch={'label': 'y'})], 2)
    assert changes[E]['text'] == 'y'
    linked = landed(objects, changes)
    deleted, results = compile_ops(linked, [dict(op='delete_node', id=B)], 3)
    assert deleted[B] is None and deleted[E] is None and deleted['@order']['value'] == [A]
    assert results[0]['edges'] == [E]
    landed(linked, deleted)
    gone, _ = compile_ops(linked, [dict(op='delete_edge', id=E)], 3)
    assert set(gone) == {E, '@order'}
    with pytest.raises(LookupError):
        compile_ops(objects, [dict(op='create_edge', id=E2, source=A, target=N)], 2)


def test_batch_sees_earlier_ops_and_create_then_delete_cancels():
    objects = graph()
    changes, _ = compile_ops(objects, [dict(op='create_node', id=N, title='临时'),
                                       dict(op='create_edge', id=E, source=A, target=N),
                                       dict(op='delete_node', id=N)], 1)
    assert changes == {}
    with pytest.raises(ValueError):
        compile_ops(objects, [dict(op='unknown')], 1)
    with pytest.raises(ValueError):
        compile_ops(objects, [], 1)


def test_create_node_with_parent_generates_the_edge_id_when_omitted():
    import uuid
    objects = graph()
    changes, results = compile_ops(objects, [dict(op='create_node', id=N, title='子', parentId=A)], 5)
    edge_id = results[0]['edgeId']
    assert uuid.UUID(edge_id) and changes[edge_id]['associationList'] == [{'$graphRef': A}, {'$graphRef': N}]
    landed(objects, changes)
