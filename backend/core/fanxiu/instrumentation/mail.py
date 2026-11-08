from __future__ import annotations

"""Read the already-loaded client mail model from external process memory."""

import time
from datetime import datetime
from typing import Any

from backend.core.fanxiu.instrumentation.redbag_runtime_loader import (
    _lua_addresses,
)
from backend.core.fanxiu.instrumentation.runtime_memory import (
    FanxiuRuntimeMemoryError,
    LuaJitReader,
    LuaRef,
    MumuProcessMemory,
    as_int,
    manager_index_fields,
    read_runtime_snapshot_with_rebind,
    resolve_lua_global_manager_root,
    table_ref,
)
from backend.core.fanxiu.runtime_gui.mail import mail_snapshot_fingerprint
from backend.core.fanxiu.instrumentation.item_config import read_loaded_item_metadata, read_loaded_item_text
from backend.core.fanxiu.instrumentation.resource_auto_use import read_runtime_config_rows


_MAIL_METHODS = frozenset(
    {
        "Inst_get",
        "HasGotReward",
        "ClaimAllRewards",
        "DeleteAll",
    }
)


_MAIL_FIELDS = frozenset({
    "id", "type", "rewards", "rewardGetted", "read", "title", "content",
    "createTime", "expireTime", "senderName", "i18nParams",
})
_REWARD_FIELDS = frozenset({
    "type", "code", "amount", "content", "extraMark", "clientContent",
})
# PostMgr.GetPostMessage fills Envelope content placeholders ($L_ITEMS$ ...)
# from MailVO.i18nParams in order; each entry is {key, value}.
_I18N_PARAM_FIELDS = frozenset({"key", "value"})
_I18N_VALUE_FIELDS = frozenset({
    "type", "code", "baseId", "amount", "num", "roleId", "name", "id", "value",
})
_HEADER_FIELDS = frozenset({"id", "type", "createTime"})
_ENVELOPE_TABLE = "Envelope.Envelope"
_DB_METHODS = frozenset({"DBMgr", "GetConfigTable", "GetConfigTableByIdWithLog", "Inst_get"})


def _envelope_table(reader: LuaJitReader, root: int) -> LuaRef:
    manager = manager_index_fields(reader, root, _DB_METHODS)
    instance = reader.fields(manager.get("inst"))
    table = table_ref(reader.dictionary_fields(instance.get("ConfigDic")).get(_ENVELOPE_TABLE))
    if table is None:
        raise FanxiuRuntimeMemoryError(f"DBMgr.ConfigDic[{_ENVELOPE_TABLE!r}] 尚未自然加载")
    return table


def _read_loaded_envelope_titles(types, *, memory, reader, state_address):
    wanted = frozenset(types)
    if not wanted:
        return {}
    root, _, environment = resolve_lua_global_manager_root(
        memory, manager_key="mail-envelope-config", state_address=state_address,
        global_name="DBMgr", required_methods=_DB_METHODS, validate=_envelope_table,
    )
    table = _envelope_table(reader, root)
    entries = [(key, row) for key, row in reader.numeric_fields(table.address, wanted).items()
               if table_ref(row) is not None]
    values = read_runtime_config_rows(
        reader, [row for _, row in entries], environment_address=environment,
        group_name="Envelope", table_name="Envelope", fields=("id", "title"),
        state_address=state_address,
    )
    titles = {key: row["title"] for (key, _), row in zip(entries, values)
              if as_int(row["id"]) == key}
    localized = read_loaded_item_text(
        {key for title in titles.values() if (key := as_int(title)) is not None and key > 0},
        reader=reader, state_address=state_address, environment_address=environment,
    )["texts_by_id"]
    return {key: title for key, raw in titles.items()
            if isinstance(title := (localized.get(as_int(raw)) or raw), str) and title.strip()}


def read_mail_envelope_titles(mail_types) -> dict[int, str]:
    """Read localized titles for numeric mail types from the active client config."""
    from .ui_runtime_context import acquire_ui_runtime_context

    types = frozenset(mail_types)
    if any(type(value) is not int or value <= 0 for value in types):
        raise ValueError("需要正整数邮件类型")
    ctx = acquire_ui_runtime_context(())
    return _read_loaded_envelope_titles(types, memory=ctx.memory, reader=ctx.reader,
                                        state_address=ctx.binding.state_address)


