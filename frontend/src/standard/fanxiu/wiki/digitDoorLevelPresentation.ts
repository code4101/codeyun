import type {
  FanxiuDigitDoorDoorEffectOption,
  FanxiuDigitDoorDoorEffectPool,
  FanxiuDigitDoorDoorRefreshPoint,
  FanxiuDigitDoorLevelConfig,
  FanxiuDigitDoorLevelSearchItem,
  FanxiuDigitDoorMonsterRefreshMonster,
  FanxiuDigitDoorMonsterRefreshPoint,
  FanxiuDigitDoorMonsterSkill,
  FanxiuDigitDoorRewardItem,
  FanxiuDigitDoorStageOption,
  FanxiuDigitDoorStageReward,
} from '@/api/fanxiu/digitDoor'
import { compactText, uniqueLabels } from './wikiPresentation'

export function getDigitDoorLevelTitle(item: FanxiuDigitDoorLevelSearchItem | FanxiuDigitDoorLevelConfig | null | undefined) {
  if (!item) return ''
  const name = String((item as FanxiuDigitDoorLevelConfig).name_plain || item.name || '').trim()
  return name || `关卡 ${item.id ?? ''}`.trim()
}

export function getDigitDoorLevelMeta(item: FanxiuDigitDoorLevelSearchItem | FanxiuDigitDoorLevelConfig | null | undefined) {
  return [
    item?.stage ? `章节 ${item.stage}` : '',
    item?.layer ? `第 ${item.layer} 关` : '',
    item?.sub_layer ? `小关 ${item.sub_layer}` : '',
    item?.door_count ? `${item.door_count} 门` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorLevelRewardTitlePlain(item: FanxiuDigitDoorLevelConfig | FanxiuDigitDoorLevelSearchItem | null | undefined) {
  return String((item as FanxiuDigitDoorLevelConfig | null | undefined)?.reward_show_title_plain || stripFanxiuRichTags(item?.reward_show_title || '')).trim()
}

export function getDigitDoorLevelRewardTitleRich(item: FanxiuDigitDoorLevelConfig | null | undefined) {
  return String(item?.reward_show_title || item?.reward_show_title_plain || '').trim()
}

export function getDigitDoorStageName(stage: FanxiuDigitDoorStageReward | FanxiuDigitDoorStageOption | null | undefined) {
  return String((stage as FanxiuDigitDoorStageReward | null | undefined)?.title_plain || (stage as FanxiuDigitDoorStageReward | null | undefined)?.title || stage?.name || '').trim()
}

export function getDigitDoorLevelRewardText(item: FanxiuDigitDoorRewardItem | null | undefined) {
  if (!item) return ''
  if (item.text) return String(item.text)
  const name = String(item.item?.name || item.id || item.raw || '').trim()
  return item.count ? `${name}x${item.count}` : name
}

export function getDigitDoorLevelRewardMeta(item: FanxiuDigitDoorRewardItem | null | undefined) {
  const extraMarkName = item?.reward_result?.extra_mark_name
  return [
    item?.item?.quality_name,
    item?.id ? `ID ${item.id}` : '',
    extraMarkName && extraMarkName !== 'RewardType.ExtraMark.Common' ? extraMarkName : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorRewardResultBadges(item: FanxiuDigitDoorRewardItem | null | undefined) {
  const result = item?.reward_result
  if (!result) return []
  const typeName = String(result.runtime_reward_type_name || '').trim()
  const typeValue = String(result.runtime_reward_type ?? '').trim()
  const code = String(result.code ?? item?.id ?? '').trim()
  const amount = String(result.amount ?? item?.count ?? '').trim()
  const extraMark = String(result.extra_mark ?? item?.extra_mark ?? '0').trim()
  return [
    typeName ? `${typeName}${typeValue ? `(${typeValue})` : ''}` : '',
    code ? `code ${code}` : '',
    amount ? `amount ${amount}` : '',
    extraMark ? `extraMark ${extraMark}` : '',
  ].filter(Boolean)
}

export function getDigitDoorRewardResultNote(item: FanxiuDigitDoorRewardItem | null | undefined) {
  const note = String(item?.reward_result?.note || '').trim()
  if (!note) return ''
  if (note.includes('omits extraMark')) return ''
  if (note.includes('negative amount')) return '静态预览使用负数占位，最终数量看回包'
  return note
}

export function getDigitDoorLevelRawRows(item: FanxiuDigitDoorLevelConfig | null | undefined) {
  if (!item) return []
  return [
    ['配置 ID', item.id],
    ['章节', item.stage],
    ['Group', item.group],
    ['Layer', item.layer],
    ['SubLayer', item.sub_layer],
    ['InitChar', item.init_char],
    ['Scene', item.scene_id],
    ['Monster', (item.monster ?? []).join(' / ')],
    ['DoorTypes', item.door_type_counts ? Object.entries(item.door_type_counts).map(([key, count]) => `${key}:${count}`).join(' / ') : ''],
    ['FirstDoorTimes', (item.first_door_times ?? []).join(' / ')],
  ].map(([label, value]) => ({ label: String(label), value: formatRawValue(value) })).filter(row => row.value)
}

export function getDigitDoorDoorRefreshChips(item: FanxiuDigitDoorLevelConfig | null | undefined) {
  const summary = item?.door_refresh?.summary
  if (!summary) return []
  const timeRange = summary.first_refresh_time && summary.last_refresh_time
    ? `${summary.first_refresh_time}-${summary.last_refresh_time} 秒`
    : ''
  return uniqueLabels([
    summary.point_count ? `${summary.point_count} 个刷门点` : '',
    timeRange,
    summary.side_counts || '',
    summary.special_rule_count ? `${summary.special_rule_count} 个特殊池字段` : '',
    summary.max_hp ? `最高血量 ${summary.max_hp}` : '',
    summary.pool_semantic_preview ? compactText(summary.pool_semantic_preview, 96) : '',
    summary.replacement_pool_preview ? compactText(summary.replacement_pool_preview, 96) : '',
    summary.effect_pool_preview ? compactText(summary.effect_pool_preview, 80) : '',
  ])
}

export function getDigitDoorDoorRefreshEffectText(item: FanxiuDigitDoorDoorRefreshPoint | null | undefined) {
  if (!item) return ''
  if (item.pool_semantic_text) return item.pool_semantic_text
  if (item.effect_pool_preview) return item.effect_pool_preview
  const types = item.customized_type_values?.filter(Boolean).join(' / ')
  return types ? `customizedType ${types}` : ''
}

function getDigitDoorDoorEffectOptionLabel(item: FanxiuDigitDoorDoorEffectOption | null | undefined) {
  if (!item) return ''
  if (item.display_text) return item.display_text
  const skillCount = Number(item.skill_count || item.skill_ids?.length || 0)
  return [
    item.char_name,
    item.effect_show,
    skillCount ? `${skillCount} 技能` : '',
  ].filter(Boolean).join(' · ')
}

function hasDigitDoorEffectOptionValue(value: unknown) {
  return value !== undefined && value !== null && value !== ''
}

function getDigitDoorDoorEffectOptionWeightText(item: FanxiuDigitDoorDoorEffectOption | null | undefined) {
  if (!item) return ''
  return hasDigitDoorEffectOptionValue(item.refresh_weights)
    ? `权重 ${item.refresh_weights}`
    : '权重 未填'
}

function getDigitDoorDoorEffectOptionPutBackText(item: FanxiuDigitDoorDoorEffectOption | null | undefined) {
  if (!item || !hasDigitDoorEffectOptionValue(item.put_back)) return ''
  return `放回 ${item.put_back}`
}

function getDigitDoorDoorEffectOptionChipHint(item: FanxiuDigitDoorDoorEffectOption | null | undefined) {
  if (!item) return ''
  return [
    item.effect_hint_preview,
    getDigitDoorDoorEffectOptionWeightText(item),
    getDigitDoorDoorEffectOptionPutBackText(item),
  ].filter(Boolean).join(' · ')
}

function getDigitDoorDoorEffectOptionTitle(item: FanxiuDigitDoorDoorEffectOption | null | undefined) {
  if (!item) return ''
  return [
    getDigitDoorDoorEffectOptionLabel(item),
    item.show_tips,
    item.effect_hints?.length ? `效果：${item.effect_hints.join(' / ')}` : '',
    `权重：${hasDigitDoorEffectOptionValue(item.refresh_weights) ? item.refresh_weights : '未填'}`,
    hasDigitDoorEffectOptionValue(item.put_back) ? `放回：${item.put_back}` : '',
    item.skill_names?.length ? `技能：${item.skill_names.join(' / ')}` : '',
    item.effect_id ? `SkillRefreshEffect ${item.effect_id}` : '',
  ].filter(Boolean).join('\n')
}

export function getDigitDoorDoorEffectOptionChips(item: FanxiuDigitDoorDoorRefreshPoint | null | undefined) {
  const options = item?.effect_options ?? []
  const chips = options.slice(0, 6).map(option => ({
    key: String(option.effect_id ?? option.display_text ?? option.effect_show ?? ''),
    label: compactText(getDigitDoorDoorEffectOptionLabel(option), 34),
    title: getDigitDoorDoorEffectOptionTitle(option),
    more: false,
  }))
  if (options.length > 6) {
    chips.push({
      key: `more-${item?.point_id ?? ''}`,
      label: `另 ${options.length - 6} 个候选`,
      title: (item?.effect_option_preview || '').split(' / ').join('\n'),
      more: true,
    })
  }
  return chips.filter(chip => chip.label)
}

export function getDigitDoorDoorSpecialEffectOptionChips(item: FanxiuDigitDoorDoorRefreshPoint | null | undefined) {
  const chips: Array<{ key: string; label: string; title: string; more: boolean }> = []
  let hiddenCount = 0
  const pushGroup = (prefix: string, options: FanxiuDigitDoorDoorEffectOption[] | undefined) => {
    const rows = options ?? []
    if (!rows.length || chips.length >= 6) {
      hiddenCount += rows.length
      return
    }
    const visibleCount = Math.min(rows.length, 2, 6 - chips.length)
    for (const option of rows.slice(0, visibleCount)) {
      const label = [prefix, getDigitDoorDoorEffectOptionLabel(option)].filter(Boolean).join(' · ')
      chips.push({
        key: `special-${prefix}-${option.effect_id ?? option.display_text ?? chips.length}`,
        label: compactText(label, 42),
        title: getDigitDoorDoorEffectOptionTitle(option),
        more: false,
      })
    }
    hiddenCount += Math.max(0, rows.length - visibleCount)
  }
  for (const rule of item?.special_rules ?? []) {
    if (rule.kind === 'debuff_pool') {
      pushGroup(rule.semantic_label || '负面门池', rule.effect_options)
    }
    for (const option of rule.options ?? []) {
      const prefix = option.rate_text
        ? `${option.semantic_label || '特殊池'} ${option.rate_text}`
        : option.semantic_label || '特殊池'
      pushGroup(prefix, option.effect_options)
    }
  }
  if (hiddenCount > 0) {
    chips.push({
      key: `special-more-${item?.point_id ?? ''}`,
      label: `另 ${hiddenCount} 个特殊候选`,
      title: '',
      more: true,
    })
  }
  return chips.filter(chip => chip.label)
}

export function getDigitDoorDoorEffectPoolTitle(pool: FanxiuDigitDoorDoorEffectPool | null | undefined) {
  if (!pool) return ''
  return pool.semantic_label || (pool.customized_type ? `customizedType ${pool.customized_type}` : '门效果池')
}

export function getDigitDoorDoorEffectPoolMeta(pool: FanxiuDigitDoorDoorEffectPool | null | undefined) {
  if (!pool) return []
  const sourceText = pool.source_labels?.length ? pool.source_labels.join(' / ') : ''
  const rateText = pool.rate_texts?.length ? `特殊权重 ${pool.rate_texts.join(' / ')}` : ''
  return uniqueLabels([
    pool.customized_type ? `customizedType ${pool.customized_type}` : '',
    sourceText,
    pool.point_count ? `${pool.point_count} 个刷门点` : '',
    pool.point_time_preview ? `时间 ${pool.point_time_preview}` : '',
    pool.effect_count ? `${pool.effect_count} 个候选效果` : '',
    pool.refresh_weight_summary ? `池内权重 ${pool.refresh_weight_summary}` : '',
    pool.put_back_summary ? `放回 ${pool.put_back_summary}` : '',
    rateText,
  ])
}

export function getDigitDoorDoorEffectPoolChips(pool: FanxiuDigitDoorDoorEffectPool | null | undefined) {
  return (pool?.effect_options ?? []).map(option => ({
    key: String(option.effect_id ?? option.display_text ?? option.effect_show ?? ''),
    label: compactText(getDigitDoorDoorEffectOptionLabel(option), 42),
    hint: compactText(getDigitDoorDoorEffectOptionChipHint(option), 48),
    title: getDigitDoorDoorEffectOptionTitle(option),
  })).filter(chip => chip.label)
}

export function getDigitDoorDoorRefreshStatsText(item: FanxiuDigitDoorDoorRefreshPoint | null | undefined) {
  if (!item) return ''
  return [
    item.hp ? `血 ${item.hp}` : '',
    item.attack ? `攻 ${item.attack}` : '',
    item.door_damage ? `门伤 ${item.door_damage}` : '',
    item.volume ? `体积 ${item.volume}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorDoorRefreshSpecialText(item: FanxiuDigitDoorDoorRefreshPoint | null | undefined) {
  if (!item) return ''
  if (item.special_rule_text) return item.special_rule_text
  if (item.replacement_pool_semantic_text && item.special_rule_projection) {
    return `${item.replacement_pool_semantic_text}；${item.special_rule_projection}`
  }
  if (item.replacement_pool_semantic_text) return item.replacement_pool_semantic_text
  if (item.special_rule_projection) return item.special_rule_projection
  if (item.debuff_door_type) return `负面门池 ${item.debuff_door_type}`
  return item.server_boundary || ''
}

export function getDigitDoorMonsterRefreshChips(item: FanxiuDigitDoorLevelConfig | null | undefined) {
  const summary = item?.monster_refresh?.summary
  if (!summary) return []
  const waveRange = summary.first_wave && summary.last_wave
    ? `${summary.first_wave}-${summary.last_wave} 波`
    : summary.wave_count ? `${summary.wave_count} 波` : ''
  const declaredNames = (summary.declared_monster_names ?? []).join(' / ')
  return uniqueLabels([
    waveRange,
    summary.refresh_point_count ? `${summary.refresh_point_count} 刷新点` : '',
    summary.refresh_monster_count ? `${summary.refresh_monster_count} 种刷新怪` : '',
    summary.max_attack ? `最高攻击 ${summary.max_attack}` : '',
    summary.max_hp ? `最高血量 ${summary.max_hp}` : '',
    declaredNames ? `配置怪 ${declaredNames}` : '',
  ])
}

export function getDigitDoorMonsterName(item: FanxiuDigitDoorMonsterRefreshPoint | null | undefined) {
  if (!item) return ''
  const name = String(item.monster_name || '').trim()
  if (name) return name
  return item.monster_id ? `怪物 ${item.monster_id}` : '刷新点'
}

function getDigitDoorMonsterRefreshProjectionText(item: FanxiuDigitDoorMonsterRefreshPoint | null | undefined) {
  const fieldOrder = ['refreshTotalNum', 'refreshNum', 'refreshTime', 'waveTime', 'nextWaveCondition', 'refreshType', 'refreshPos']
  const projections = item?.value_projections ?? []
  return fieldOrder
    .flatMap(field => projections.filter(row => row.field === field))
    .map(row => row.projection)
    .filter((text): text is string => Boolean(text))
    .join(' · ')
}

export function getDigitDoorMonsterTimingText(item: FanxiuDigitDoorMonsterRefreshPoint | null | undefined) {
  if (!item) return ''
  const projected = getDigitDoorMonsterRefreshProjectionText(item)
  if (projected) return projected
  return [
    item.refresh_total_num ? `总数 ${item.refresh_total_num}` : '',
    item.refresh_num ? `每批 ${item.refresh_num}` : '',
    item.refresh_time ? `间隔 ${item.refresh_time}` : '',
    item.wave_time ? `波长 ${item.wave_time}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorMonsterStatsText(item: FanxiuDigitDoorMonsterRefreshPoint | null | undefined) {
  if (!item) return ''
  const projected = item.attribute_projections
    ?.map(row => row.projection)
    .filter((text): text is string => Boolean(text))
    .join(' · ')
  if (projected) return projected
  return [
    item.attack ? `攻 ${item.attack}` : '',
    item.hp ? `血 ${item.hp}` : '',
    item.atk_speed ? `速 ${item.atk_speed}` : '',
    item.critical ? `暴 ${item.critical}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorMonsterSkillText(item: FanxiuDigitDoorMonsterRefreshPoint | null | undefined) {
  if (!item) return ''
  return item.default_skill_ids ? `技能 ${item.default_skill_ids}` : ''
}

export function getDigitDoorMonsterCardMeta(item: FanxiuDigitDoorMonsterRefreshMonster | null | undefined) {
  if (!item) return ''
  return [
    item.monster_id ? `ID ${item.monster_id}` : '',
    item.type ? `类型 ${item.type}` : '',
    item.speed ? `速度 ${item.speed}` : '',
    item.default_skill_count ? `${item.default_skill_count} 技能` : item.default_skill_ids ? `技能 ${item.default_skill_ids}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorMonsterSkillTitle(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  return item?.id ? `技能 ${item.id}` : '技能'
}

export function getDigitDoorMonsterSkillMeta(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  if (!item) return ''
  const effectClasses = item.timeline_effect?.effect_classes?.filter(Boolean) ?? []
  const flowLabels = item.timeline_effect?.class_flows
    ?.flatMap(flow => flow.flow_labels?.filter(Boolean) ?? [])
    .filter(Boolean) ?? []
  const configFields = item.timeline_effect?.skill_data_accessors
    ?.map(accessor => accessor.config_field)
    .filter(Boolean) ?? []
  const buffLabels = item.buff_effects
    ?.map(buff => buff.buff_type_name || buff.buff_id)
    .filter(Boolean) ?? []
  const sections = item.timeline_effect?.sections?.filter(Boolean) ?? []
  return [
    item.type_name ? `${item.type_name}(${item.type ?? ''})` : item.type ? `类型 ${item.type}` : '',
    item.trigger_name ? `${item.trigger_name}(${item.trigger ?? ''})` : item.trigger ? `触发 ${item.trigger}` : '',
    item.timeline_id ? `timeline ${item.timeline_id}` : '',
    effectClasses.length ? `效果 ${effectClasses.slice(0, 4).join('/')}` : '',
    flowLabels.length ? `流程 ${Array.from(new Set(flowLabels)).slice(0, 4).join('/')}` : '',
    configFields.length ? `参数 ${Array.from(new Set(configFields)).slice(0, 5).join('/')}` : '',
    sections.length ? `阶段 ${sections.join('/')}` : '',
    item.cd ? `CD ${item.cd}` : '',
    item.damage ? `伤害 ${item.damage}` : '',
    item.distance ? `距离 ${item.distance}` : '',
    item.hp_limit ? `血线 ${item.hp_limit}` : '',
    buffLabels.length ? `Buff ${Array.from(new Set(buffLabels.map(String))).slice(0, 4).join('/')}` : item.buff_id ? `Buff ${item.buff_id}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorMonsterSkillFlowHints(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  return item?.timeline_effect?.class_flows
    ?.map(flow => flow.flow_hint)
    .filter((hint): hint is string => Boolean(hint)) ?? []
}

export function getDigitDoorMonsterSkillAccessorHints(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  return item?.timeline_effect?.skill_data_accessors
    ?.map(accessor => {
      if (!accessor.config_field || !accessor.accessor) return ''
      return `${accessor.accessor} -> ${accessor.config_field}${accessor.transform ? `：${accessor.transform}` : ''}`
    })
    .filter((hint): hint is string => Boolean(hint)) ?? []
}

export function getDigitDoorMonsterSkillValueProjectionHints(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  return item?.value_projections
    ?.map(row => row.projection ? `${row.field || 'value'}：${row.projection}` : '')
    .filter((hint): hint is string => Boolean(hint)) ?? []
}

export function getDigitDoorMonsterSkillBuffHints(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  return item?.buff_effects
    ?.map(buff => {
      if (buff.runtime_hint) return buff.runtime_hint
      const label = buff.buff_type_name || buff.buff_id
      if (!label) return ''
      return `Buff ${label}`
    })
    .filter((hint): hint is string => Boolean(hint)) ?? []
}

export function getDigitDoorMonsterSkillBuffFormulaHints(item: FanxiuDigitDoorMonsterSkill | null | undefined) {
  return item?.buff_effects
    ?.flatMap(buff => buff.formula_projections
      ?.map(row => row.projection ? `${row.field || 'formula'}：${row.projection}` : '')
      .filter(Boolean) ?? [])
    .filter((hint): hint is string => Boolean(hint)) ?? []
}

function formatRawValue(value: unknown) {
  if (value === null || value === undefined || value === '') return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function stripFanxiuRichTags(value: string) {
  return String(value || '')
    .replace(/<color=#[0-9a-fA-F]{3,8}>/gi, '')
    .replace(/<\/color>/gi, '')
    .replace(/<size=[0-9]{1,3}>/gi, '')
    .replace(/<\/size>/gi, '')
    .trim()
}
