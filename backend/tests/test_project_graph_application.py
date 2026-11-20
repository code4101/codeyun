"""Graph application ownership: no HTTP imports or replacement room registry."""
import ast
import asyncio
import base64
import io
import zipfile
from pathlib import Path
import msgpack
import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine
from backend.models import User
from backend.core.collaboration import objects
from backend.core.project_graph import files, documents, edits, storage


def test_shared_room_registry_and_no_http_dependency():
    assert files.rooms is documents.rooms is edits.rooms is storage.rooms is objects.rooms
    for module in (files, documents, edits, storage):
        tree=ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        assert not any(isinstance(n,ast.ImportFrom) and (n.module or "").startswith("backend.api.routes.project_graph.project_graph") for n in ast.walk(tree))
        assert not hasattr(module,"router")


def test_direct_application_read_write_and_conflict(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path / 'graph.db'}")
    SQLModel.metadata.create_all(engine)
    def encoded(text):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,"w") as archive:
            archive.writestr("stage.msgpack",msgpack.packb([{"_":"TextNode","uuid":"node","text":text,"details":[]}],use_bin_type=True))
        return base64.b64encode(stream.getvalue()).decode()
    try:
        with Session(engine,expire_on_commit=False) as session:
            owner=User(id=1,username="owner",hashed_password="x")
            stranger=User(id=2,username="stranger",hashed_password="x")
            session.add_all([owner,stranger]);session.commit()
            created=files.create_entry(files.CreateEntry(title="Direct",content=encoded("old")),session=session,user=owner)
            rid=created["id"]
            loaded=asyncio.run(files.read_entry(rid,session=session,user=owner))
            saved=files.write_content(rid,files.WriteContent(content=encoded("new"),expectedRevision=loaded["revision"]),session=session,user=owner)
            with pytest.raises(HTTPException) as conflict:
                files.write_content(rid,files.WriteContent(content=encoded("stale"),expectedRevision=loaded["revision"]),session=session,user=owner)
            assert conflict.value.status_code==409
            with pytest.raises(HTTPException) as denied:
                asyncio.run(files.read_entry(rid,session=session,user=stranger))
            assert denied.value.status_code in (403,404)
            result=asyncio.run(files.read_entry(rid,session=session,user=owner))
            assert result["revision"]==saved["revision"]
            assert files.import_prg(base64.b64decode(result["content"]))["node"]["text"]=="new"
    finally:
        engine.dispose()