def _object_fields(
    reader: LuaJitReader, value: Any, names: frozenset[str],
) -> dict[Any, Any]:
    """Read consumed VO fields through inheritance, preserving child values.

    Each read observes current state; this selection never caches claim/read
    flags. Include _super at every level and merge by key presence so False
    and zero still override parent fields, exactly like the full decoder.
    """

    fields: dict[Any, Any] = {}
    seen: set[int] = set()
    current = value
    while isinstance(current, LuaRef) and current.kind == "table":
        if current.address in seen:
            break
        seen.add(current.address)
        current_fields = reader.string_fields(current.address, names | {"_super"})
        fields = {**current_fields, **fields}
        current = current_fields.get("_super")
    return fields


def _identity(reader: LuaJitReader, value: Any) -> int | None:
    return reader.long(value) if isinstance(value, LuaRef) else as_int(value)


def _mail_data_fields(
    reader: LuaJitReader,
    root_address: int,
) -> dict[Any, Any]:
    manager_fields = manager_index_fields(reader, root_address, _MAIL_METHODS)
    instance_fields = reader.fields(manager_fields.get("inst"))
    model_fields = reader.fields(instance_fields.get("Model"))
    data_fields = reader.fields(model_fields.get("data"))
    if not {"mailList", "lockList"}.issubset(data_fields):
        raise FanxiuRuntimeMemoryError("MailMgr 本地邮件模型尚未初始化")
    return data_fields


def _reward(reader: LuaJitReader, value: Any) -> dict[str, Any]:
    fields = _object_fields(reader, value, _REWARD_FIELDS)
    return {
        "type": as_int(fields.get("type")),
        "code": as_int(fields.get("code")),
        "amount": _identity(reader, fields.get("amount")),
        "content": str(fields.get("content") or ""),
        "extra_mark": as_int(fields.get("extraMark")),
        "client_content": str(fields.get("clientContent") or ""),
    }


def _i18n_value(reader: LuaJitReader, value: Any, depth: int = 0) -> Any:
    if not isinstance(value, LuaRef):
        return value
    if value.kind != "table" or depth > 2:
        return None
    number = reader.long(value)
    if number is not None:
        return number
    if "_dt_" in reader.fields(value):
        entries, _count = reader.list_items(value)
        return [_i18n_value(reader, entry, depth + 1) for entry in entries]
    fields = _object_fields(reader, value, _I18N_VALUE_FIELDS)
    return {
        str(key): _i18n_value(reader, field, depth + 1)
        for key, field in fields.items()
        if key != "_super"
    }


def _i18n_params(reader: LuaJitReader, value: Any) -> list[dict[str, Any]] | None:
    """Decode MailVO.i18nParams; ``None`` means the VO has no parameter list."""

    if not isinstance(value, LuaRef) or value.kind != "table":
        return None
    entries, declared = reader.list_items(value)
    if declared is None and not entries:
        return None
    params = []
    for entry in entries:
        fields = _object_fields(reader, entry, _I18N_PARAM_FIELDS)
        params.append({
            "key": str(fields.get("key") or ""),
            "value": _i18n_value(reader, fields.get("value")),
        })
    return params


