import type {
  FanxiuDigitDoorBuffRuntime,
  FanxiuDigitDoorCharacterCard,
  FanxiuDigitDoorCharacterSearchItem,
  FanxiuDigitDoorDoorEffect,
  FanxiuDigitDoorLevelMilestone,
  FanxiuDigitDoorLogicSkill,
  FanxiuDigitDoorSkill,
  FanxiuDigitDoorSkillEnhanceEffect,
} from '@/api/fanxiu/digitDoor'
import { ATTR_LABELS } from './wikiPresentation'

export function getDigitDoorMeta(item: FanxiuDigitDoorCharacterSearchItem | FanxiuDigitDoorCharacterCard | null | undefined) {
  return [
    item?.quality_label ? `${item.quality_label}品` : '',
    item?.positioning,
    item?.skill_name ? `神通 ${item.skill_name}` : '',
    item?.door_effect_count ? `${item.door_effect_count}门` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorSkillMeta(skill: FanxiuDigitDoorSkill | null | undefined) {
  return [
    skill?.level_show ? `${skill.level_show}级` : '',
    skill?.skill_patch,
    skill?.runtime?.damage_text ? `伤害 ${skill.runtime.damage_text}` : '',
    skill?.runtime?.cd_ms ? `CD ${Number(skill.runtime.cd_ms) / 1000}s` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorLogicSkillTitle(skill: FanxiuDigitDoorLogicSkill | null | undefined, index: number) {
  return skill?.id ? `逻辑技能 ${skill.id}` : `逻辑技能 ${index + 1}`
}

export function getDigitDoorLogicSkillMeta(skill: FanxiuDigitDoorLogicSkill | null | undefined) {
  return [
    skill?.skill_type ? `类型 ${skill.skill_type}` : '',
    skill?.level ? `${skill.level}级` : '',
    skill?.damage_text ? `伤害 ${skill.damage_text}` : '',
    skill?.cd_ms ? `CD ${Number(skill.cd_ms) / 1000}s` : '',
    skill?.timeline_id ? `TL ${skill.timeline_id}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorBuffTitle(buff: FanxiuDigitDoorBuffRuntime | null | undefined) {
  if (!buff) return ''
  return buff.id ? `Buff ${buff.id}` : 'Buff'
}

export function getDigitDoorBuffMeta(buff: FanxiuDigitDoorBuffRuntime | null | undefined) {
  return [
    buff?.type ? `type ${buff.type}` : '',
    buff?.target_type ? `target ${buff.target_type}` : '',
    buff?.trigger_type,
    buff?.eff_type ? `eff ${buff.eff_type}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorBuffLines(buff: FanxiuDigitDoorBuffRuntime | null | undefined) {
  if (!buff) return []
  return [
    buff.damage_text ? `伤害 ${buff.damage_text}` : '',
    buff.add_attr ? `属性 ${buff.add_attr}` : '',
    buff.shield ? `护盾 ${buff.shield}` : '',
    buff.slow_down ? `减速 ${buff.slow_down}` : '',
    buff.duration !== null && buff.duration !== undefined ? `时长 ${buff.duration}` : '',
    buff.timeline_id ? `TL ${buff.timeline_id}` : '',
  ].filter(Boolean)
}

export function getDigitDoorEnhanceMeta(item: FanxiuDigitDoorSkillEnhanceEffect | null | undefined) {
  return [
    item?.skill ? `技能组 ${item.skill}` : '',
    item?.skill_type ? `类型 ${item.skill_type}` : '',
    item?.buff_id ? `Buff ${item.buff_id}` : '',
    item?.mutex_timeline ? `替换TL ${item.mutex_timeline}` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorEnhanceLines(item: FanxiuDigitDoorSkillEnhanceEffect | null | undefined) {
  if (!item) return []
  return [
    item.ext_release_count ? `追加释放 ${item.ext_release_count}` : '',
    item.ext_hit_num ? `追加命中 ${item.ext_hit_num}` : '',
    item.ext_penetrate ? `穿透 +${item.ext_penetrate}` : '',
    item.ext_atk_distance ? `距离 +${item.ext_atk_distance}` : '',
  ].filter(Boolean)
}

export function getDigitDoorDoorMeta(item: FanxiuDigitDoorDoorEffect | null | undefined) {
  return [
    item?.door_type_label,
    item?.refresh_weights ? `权重 ${item.refresh_weights}` : '',
    item?.skill_ids?.length ? `${item.skill_ids.length}技能效果` : '',
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorDoorSkillMeta(skill: FanxiuDigitDoorSkill | null | undefined) {
  return [
    skill?.skill_title_plain,
    getDigitDoorSkillMeta(skill),
  ].filter(Boolean).join(' · ')
}

export function getDigitDoorLevelMilestoneTitle(item: FanxiuDigitDoorLevelMilestone | null | undefined) {
  return item?.level ? `${item.level}级` : '等级节点'
}

export function getDigitDoorLevelMilestoneMeta(item: FanxiuDigitDoorLevelMilestone | null | undefined) {
  const attrs = item?.attrs ?? {}
  const attrText = Object.entries(attrs)
    .slice(0, 4)
    .map(([key, value]) => `${ATTR_LABELS[key] ?? key} ${value}`)
    .join(' / ')
  const skills = item?.default_skill?.length ? `技能 ${item.default_skill.join('/')}` : ''
  const enhances = item?.default_skill_enhance?.length ? `强化 ${item.default_skill_enhance.join('/')}` : ''
  return [attrText, skills, enhances].filter(Boolean).join(' · ')
}
