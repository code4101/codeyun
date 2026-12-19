"""Cheap source revision markers for quota page polling."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable


def _file_signature(path: Path) -> str:
    try:
        stat = path.stat()
    except OSError:
        return f"{path}|missing"
    return f"{path}|{stat.st_mtime_ns}|{stat.st_size}"


def revision_from_sources(paths: Iterable[Path], *, metadata: Iterable[object] = ()) -> str:
    """Hash source metadata instead of rebuilding quota windows every poll."""
    parts = [str(item) for item in metadata]
    parts.extend(_file_signature(path) for path in paths)
    return hashlib.blake2b("\n".join(parts).encode("utf-8"), digest_size=8).hexdigest()


def quota_revisions() -> dict[str, str]:
    """Return one opaque revision per quota panel data source."""
    from backend.core.ai.providers.balances import get_provider_balance_snapshot_path
    from backend.core.ai.providers.deepseek_balance import (
        get_deepseek_balance_history_path,
        get_deepseek_balance_snapshot_path,
    )
    from backend.core.ai.providers.hahamodel_errors import codehub_history_path, error_history_path
    from backend.core.ai.providers.hahamodel_usage import (
        get_hahamodel_daily_history_path,
        get_hahamodel_history_path,
        get_hahamodel_snapshot_path,
    )
    from backend.core.ai.providers.openai_credit_usage import credit_state_path
    from backend.core.ai.providers.opencode_usage import (
        get_opencode_usage_history_path,
        get_opencode_usage_snapshot_path,
        list_opencode_go_accounts,
    )
    from backend.core.ai.providers.origincoder_balance import (
        get_origincoder_budget_path,
        get_origincoder_history_path,
    )
    from backend.core.codex.weekly_quota import (
        get_codex_quota_snapshot_path,
        get_codex_weekly_quota_history_path,
    )

    accounts = list_opencode_go_accounts()
    opencode_metadata: list[object] = []
    opencode_paths: list[Path] = []
    if accounts:
        for account in accounts:
            credential_id = str(account.get("credential_id") or "")
            opencode_metadata.append((
                credential_id,
                account.get("resource"),
                account.get("label"),
            ))
            opencode_paths.extend((
                get_opencode_usage_snapshot_path(credential_id=credential_id),
                get_opencode_usage_history_path(credential_id=credential_id),
            ))
    else:
        opencode_paths.extend((
            get_opencode_usage_snapshot_path(),
            get_opencode_usage_history_path(),
        ))

    return {
        "codex": revision_from_sources((
            get_codex_quota_snapshot_path(),
            get_codex_weekly_quota_history_path(),
        )),
        "openai": revision_from_sources((credit_state_path(),)),
        "origin": revision_from_sources((
            get_provider_balance_snapshot_path(),
            get_origincoder_history_path(),
            get_origincoder_budget_path(),
        )),
        "opencode": revision_from_sources(opencode_paths, metadata=opencode_metadata),
        "deepseek": revision_from_sources((
            get_deepseek_balance_snapshot_path(),
            get_deepseek_balance_history_path(),
        )),
        "hahamodel": revision_from_sources((
            get_hahamodel_snapshot_path(),
            get_hahamodel_history_path(),
            get_hahamodel_daily_history_path(),
            error_history_path(),
            codehub_history_path(),
            Path.home() / ".claude" / "settings.json",
        )),
    }
