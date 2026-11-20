"""Stable file publication is shared across HTTP generations and background jobs."""
import ast
import hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import threading
import pytest
from backend.core.library import pdf_storage as storage
from backend.models import User

@pytest.fixture
def files(tmp_path, monkeypatch):
    root=tmp_path/'hosted';root.mkdir()
    monkeypatch.setattr(storage,'_hosted_pdf_root',lambda _:root)
    source=tmp_path/'upload.part';source.write_bytes(b'%PDF-1.7\nexample')
    return source,root,User(id=7,username='test',hashed_password='test')


def test_concurrent_same_content_has_independent_staging_and_one_result(files,monkeypatch):
    source,root,user=files;barrier=threading.Barrier(2);targets=[]
    copy=storage.shutil.copy2
    def synchronized(src,dst):
        targets.append(dst);result=copy(src,dst);barrier.wait(timeout=5);return result
    monkeypatch.setattr(storage.shutil,'copy2',synchronized)
    with ThreadPoolExecutor() as pool:
        a=pool.submit(storage.copy_pdf_to_hosted_storage,source,user)
        b=pool.submit(storage.copy_pdf_to_hosted_storage,source,user)
        assert a.result()==b.result()
    assert len(set(targets))==2
    assert list(root.iterdir())==[Path(a.result()[0])]
    assert Path(a.result()[0]).read_bytes()==source.read_bytes()


def test_failed_copy_cleans_only_its_staging_and_preserves_source(files,monkeypatch):
    source,root,user=files
    unrelated=root/'other.tmp';unrelated.write_bytes(b'existing')
    def fail(src,dst):
        Path(dst).write_bytes(b'partial');raise OSError('disk failure')
    monkeypatch.setattr(storage.shutil,'copy2',fail)
    with pytest.raises(OSError):storage.copy_pdf_to_hosted_storage(source,user)
    assert source.exists() and list(root.iterdir())==[unrelated]


def test_replace_failure_never_accepts_different_content(files,monkeypatch):
    source,root,user=files
    def fail_replace(self,target):
        target.write_bytes(b'not the same PDF')
        raise PermissionError('replacement denied')
    monkeypatch.setattr(Path,'replace',fail_replace)
    with pytest.raises(PermissionError):storage.copy_pdf_to_hosted_storage(source,user)
    assert not list(root.glob('*.tmp')) and source.exists()


def test_all_pdf_core_consumers_are_independent_of_http_and_aliases_are_shared():
    from backend.api.routes.library import pdf_documents
    from backend.core.library import pdf_reading
    assert pdf_documents._copy_pdf_to_hosted_storage is storage.copy_pdf_to_hosted_storage
    assert pdf_documents._resolve_hosted_pdf_path is storage.resolve_hosted_pdf_path
    assert pdf_reading._resolve_hosted_pdf_path is storage.resolve_hosted_pdf_path
    for path in Path(storage.__file__).parent.glob('pdf*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node,ast.ImportFrom):assert not (node.module or '').startswith('backend.api'),path
