import pytest


@pytest.fixture(autouse=True)
def _skilldep_no_accepted_materials(monkeypatch):
    """Package writers check CodeHub ``plan/accepted`` first; tests default to "nothing accepted", offline."""
    from backend.core.skilldep_materials import finalize

    monkeypatch.setattr(finalize, 'accepted_ids_source', lambda: set())


@pytest.fixture(autouse=True)
def _isolated_inline_image_store(tmp_path, monkeypatch):
    """Externalized data: images never land in the real attachment directory."""
    from backend.core.resources import inline_images
    store = tmp_path / 'inline-image-attachments'
    store.mkdir()
    monkeypatch.setattr(inline_images, 'get_attachments_dir', lambda: store)
