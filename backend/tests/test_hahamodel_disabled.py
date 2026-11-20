def test_disabled_hahamodel_refresh_only_reads_cache(monkeypatch):
    from backend.api.routes.codex import codex_setup as api
    from backend.core.jobs import scheduler

    cached = object()
    monkeypatch.setattr(api, '_ensure_codex_setup_access', lambda user: None)
    monkeypatch.setattr(scheduler, 'is_background_task_enabled', lambda key: False)
    monkeypatch.setattr(api, 'get_hahamodel_usage', lambda **kwargs: cached)

    def must_not_collect():
        raise AssertionError('Retired hahamodel must not contact its website')

    monkeypatch.setattr(api, 'collect_hahamodel_usage_snapshot', must_not_collect)
    assert api.refresh_hahamodel_usage(current_user=None) is cached