def _snapshot(
    memory: MumuProcessMemory,
    root_address: int,
    *,
    root_cache_hit: bool,
    state_address: int,
    environment_address: int,
) -> dict[str, Any]:
    # Sequential decode wall stages are nested inside snapshot_decode; never
    # add them to that enclosing total or to read_mail_snapshot elapsed time.
    decode_started = time.perf_counter()
    decode_timings = {}
    reader = LuaJitReader(memory)
    data_fields = _mail_data_fields(reader, root_address)
    mail_values, declared_mail_count = reader.list_items(data_fields.get("mailList"))
    lock_values, declared_lock_count = reader.list_items(data_fields.get("lockList"))
    locked_ids = {
        identity
        for value in lock_values
        if (identity := _identity(reader, value)) is not None
    }
    decode_timings['model_lists'] = time.perf_counter() - decode_started
    decode_started = time.perf_counter()

    items: list[dict[str, Any]] = []
    malformed_count = 0
    for runtime_index, value in enumerate(mail_values):
        fields = _object_fields(reader, value, _MAIL_FIELDS)
        mail_id = _identity(reader, fields.get("id"))
        mail_type = as_int(fields.get("type"))
        rewards, declared_reward_count = reader.list_items(fields.get("rewards"))
        reward_items = [_reward(reader, reward) for reward in rewards]
        reward_count = (
            declared_reward_count
            if declared_reward_count is not None
            else len(reward_items)
        )
        if (
            mail_id is None
            or mail_type is None
            or declared_reward_count is None
            or len(reward_items) != declared_reward_count
        ):
            malformed_count += 1
        reward_getted = fields.get("rewardGetted")
        read = fields.get("read")
        has_attachment = reward_count > 0
        items.append(
            {
                "runtime_index": runtime_index,
                "id": str(mail_id) if mail_id is not None else None,
                "type": mail_type,
                "title": str(fields.get("title") or ""),
                "content": str(fields.get("content") or ""),
                "create_time": _identity(reader, fields.get("createTime")),
                "expire_time": _identity(reader, fields.get("expireTime")),
                "read": read if isinstance(read, bool) else None,
                "reward_getted": (
                    reward_getted if isinstance(reward_getted, bool) else None
                ),
                "sender_name": str(fields.get("senderName") or ""),
                "locked": mail_id in locked_ids if mail_id is not None else None,
                "has_attachment": has_attachment,
                "attachment_count": reward_count,
                "unclaimed_attachment": (
                    has_attachment and reward_getted is False
                ),
                "rewards": reward_items,
                "i18n_params": _i18n_params(reader, fields.get("i18nParams")),
            }
        )

    decode_timings['mail_fields_and_rewards'] = time.perf_counter() - decode_started
    decode_started = time.perf_counter()
    missing_title_types = {
        item["type"] for item in items if not item["title"].strip() and item["type"]
    }
    try:
        loaded_titles = _read_loaded_envelope_titles(
            missing_title_types, memory=memory, reader=reader, state_address=state_address,
        )
        title_error = ""
    except FanxiuRuntimeMemoryError as exc:
        loaded_titles, title_error = {}, str(exc)
    for item in items:
        if not item["title"].strip() and item["type"] in loaded_titles:
            item["runtime_envelope_title"] = loaded_titles[item["type"]]
    decode_timings['envelope_titles'] = time.perf_counter() - decode_started
    decode_started = time.perf_counter()
    item_ids = {
        int(reward["code"])
        for item in items
        for reward in item.get("rewards") or []
        if reward.get("type") == 0 and reward.get("code") is not None
    }
    try:
        item_metadata, item_metadata_evidence = read_loaded_item_metadata(
            item_ids,
            memory=memory,
            reader=reader,
            state_address=state_address,
        )
    except Exception as exc:
        item_metadata = {}
        item_metadata_evidence = {
            "complete": False,
            "source": "DBMgr.ConfigDic[Item.Item]",
            "reason": f"{type(exc).__name__}: {exc}",
            "requested_count": len(item_ids),
            "resolved_count": 0,
        }
    decode_timings['item_metadata'] = time.perf_counter() - decode_started
    decode_started = time.perf_counter()
    for item in items:
        for reward in item.get("rewards") or []:
            if reward.get("type") != 0:
                continue
            metadata = item_metadata.get(int(reward.get("code") or 0))
            if metadata:
                reward.update(metadata)

    decoded_mail_count = len(items)
    decoded_lock_count = len(locked_ids)
    complete = (
        declared_mail_count is not None
        and declared_lock_count is not None
        and decoded_mail_count == declared_mail_count
        and len(lock_values) == declared_lock_count
        and malformed_count == 0
    )
    sequence_fingerprint = mail_snapshot_fingerprint(items)
    decode_timings['enrichment_validation_fingerprint'] = time.perf_counter() - decode_started
    return {
        "ok": complete,
        "available": True,
        "complete": complete,
        "source": "runtime_memory",
        "protocol": "MailMgr.Model.data.mailList",
        "total": declared_mail_count,
        "decoded_count": decoded_mail_count,
        "unread_count": sum(item["read"] is False for item in items),
        "unclaimed_count": sum(item["unclaimed_attachment"] for item in items),
        "locked_count": declared_lock_count,
        "decoded_locked_count": decoded_lock_count,
        "malformed_count": malformed_count,
        "sequence_fingerprint": sequence_fingerprint,
        "snapshot_decode_timings": decode_timings,
        "items": items,
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "captured_at_epoch": time.time(),
        "evidence": {
            "pid": memory.pid,
            "process_start_ticks": memory.process_start_ticks,
            "state_address": f"0x{state_address:x}",
            "environment_address": f"0x{environment_address:x}",
            "root_address": f"0x{root_address:x}",
            "root_cache_hit": root_cache_hit,
            "item_metadata": item_metadata_evidence,
            "envelope_titles": {
                "source": "DBMgr.ConfigDic[Envelope.Envelope]",
                "resolved_count": len(loaded_titles),
                "missing_types": sorted(missing_title_types - loaded_titles.keys()),
                "error": title_error,
            },
        },
    }


