import json

import pytest

from scripts.deploy import deploy_frontend_yun


def test_build_cleared_during_compression_is_rejected_before_upload(tmp_path, monkeypatch):
    """A partial manifest can hash correctly while missing the application entry."""
    for name in ('index.html', 'offline-library/index.html', 'offline-library/sw.js', 'lingnet-version.json'):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('entry', encoding='utf-8')
    (tmp_path / 'offline-library/runtime-manifest.json').write_text(json.dumps({'assets': []}))
    monkeypatch.setattr('sys.argv', ['deploy_frontend_yun.py', '--dist', str(tmp_path)])
    monkeypatch.setattr('backend.core.runtime.frontend_delta.precompress', lambda dist: (dist / 'index.html').unlink())
    with pytest.raises(SystemExit, match='Build changed during packaging: index.html'):
        deploy_frontend_yun.main()
