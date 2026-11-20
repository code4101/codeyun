from __future__ import annotations

import importlib


def test_fanxiu_behavior_tree_legacy_module_aliases_canonical_module():
    legacy = importlib.import_module("backend.core.fanxiu.behavior_tree.kernel_scheduler")
    canonical = importlib.import_module("backend.core.fanxiu.behavior_tree.kernel_scheduler")

    assert legacy is canonical
    assert hasattr(legacy, "ensure_fanxiu_kernel_scheduler_service")


def test_fanxiu_data_annotation_legacy_modules_alias_canonical_modules():
    pairs = [
        ("backend.core.fanxiu.data_annotation.runner", "backend.core.fanxiu.data_annotation.runner"),
        ("backend.core.fanxiu.data_annotation.state", "backend.core.fanxiu.data_annotation.state"),
        ("backend.core.fanxiu.data_annotation.jobs", "backend.core.fanxiu.data_annotation.jobs"),
        ("backend.core.fanxiu.data_annotation.default_jobs", "backend.core.fanxiu.data_annotation.default_jobs"),
        ("backend.core.fanxiu.data_annotation.debug_eval", "backend.core.fanxiu.data_annotation.debug_eval"),
        ("backend.core.fanxiu.data_annotation.kernel_scheduler_plan", "backend.core.fanxiu.data_annotation.kernel_scheduler_plan"),
        (
            "backend.core.fanxiu.data_annotation.kernel_scheduler_defaults",
            "backend.core.fanxiu.data_annotation.kernel_scheduler_defaults",
        ),
    ]

    for legacy_name, canonical_name in pairs:
        legacy = importlib.import_module(legacy_name)
        canonical = importlib.import_module(canonical_name)
        assert legacy is canonical, legacy_name


def test_fanxiu_status_models_legacy_module_aliases_canonical_module():
    legacy = importlib.import_module("backend.core.fanxiu.catalog.status_models")
    canonical = importlib.import_module("backend.core.fanxiu.catalog.status_models")

    assert legacy is canonical
    assert not hasattr(legacy, "FanxiuBehaviorTreeServiceStatus")


def test_fanxiu_catalog_legacy_modules_alias_canonical_modules():
    pairs = [
        ("backend.core.fanxiu.catalog.item", "backend.core.fanxiu.catalog.item"),
        ("backend.core.fanxiu.catalog.hot_update", "backend.core.fanxiu.catalog.hot_update"),
        ("backend.core.fanxiu.catalog.protocol_semantics", "backend.core.fanxiu.catalog.protocol_semantics"),
        ("backend.core.fanxiu.catalog.apk_static", "backend.core.fanxiu.catalog.apk_static"),
    ]

    for legacy_name, canonical_name in pairs:
        legacy = importlib.import_module(legacy_name)
        canonical = importlib.import_module(canonical_name)
        assert legacy is canonical, legacy_name


def test_fanxiu_catalog_supporting_legacy_modules_alias_canonical_modules():
    pairs = [
        ("backend.core.fanxiu.catalog.resources", "backend.core.fanxiu.catalog.resources"),
        ("backend.core.fanxiu.catalog.lua_config", "backend.core.fanxiu.catalog.lua_config"),
        ("backend.core.fanxiu.catalog.lua_packet_index", "backend.core.fanxiu.catalog.lua_packet_index"),
        ("backend.core.fanxiu.catalog.wiki", "backend.core.fanxiu.catalog.wiki"),
        ("backend.core.fanxiu.catalog.timeline", "backend.core.fanxiu.catalog.timeline"),
        ("backend.core.fanxiu.catalog.gongfa", "backend.core.fanxiu.catalog.gongfa"),
    ]

    for legacy_name, canonical_name in pairs:
        legacy = importlib.import_module(legacy_name)
        canonical = importlib.import_module(canonical_name)
        assert legacy is canonical, legacy_name


def test_fanxiu_legacy_external_service_routes_are_removed():
    from backend.api.routes.fanxiu.fanxiu import status_router

    removed_paths = {
        "/behavior-tree-service",
        "/behavior-tree-service/start",
        "/behavior-tree-service/stop",
    }

    paths = {getattr(route, "path", None) for route in status_router.routes}

    assert not (paths & removed_paths)
    assert "/processes/terminate" in paths


def test_fanxiu_legacy_external_service_module_is_removed():
    import pytest

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("backend.core.fanxiu_kernel_scheduler_service")

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("backend.core.fanxiu.behavior_tree.service")
