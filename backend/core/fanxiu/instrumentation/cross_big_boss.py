"""Read the cross-server big boss selected by the client's own manager."""
from datetime import datetime

from backend.core.fanxiu.instrumentation.runtime_memory import as_int, table_ref
from backend.core.fanxiu.instrumentation.ui_runtime_context import acquire_lua_global_runtime_context


def read_cross_big_boss_snapshot() -> dict:
    """Observe loaded CrossneutralbossData; never open a panel or send a packet.

    Callers bind this cross-server boss to their activity through its real
    entrance page. A dead flag without a same-period end time is insufficient
    to close an obligation. No child address survives this observation.
    """
    ctx = acquire_lua_global_runtime_context(["CrossneutralbossMgr"])
    fields = ctx.loaded_manager_fields("CrossneutralbossMgr", frozenset({"Inst_get", "LuaCrossneutralbossMgr"}))
    inst = ctx.reader.fields(table_ref(fields.get("inst")))
    model = ctx.reader.fields(table_ref(inst.get("Model")))
    data = ctx.reader.fields(table_ref(model.get("CrossneutralbossData")))
    boss = ctx.reader.fields(table_ref(data.get("bigBossInfoVo")))

    def number(key):
        value = boss.get(key)
        return ctx.reader.long(value) if table_ref(value) is not None else as_int(value)

    result = {"available": bool(boss), "read_only": True, "source": "runtime_memory",
              "captured_at": datetime.now().astimezone().isoformat(),
              "map_id": number("mapId"), "boss_id": number("bossId"),
              "boss_group_id": number("bossGroupId"), "hp": number("currHp"),
              "max_hp": number("maxHp"), "is_dead": boss.get("isDead"),
              "is_big_boss": boss.get("isBigBoss"),
              "end_epoch_ms": number("endTime"), "big_boss_end_epoch_ms": number("bigBossEndTime"),
              "next_refresh_epoch_ms": number("bigBossNextRefreshTime"),
              "evidence": {"pid": ctx.binding.pid, "process_start_ticks": ctx.binding.process_start_ticks}}
    result["complete"] = (result["is_big_boss"] is True and isinstance(result["is_dead"], bool)
                          and all(isinstance(result[k], int) for k in ("map_id", "boss_id", "hp", "max_hp"))
                          and result["map_id"] > 0 and result["boss_id"] > 0
                          and result["max_hp"] > 0 and result["hp"] >= 0)
    return result