def read_mail_snapshot() -> dict[str, Any]:
    """Read current mail facts; refresh a stale manager binding once, without GUI actions."""

    started_at = time.perf_counter()
    timings: dict[str, float] = {}
    memory: MumuProcessMemory | None = None
    attempt_count = 0

    def read_once(
        current_memory: MumuProcessMemory,
        force_rebind: bool,
    ) -> dict[str, Any]:
        nonlocal memory, timings, attempt_count
        memory = current_memory
        attempt_count += 1
        attempt_timings: dict[str, float] = {}
        stage_started_at = time.perf_counter()
        state_address = int(_lua_addresses(current_memory)["state"], 16)
        attempt_timings["lua_state"] = time.perf_counter() - stage_started_at
        stage_started_at = time.perf_counter()
        root, root_cache_hit, environment_address = resolve_lua_global_manager_root(
            current_memory,
            manager_key="mail",
            state_address=state_address,
            global_name="MailMgr",
            required_methods=_MAIL_METHODS,
            validate=_mail_data_fields,
            force_refresh=force_rebind,
        )
        attempt_timings["manager_resolve"] = time.perf_counter() - stage_started_at
        stage_started_at = time.perf_counter()
        result = _snapshot(
            current_memory,
            root,
            root_cache_hit=root_cache_hit,
            state_address=state_address,
            environment_address=environment_address,
        )
        attempt_timings["snapshot_decode"] = time.perf_counter() - stage_started_at
        timings = attempt_timings
        result["evidence"]["snapshot_attempts"] = attempt_count
        return result

    try:
        result = read_runtime_snapshot_with_rebind(read_once)
        result["elapsed_seconds"] = time.perf_counter() - started_at
        result["timings"] = timings
        return result
    except Exception as exc:
        reason = str(exc) if isinstance(exc, FanxiuRuntimeMemoryError) else f"{type(exc).__name__}: {exc}"
        return {
            "ok": False,
            "available": False,
            "complete": False,
            "source": "runtime_memory",
            "reason": reason,
            "snapshot_attempts": attempt_count,
            "elapsed_seconds": time.perf_counter() - started_at,
            "timings": timings,
            "evidence": {
                "pid": memory.pid if memory is not None else None,
                "process_start_ticks": memory.process_start_ticks if memory is not None else None,
            },
        }


