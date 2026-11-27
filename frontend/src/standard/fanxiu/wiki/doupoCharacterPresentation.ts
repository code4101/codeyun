import type {
  FanxiuDoupoTDAttrEntry,
  FanxiuDoupoTDBuffFlowFunction,
  FanxiuDoupoTDBuffRuntime,
  FanxiuDoupoTDComposeCard,
  FanxiuDoupoTDComposeProgressReward,
  FanxiuDoupoTDComposeQualitySource,
  FanxiuDoupoTDDrawSource,
  FanxiuDoupoTDLogicSkill,
  FanxiuDoupoTDPartnerCard,
  FanxiuDoupoTDPartnerSearchItem,
  FanxiuDoupoTDRewardItem,
  FanxiuDoupoTDSkill,
  FanxiuDoupoTDSkillStrength,
} from '@/api/fanxiu/doupo'
import { uniqueLabels } from './wikiPresentation'

export function getDoupoTDMeta(item: FanxiuDoupoTDPartnerSearchItem | FanxiuDoupoTDPartnerCard | null | undefined) {
  return [
    item?.positioning,
    item?.skill_name ? `绝技 ${item.skill_name}` : '',
    item?.compose_card_count ? `${item.compose_card_count} 卡` : '',
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDComposeMeta(card: FanxiuDoupoTDComposeCard | null | undefined) {
  return [
    card?.quality_name,
    Number(card?.star || 0) > 0 ? `${card?.star}星` : '',
    card?.show_item?.quality_name,
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDAttrText(entries: FanxiuDoupoTDAttrEntry[] | null | undefined) {
  return (entries ?? []).map(item => item.text).filter(Boolean).join('\n')
}

export function getDoupoTDSkillMeta(skill: FanxiuDoupoTDSkill | null | undefined) {
  return [
    skill?.skill_type ? `类型 ${skill.skill_type}` : '',
    skill?.id ? `ID ${skill.id}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDLogicSkillTitle(skill: FanxiuDoupoTDLogicSkill | null | undefined, index: number) {
  return skill?.id ? `技能 ${skill.id}` : `技能 ${index + 1}`
}

export function getDoupoTDLogicSkillMeta(skill: FanxiuDoupoTDLogicSkill | null | undefined) {
  return [
    skill?.skillType ? `类型 ${skill.skillType}` : '',
    skill?.level ? `${skill.level}级` : '',
    skill?.damage ? `伤害 ${skill.damage}` : '',
    skill?.cd ? `CD ${skill.cd}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDRuntimeTimelineChips(skill: FanxiuDoupoTDLogicSkill | null | undefined) {
  return (skill?.runtime?.timeline_ids ?? []).map(item => `TL ${item}`)
}

const doupoTDBuffFlagLabels: Record<string, string> = {
  starts_buff: '启动',
  updates_timer: '计时',
  custom_do_buff_logic: '逻辑',
  layer_logic: '层数',
  uses_trigger_buff: '派生',
  uses_timeline: 'Timeline',
  uses_add_attr: '属性',
  uses_damage: '伤害',
  adds_runtime_buff: '加Buff',
  removes_runtime_buff: '移除',
  has_percent_trigger: '概率',
  controls_release_skill: '放技',
  controls_status: '状态',
}

const doupoTDFlowCategoryLabels: Record<string, string> = {
  add_buff: '加Buff',
  remove_buff: '移除',
  random_gate: '概率',
  skill_filter: '技能过滤',
  target_buff_check: '目标检查',
  target_selection: '目标选择',
  trigger_buff_ids: '派生',
  buff_config_lookup: '配置读取',
  layer: '叠层',
  lifetime: '生命周期',
  dispatch: '分发',
  timeline: 'Timeline',
}

export function getDoupoTDBuffTitle(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  if (!buff) return ''
  const typeName = String(buff.type_name || '').trim()
  return typeName && typeName !== 'None' ? typeName : `Buff ${buff.id ?? ''}`.trim()
}

export function getDoupoTDBuffMeta(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  return [
    buff?.buff_class,
    buff?.trigger_type,
    buff?.target_type_name,
    buff?.layer_type_name,
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDBuffFlagLabels(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  return (buff?.semantic_flags ?? [])
    .map(flag => doupoTDBuffFlagLabels[flag] || flag)
    .slice(0, 4)
}

export function getDoupoTDBuffExtraLines(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  if (!buff) return []
  return [
    buff.add_attr ? `属性 ${buff.add_attr}` : '',
    buff.damage ? `伤害 ${buff.damage}` : '',
    buff.timeline_id ? `Timeline ${buff.timeline_id}` : '',
    buff.trigger_buff_ids?.length ? `派生 ${buff.trigger_buff_ids.join(' / ')}` : '',
  ].filter(Boolean)
}

export function getDoupoTDBuffFlowHint(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  return String(buff?.flow?.hint || '').trim()
}

export function getDoupoTDBuffFlowChips(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  const categories = (buff?.flow?.categories ?? [])
    .map(category => doupoTDFlowCategoryLabels[category] || category)
    .filter(Boolean)
  const stats = [
    buff?.flow?.function_count ? `${buff.flow.function_count}函数` : '',
    buff?.flow?.flow_step_count ? `${buff.flow.flow_step_count}步` : '',
  ].filter(Boolean)
  return uniqueLabels([...categories, ...stats]).slice(0, 7)
}

export function getDoupoTDBuffFlowFunctions(buff: FanxiuDoupoTDBuffRuntime | null | undefined) {
  return (buff?.flow?.key_functions ?? []).filter(item => item?.name).slice(0, 4)
}

export function getDoupoTDBuffFlowFunctionLabel(item: FanxiuDoupoTDBuffFlowFunction) {
  const name = String(item.name || '').trim()
  const categories = (item.categories ?? [])
    .filter(category => category !== 'entry' && category !== 'super_call' && category !== 'guard')
    .map(category => doupoTDFlowCategoryLabels[category] || category)
    .slice(0, 3)
  return categories.length ? `${name} · ${categories.join('/')}` : name
}

export function getDoupoTDStrengthMeta(item: FanxiuDoupoTDSkillStrength | null | undefined) {
  return [
    item?.quality_name,
    item?.level ? `${item.level}级` : '',
    item?.unlock_description,
  ].filter(Boolean).join(' · ')
}

function getDoupoTDRewardText(reward: FanxiuDoupoTDRewardItem | null | undefined) {
  if (!reward) return ''
  if (reward.text) return reward.text
  const name = String(reward.item?.name || reward.id || '').trim()
  return reward.count ? `${name}x${reward.count}` : name
}

export function getDoupoTDRewardsText(rewards: FanxiuDoupoTDRewardItem[] | null | undefined) {
  return (rewards ?? []).map(getDoupoTDRewardText).filter(Boolean).join(' / ')
}

export function getDoupoTDEntryText(entry: { title?: string; chance_text?: string; weight?: string | number } | null | undefined) {
  if (!entry) return ''
  const chance = entry.chance_text ? ` ${entry.chance_text}` : ''
  return `${entry.title || '卡牌'}${chance}`.trim()
}

export function getDoupoTDDrawSourceTitle(source: FanxiuDoupoTDDrawSource | null | undefined) {
  return source?.item?.name || (source?.item_id ? `抽卡道具 ${source.item_id}` : `抽卡池 ${source?.id ?? ''}`)
}

export function getDoupoTDDrawSourceMeta(source: FanxiuDoupoTDDrawSource | null | undefined) {
  return [
    source?.id ? `池 ${source.id}` : '',
    source?.total_weight ? `总权重 ${source.total_weight}` : '',
    source?.rewards?.length ? `附带 ${getDoupoTDRewardsText(source.rewards)}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDComposeSourceTitle(source: FanxiuDoupoTDComposeQualitySource | null | undefined) {
  return source?.quality_name || (source?.quality ? `品质 ${source.quality}` : `合成池 ${source?.id ?? ''}`)
}

export function getDoupoTDComposeSourceMeta(source: FanxiuDoupoTDComposeQualitySource | null | undefined) {
  return [
    source?.id ? `池 ${source.id}` : '',
    source?.total_weight ? `总权重 ${source.total_weight}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDoupoTDProgressRewardTitle(item: FanxiuDoupoTDComposeProgressReward | null | undefined) {
  return item?.progress ? `${item.progress} 抽` : `进度 ${item?.id ?? ''}`
}
