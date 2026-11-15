"""Shared pure projections refresh through existing aliases, without replaying reads."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import pytest
from backend.core.project_graph import agent_view as view
from backend.core.project_graph.agent_view import graph as imported_graph
from backend.core.services.local_functions import LocalFunctions
from backend.tests.test_project_graph_collaboration import api, prepare, headers

SOURCE = "backend/core/project_graph/reading_projection.py"
EXPORTS = ("overview", "node_list", "graph", "graph_markdown", "node_detail")
OBJECTS = {"a":{"_":"TextNode","text":"Original","details":[],"createdAt":1,"updatedAt":1}}


@pytest.fixture
def projection(tmp_path, monkeypatch):
    path = tmp_path / SOURCE
    path.parent.mkdir(parents=True)
    original = (Path(__file__).resolve().parents[2] / SOURCE).read_text(encoding="utf-8")
    path.write_text(original,encoding="utf-8")
    loader = LocalFunctions(SOURCE,{name:getattr(view,name) for name in EXPORTS},root=tmp_path)
    loader.snapshot()
    monkeypatch.setattr(view,"_projection",loader)
    return loader,path,original


def changed(original):
    return original.replace("'title': title_of(node)", "'title': 'New ' + title_of(node)")


def test_alias_success_contract_failure_and_recovery(projection):
    loader,path,original = projection
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "Original"
    path.write_text(changed(original),encoding="utf-8")
    assert loader.describe()["state"] == "pending"  # inspection cannot execute it
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "New Original"
    path.write_text("invalid !!!",encoding="utf-8")
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "New Original"
    assert loader.describe()["state"] == "rejected"
    path.write_text(original.replace("def graph(objects: dict,", "def graph(renamed: dict,"),encoding="utf-8")
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "New Original"
    assert "contract" in loader.describe()["error"]
    path.unlink()
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "New Original"
    path.write_text(original,encoding="utf-8")
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "Original"
    assert OBJECTS["a"]["text"] == "Original"


def test_inflight_snapshot_and_execution_error_not_replayed(projection):
    loader,path,original = projection
    entered,release = threading.Event(),threading.Event()
    calls = []
    def body(*args):
        calls.append(1);entered.set();assert release.wait(5)
        return []
    with ThreadPoolExecutor() as pool:
        old = pool.submit(view.node_list,OBJECTS,body)
        try:
            assert entered.wait(3)
            path.write_text(changed(original),encoding="utf-8")
            assert view.node_list(OBJECTS,lambda *args:[])["items"][0]["title"] == "New Original"
        finally:release.set()
        assert old.result()["items"][0]["title"] == "Original"
    assert calls == [1]
    def failing(*args):
        calls.append(1)
        raise RuntimeError("provider unavailable")
    with pytest.raises(RuntimeError,match="provider unavailable"):
        view.node_list(OBJECTS,failing)
    assert calls == [1,1]


def test_http_and_direct_call_share_new_projection(api, projection):
    client,tokens = api
    rid,_ = prepare(client,tokens)
    loader,path,original = projection
    url=f"/files/{rid}/agent/graph"
    before=client.get(url,headers=headers(tokens)).json()
    path.write_text(changed(original),encoding="utf-8")
    after=client.get(url,headers=headers(tokens)).json()
    assert after["nodes"][0]["title"] == "New " + before["nodes"][0]["title"]
    assert imported_graph(OBJECTS)["nodes"][0]["title"] == "New Original"
    assert client.get(url,headers=headers(tokens,4)).status_code == 404


def test_unreviewed_function_source_is_rejected(tmp_path):
    with pytest.raises(ValueError,match="Unreviewed"):
        LocalFunctions("backend/core/project_graph/edits.py",{},root=tmp_path)
