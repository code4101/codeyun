"""Bench catalog projection tests."""
from __future__ import annotations


def test_catalog_merges_native_codex_account_models(monkeypatch) -> None:
    from backend.standard.bench import catalog

    view = {
        "harnesses": [{"id": "codex", "label": "Codex", "installed": True}],
        "resources": [{
            "id": "account:codex", "label": "gpt", "models": ["gpt-6.2-sol"],
            "provider": "openai",
        }],
        "defaults": {"codex": "gpt-6.2-sol"},
    }

    class Manager:
        @staticmethod
        def check(resource, harness, model):
            return {"status": "ok"}

    monkeypatch.setattr(catalog, "combination_view", lambda: view)
    monkeypatch.setattr(catalog, "combination_manager", lambda: Manager())
    monkeypatch.setattr(catalog, "_claude_capabilities", lambda: {})
    monkeypatch.setattr(catalog, "_codex_capabilities", lambda: {"models": [
        {"slug": "gpt-6.2-sol", "supported_reasoning_levels": [{"effort": "high"}],
         "default_reasoning_level": "high"},
        {"slug": "gpt-6.3-astra", "supported_reasoning_levels": [{"effort": "high"}, {"effort": "xhigh"}],
         "default_reasoning_level": "high"},
    ]})

    value = catalog._build_catalog()

    harness = value["harnesses"][0]
    assert "gpt-6.3-astra" in harness["resources"][0]["models"]
    assert harness["efforts"]["gpt-6.3-astra"]["levels"] == ["high", "xhigh"]
