import pytest


@pytest.fixture(autouse=True)
def _skilldep_no_accepted_materials(monkeypatch):
    """Package writers check CodeHub ``plan/accepted`` first; tests default to "nothing accepted", offline."""
    from backend.core.skilldep_materials import finalize

    monkeypatch.setattr(finalize, 'accepted_ids_source', lambda: set())
