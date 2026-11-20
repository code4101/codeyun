"""Profile projection and reset verdicts use synthetic password/portrait providers."""
import pytest
from backend.core.access import profiles as core
from backend.models import User


@pytest.fixture(autouse=True)
def isolated_verdicts(monkeypatch):
    previous = dict(core._RESET_VERDICTS)
    core._RESET_VERDICTS.clear()
    monkeypatch.setattr(core, "avatar_url", lambda _: "/synthetic-avatar")
    yield
    core._RESET_VERDICTS.clear()
    core._RESET_VERDICTS.update(previous)


def account(**kwargs):
    return User(id=7, username="synthetic", hashed_password="synthetic-hash",
                password_plain=kwargs.get("password", "synthetic-password"))


@pytest.mark.parametrize("password", [None, "", "未知"])
def test_unknown_password_does_not_claim_safe_or_verify(password, monkeypatch):
    monkeypatch.setattr(core, "verify_password", lambda *args: pytest.fail("unknown verification"))
    assert core._password_needs_reset(account(password=password)) is None
    assert not core._RESET_VERDICTS


@pytest.mark.parametrize("accepted", [True, False])
def test_cached_verdict_keys_follow_password_and_user_identity(monkeypatch, accepted):
    calls = []
    monkeypatch.setattr(core, "verify_password", lambda *args: calls.append(args) or True)
    monkeypatch.setattr(core, "assess_password", lambda *args: {"accepted": accepted})
    user = account()
    assert core._password_needs_reset(user) is (not accepted)
    assert core._password_needs_reset(user) is (not accepted)
    assert len(calls) == 1
    for field, value in [("hashed_password", "new-hash"), ("password_plain", "new-password"), ("username", "other-name"), ("id", 8)]:
        setattr(user, field, value)
        assert core._password_needs_reset(user) is (not accepted)
    assert len(calls) == 5
    assert all(len(key[1]) == 64 and key[1] != user.password_plain for key in core._RESET_VERDICTS)


@pytest.mark.parametrize("failure", [False, ValueError("invalid"), TypeError("invalid")])
def test_mismatch_or_invalid_hash_remains_unknown(monkeypatch, failure):
    def verify(*args):
        if isinstance(failure, Exception):
            raise failure
        return failure
    monkeypatch.setattr(core, "verify_password", verify)
    monkeypatch.setattr(core, "assess_password", lambda *args: pytest.fail("unverified password assessment"))
    user = account()
    assert core._password_needs_reset(user) is None
    user.hashed_password = "recovered-hash"
    monkeypatch.setattr(core, "verify_password", lambda *args: True)
    monkeypatch.setattr(core, "assess_password", lambda *args: {"accepted": True})
    assert core._password_needs_reset(user) is False


def test_cache_capacity_and_profile_fields(monkeypatch):
    core._RESET_VERDICTS.update({(index, "synthetic"): None for index in range(4097)})
    monkeypatch.setattr(core, "verify_password", lambda *args: True)
    monkeypatch.setattr(core, "assess_password", lambda *args: {"accepted": False})
    user = account(); before = user.model_dump()
    result = core.user_profile(user)
    assert result.avatar_url == "/synthetic-avatar" and result.password_needs_reset is True
    assert len(core._RESET_VERDICTS) == 1
    assert user.model_dump() == before


def test_http_compatibility_uses_one_verdict_owner():
    from backend.api.routes.access import auth
    assert auth.user_profile is core.user_profile
    assert auth._password_needs_reset is core._password_needs_reset
    assert auth._RESET_VERDICTS is core._RESET_VERDICTS
