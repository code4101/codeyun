import pytest


@pytest.fixture(autouse=True)
def _isolated_wechat_runtime(request, tmp_path, monkeypatch):
    """WeChat unit tests must never write the running bot registry or inspect live accounts.

    Worker auto-trigger updates use the normal config writer too. Isolating
    only DirectStore or mocking load_config is insufficient: its write path
    still resolves agent_root. Tests may replace this temporary root with their
    own fixture, and explicitly inject fake account checks when needed.
    """
    if not request.node.path.name.startswith('test_wechat'):
        return
    from backend.core.messaging import wechat_agent
    from pyxllib.autogui import wechat_accounts
    root = tmp_path / 'wechat-runtime'
    root.mkdir()
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: root)
    def no_live_account(*args, **kwargs):
        pytest.fail('WeChat unit test reached a live account check; inject its fake account provider')
    monkeypatch.setattr(wechat_accounts, 'check_account', no_live_account)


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