def _header_snapshot(
    memory: MumuProcessMemory,
    root_address: int,
    *,
    limit: int,
    root_cache_hit: bool,
    state_address: int,
    environment_address: int,
) -> dict[str, Any]:
    """Decode only the newest mail identities used by the patrol cursor."""

    reader = LuaJitReader(memory)
    data_fields = _mail_data_fields(reader, root_address)
    mail_values, declared_count = reader.list_items(data_fields.get("mailList"))
    if declared_count is None or declared_count != len(mail_values):
        raise FanxiuRuntimeMemoryError("MailMgr 邮件列表声明数量不完整")
    selected = mail_values[: max(1, int(limit or 1))]
    items: list[dict[str, Any]] = []
    for runtime_index, value in enumerate(selected):
        fields = _object_fields(reader, value, _HEADER_FIELDS)
        mail_id = _identity(reader, fields.get("id"))
        mail_type = as_int(fields.get("type"))
        create_time = _identity(reader, fields.get("createTime"))
        if mail_id is None or mail_type is None or create_time is None:
            raise FanxiuRuntimeMemoryError(
                f"MailMgr 最新邮件第 {runtime_index + 1} 项身份不完整"
            )
        items.append({
            "runtime_index": runtime_index,
            "id": str(mail_id),
            "type": mail_type,
            "create_time": create_time,
        })
    return {
        "ok": True,
        "available": True,
        "complete": True,
        "source": "runtime_memory",
        "protocol": "MailMgr.Model.data.mailList.headers",
        "total": declared_count,
        "decoded_count": len(items),
        "items": items,
        "head": items[0] if items else None,
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "captured_at_epoch": time.time(),
        "evidence": {
            "pid": memory.pid,
            "process_start_ticks": memory.process_start_ticks,
            "state_address": f"0x{state_address:x}",
            "environment_address": f"0x{environment_address:x}",
            "root_address": f"0x{root_address:x}",
            "root_cache_hit": root_cache_hit,
        },
    }


def read_mail_header_snapshot(*, limit: int = 16) -> dict[str, Any]:
    """Read a bounded newest-first mail header prefix without opening mail UI."""

    started_at = time.perf_counter()
    timings: dict[str, float] = {}
    memory: MumuProcessMemory | None = None
    attempt_count = 0

    def read_once(
        current_memory: MumuProcessMemory,
        force_rebind: bool,
    ) -> dict[str, Any]:
        nonlocal memory, timings, attempt_count
        memory = current_memory
        attempt_count += 1
        attempt_timings: dict[str, float] = {}
        stage_started_at = time.perf_counter()
        state_address = int(_lua_addresses(current_memory)["state"], 16)
        attempt_timings["lua_state"] = time.perf_counter() - stage_started_at
        stage_started_at = time.perf_counter()
        root, root_cache_hit, environment_address = resolve_lua_global_manager_root(
            current_memory,
            manager_key="mail",
            state_address=state_address,
            global_name="MailMgr",
            required_methods=_MAIL_METHODS,
            validate=_mail_data_fields,
            force_refresh=force_rebind,
        )
        attempt_timings["manager_resolve"] = time.perf_counter() - stage_started_at
        stage_started_at = time.perf_counter()
        result = _header_snapshot(
            current_memory,
            root,
            limit=limit,
            root_cache_hit=root_cache_hit,
            state_address=state_address,
            environment_address=environment_address,
        )
        attempt_timings["header_decode"] = time.perf_counter() - stage_started_at
        timings = attempt_timings
        result["evidence"]["snapshot_attempts"] = attempt_count
        return result

    try:
        result = read_runtime_snapshot_with_rebind(read_once)
        result["elapsed_seconds"] = time.perf_counter() - started_at
        result["timings"] = timings
        return result
    except Exception as exc:
        reason = str(exc) if isinstance(exc, FanxiuRuntimeMemoryError) else f"{type(exc).__name__}: {exc}"
        return {
            "ok": False,
            "available": False,
            "complete": False,
            "source": "runtime_memory",
            "reason": reason,
            "snapshot_attempts": attempt_count,
            "elapsed_seconds": time.perf_counter() - started_at,
            "timings": timings,
            "evidence": {
                "pid": memory.pid if memory is not None else None,
                "process_start_ticks": memory.process_start_ticks if memory is not None else None,
            },
        }


__all__ = ["read_mail_envelope_titles", "read_mail_header_snapshot", "read_mail_snapshot"]
