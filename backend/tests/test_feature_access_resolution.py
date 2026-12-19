"""Resource guards must agree with the full menu context, including ancestor denies."""
import random
from types import SimpleNamespace

import pytest

from backend.core.access import feature_access as access


class PolicySession:
    def __init__(self, anonymous=None, user=None):
        self.rows = {
            key: SimpleNamespace(overrides=value)
            for key, value in {"anonymous": anonymous, "user:7": user}.items()
            if value is not None
        }
        self.reads = []

    def get(self, model, key):
        self.reads.append(key)
        return self.rows.get(key)


@pytest.mark.parametrize("subject", ["anonymous", "member", "superuser"])
def test_targeted_resolution_matches_full_context(subject):
    user = None if subject == "anonymous" else SimpleNamespace(
        id=7, username="member", is_superuser=subject == "superuser",
    )
    keys = tuple(access.load_feature_access_registry().node_map)
    rng = random.Random(4101)
    policies = [(None, None), ({}, {})]
    for _ in range(15):
        policies.append(tuple({
            key: rng.choice(["allow", "hidden", "deny", "inherit"])
            for key in rng.sample(keys, min(40, len(keys)))
        } for _ in range(2)))
    for anonymous, member in policies:
        session = PolicySession(anonymous, member)
        context = access.build_feature_access_subject_context(session, current_user=user)
        actual = access.resolve_feature_access_values(
            session, feature_keys=keys + ("unknown",), current_user=user,
        )
        assert actual == {
            **{key: item["effective_value"] for key, item in context["flat_items"].items()},
            "unknown": False,
        }


def test_guard_reads_current_policy_without_building_directory(monkeypatch):
    session = PolicySession({"home": "allow"})

    def unexpected(*args, **kwargs):
        pytest.fail("resource guards must not build the full directory")

    monkeypatch.setattr(access, "build_feature_access_subject_context", unexpected)
    assert access.is_feature_access_allowed(session, feature_key="home", current_user=None)
    session.rows["anonymous"].overrides = {"home": "deny"}
    assert not access.is_feature_access_allowed(session, feature_key="home", current_user=None)


def test_multi_feature_guard_loads_each_policy_once():
    from backend.core.access.feature_access_guard import ensure_any_feature_access

    session = PolicySession()
    user = SimpleNamespace(id=7, username="member", is_superuser=False)
    assert ensure_any_feature_access(
        session, feature_keys=("unknown", "tools.ai-chat", "home"), current_user=user,
    ) is user
    assert session.reads == ["anonymous", "user:7"]


def test_unknown_feature_never_granted_even_to_superuser():
    session = PolicySession()
    user = SimpleNamespace(id=7, is_superuser=True)
    assert not access.is_feature_access_allowed(session, feature_key="unknown", current_user=user)
    assert session.reads == []


@pytest.mark.parametrize("subject", ["anonymous", "member", "superuser"])
def test_hidden_allows_direct_access_and_deny_hides_menu_entry(subject):
    user = None if subject == "anonymous" else SimpleNamespace(
        id=7, username="member", is_superuser=subject == "superuser",
    )
    policy = {"home": "hidden", "author-contact": "deny"}
    session = PolicySession(policy, policy if subject == "superuser" else None)
    context = access.build_feature_access_subject_context(session, current_user=user)
    hidden = context["flat_items"]["home"]
    denied = context["flat_items"]["author-contact"]
    assert hidden["effective_value"] is True
    assert hidden["visible"] is False
    assert hidden["effective_decision"] == "hidden"
    assert denied["effective_value"] is False
    assert denied["visible"] is False
    assert denied["effective_decision"] == "deny"
    assert access.is_feature_access_allowed(session, feature_key="home", current_user=user)


def test_hidden_group_hides_descendants_without_revoking_access():
    session = PolicySession({"tools": "hidden", "tools.password-generator": "allow"})
    context = access.build_feature_access_subject_context(session, current_user=None)
    child = context["flat_items"]["tools.password-generator"]
    assert child["visible"] is False
    assert child["effective_value"] is True
    assert access.is_feature_access_allowed(
        session, feature_key="tools.password-generator", current_user=None,
    )


def test_denied_group_hides_descendants_and_preserves_their_configuration():
    session = PolicySession({"tools": "deny", "tools.password-generator": "allow"})
    context = access.build_feature_access_subject_context(session, current_user=None)
    group = context["flat_items"]["tools"]
    child = context["flat_items"]["tools.password-generator"]
    assert group["visible"] is False
    assert child["visible"] is False
    assert child["effective_value"] is False
    assert child["configured_decision"] == "allow"
    assert child["source"] == "ancestor_denied"
    assert not access.is_feature_access_allowed(
        session, feature_key="tools.password-generator", current_user=None,
    )


@pytest.mark.parametrize(
    ("user", "expected"),
    [
        (None, False),
        (SimpleNamespace(id=1, username="admin", is_superuser=True), False),
        (SimpleNamespace(id=2, username="code4101", is_superuser=True), True),
    ],
)
@pytest.mark.parametrize(
    ("feature_key", "title"),
    [
        ("private.media-sync", "图像采集"),
        ("cluster.view-mn", "查看图片"),
    ],
)
def test_allowed_usernames_restrict_image_features_to_owner_even_when_policy_allows(
    user, expected, feature_key, title,
):
    session = PolicySession(
        anonymous={feature_key: "allow"},
        user={feature_key: "allow"},
    )
    context = access.build_feature_access_subject_context(session, current_user=user)
    item = context["flat_items"][feature_key]
    assert item["title"] == title
    assert item["effective_value"] is expected
    assert item["visible"] is expected
    assert access.is_feature_access_allowed(
        session, feature_key=feature_key, current_user=user,
    ) is expected
