import pytest
from fastapi import HTTPException
from backend.api.routes.project_graph.project_graph_collaboration import prg_changes


def test_upload_merges_different_fields_and_names_the_conflicting_one():
    base = {'n': {'text': 'a', 'location': [0, 0]}}
    theirs = {'n': {'text': 'a', 'location': [5, 5]}}
    assert prg_changes(base, {'n': {'text': 'b', 'location': [0, 0]}}, theirs) == {'n': {'text': 'b', 'location': [5, 5]}}
    with pytest.raises(HTTPException, match='字段 location'):
        prg_changes(base, {'n': {'text': 'a', 'location': [9, 9]}}, theirs)
    with pytest.raises(HTTPException, match='一方删除'):
        prg_changes(base, {'n': {'text': 'b', 'location': [0, 0]}}, {})
