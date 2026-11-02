from backend.core.fanxiu.data_annotation.tasks import domain_equipment as domain


def test_saved_score_retries_valid_but_wrong_ocr(monkeypatch):
    readings = iter(['重铸评分：552029', '重铸评分：52029'])
    monkeypatch.setattr(domain, '_text', lambda *args, **kwargs: next(readings))
    operation = domain._score(None, 818, '重铸评分', expected=52029)
    try:
        next(operation)
    except StopIteration as result:
        assert result.value == 52029
    else:
        raise AssertionError('expected matching score to complete')
