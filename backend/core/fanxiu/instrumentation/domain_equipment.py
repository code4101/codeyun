"""镇物总览：每次返回 #814 重读游戏已经计算的红点叶子结果。

不复刻材料/品质条件。isQuickActive、父组 finalShowCount 和旧显示实例
都不代表当前可操作状态；使用 RedDotMgr.Model 的各业务叶子结果。
槽位映射已通过 V_Cfg 中名称/原生坐标及真实点击核对。
"""
from datetime import datetime, timezone
from .runtime_memory import FanxiuRuntimeMemoryError, LuaRef, as_int, table_ref
from .ui_runtime_context import (
    read_active_ui_window_panels, read_ui_object_field, read_ui_runtime_snapshot,
    read_ui_selected_tab_panel,
)

# Top to bottom, then left to right; existing fixed-coordinate Shapes.
DOMAIN_EQUIPMENT_SLOTS = (
    (11, '核心', '鼎'), (7, '内圈左上', '旗'), (8, '内圈右上', '图'),
    (9, '内圈左下', '钟'), (10, '内圈右下', '珠'),
    (1, '外圈左上', '符'), (6, '外圈右上', '仪'),
    (2, '外圈左中', '鉴'), (5, '外圈右中', '筹'),
    (3, '外圈左下', '铃'), (4, '外圈右下', '尺'),
)
_REASONS = {'Empty': '空位', 'LevelUp': '装配', 'Shengji': '祭炼',
            'Xilian': '重铸', 'Shenzhu': '铸魂'}


def read_domain_equipment_recast_material() -> dict:
    """Read exact inventory and the selected ordinary reforge's native cost."""
    from .item_resources import read_item_available_counts
    from .resource_auto_use import read_runtime_config_rows

    def read(c):
        def fail(message):
            raise FanxiuRuntimeMemoryError('镇物重铸：' + message, code='runtime_incomplete')

        def ref(value):
            reference = table_ref(value)
            if reference is None:
                fail('原生面板或配置未加载')
            return reference

        def field(obj, key):
            return read_ui_object_field(c, ref(obj).address, key)

        def number(value, key, minimum=1):
            result = as_int(value)
            if isinstance(value, bool) or result is None or value != result or result < minimum:
                fail(f'{key} 无效：{value!r}')
            return result

        def indexed(obj, key):
            return c.reader.numeric_fields(ref(obj).address, frozenset({key})).get(key)

        env = LuaRef('table', c.binding.environment_address)
        hosts = read_active_ui_window_panels(c, 'DomainEquipCultivateMainView')
        selected = read_ui_selected_tab_panel(c, hosts[0].address) if len(hosts) == 1 else None
        if selected is None or selected[1] != 2:
            fail('未唯一绑定到普通重铸页签')
        host, panel = hosts[0], LuaRef('table', selected[0])
        item, slot = ref(field(panel, 'V_ItemVo')), ref(field(panel, 'V_SlotInfoVo'))
        if item != field(host, 'V_ItemVo') or slot != field(host, 'V_Data'):
            fail('详情与重铸页签的镇物身份不符')
        server = field(slot, 'V_ServerData')
        slot_id = number(field(server, 'posId'), '槽位')
        attrs, size = c.reader.list_items(field(server, 'attrs'))
        if size is None or size != len(attrs):
            fail('当前属性列表不完整')
        locks = [field(attr, 'isLock') for attr in attrs]
        if any(type(value) is not bool for value in locks):
            fail('当前属性的锁定状态不完整')
        cost_id = number(field(panel, 'V_CostItemId'), '消耗道具')
        enough = field(panel, 'V_IsEnough')
        if type(enough) is not bool:
            fail('原生材料准入未就绪')

        # Follow the same rank/locked-attribute lookup as UpdateCostInfo.
        ext = field(item, 'ext')
        item_id = number(field(item, 'baseId'), '镇物道具')
        quality = number(field(ext, 'quality'), '品质')
        star = number(field(ext, 'star'), '星级', 0)
        domain = field(field(field(field(env, 'DomainMgr'), 'inst'), 'Model'), 'DomainData')
        if cost_id != field(domain, 'V_SophisticateCostItemId'):
            fail('重铸页的消耗道具与配置不符')
        infos = field(domain, 'V_DomainEquipInfoCfgDic')
        info = indexed(indexed(indexed(infos, item_id), quality), star)

        def config(row, table, key):
            return read_runtime_config_rows(
                c.reader, [ref(row)], environment_address=env.address,
                state_address=c.binding.state_address, group_name='FieldEquip',
                table_name=table, fields=[key],
            )[0][key]

        rank = number(config(info, 'FieldEequipInfo', 'rank'), '品阶')
        db = field(field(env, 'DBMgr'), 'inst')
        costs = c.reader.dictionary_fields(field(db, 'ConfigDic')).get('FieldEquip.FieldCleanseCost')
        row = indexed(costs, rank)
        cost = number(indexed(config(row, 'FieldCleanseCost', 'cleanseCost'), sum(locks)), '单次消耗')
        return cost_id, cost, enough, slot_id

    item_id, cost, enough, slot_id = read_ui_runtime_snapshot(
        ['Window', 'DomainEquipCultivateMainView', 'V_CostItemId'], read)
    counts, evidence = read_item_available_counts([item_id])
    count = counts[item_id]
    if (count >= cost) != enough:
        raise FanxiuRuntimeMemoryError('镇物重铸：原生材料准入与背包不一致', code='runtime_incomplete')
    return {'item_id': item_id, 'count': count, 'cost': cost, 'slot_id': slot_id, 'evidence': evidence}


def read_domain_equipment_activation() -> dict:
    """Read a fresh complete overview; missing or still-calculating data raises."""
    def read(c):
        def fail(message):
            raise FanxiuRuntimeMemoryError(message, code='runtime_incomplete')
        def ref(value):
            result = table_ref(value)
            if result is None:
                fail('镇物红点数据未加载')
            return result
        def field(obj, key):
            return read_ui_object_field(c, ref(obj).address, key)
        panels = read_active_ui_window_panels(c, 'DomainEquipPanel')
        if len(panels) != 1:
            fail('镇物总览未唯一加载')
        mgr = read_ui_object_field(c, c.binding.environment_address, 'RedDotMgr')
        nodes = c.reader.fields(ref(field(field(field(mgr, 'inst'), 'Model'), 'redDotNodeDic')))
        slots = []
        for index, shape, name in DOMAIN_EQUIPMENT_SLOTS:
            active_reasons = []
            for suffix, label in _REASONS.items():
                key = f'DomainEquip_{index}_{suffix}'
                node = c.reader.fields(ref(nodes.get(key)))
                count = node.get('finalShowCount')
                if node.get('redDotId') != key or node.get('needCalculate') is not False:
                    fail(f'镇物红点尚未稳定：{key}')
                if isinstance(count, bool) or not isinstance(count, (int, float)) or count < 0:
                    fail(f'镇物红点结果无效：{key}')
                if count > 0:
                    active_reasons.append(label)
            slots.append({'native_index': index, 'shape': shape, 'name': name,
                          'active': bool(active_reasons), 'reasons': active_reasons})
        return {'complete': True, 'observed_at': datetime.now(timezone.utc).isoformat(),
                'source': 'RedDotMgr.inst.Model.redDotNodeDic.finalShowCount', 'slots': slots}
    return read_ui_runtime_snapshot(
        ['Window', 'DomainEquipPanel', 'uId', 'V_uId', 'RedDotMgr', 'inst', 'Model', 'redDotNodeDic'], read)
