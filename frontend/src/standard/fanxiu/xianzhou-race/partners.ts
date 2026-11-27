import type { NoteNode } from '@/api/noteRepository'
import {
  deriveLegacySemanticsFromTaxonomy,
  NOTE_CATEGORY_DEFAULT,
  NOTE_FORM_MEMO,
  NOTE_KIND_FANXIU_CHAR,
  NOTE_WEIGHT_MODE_LINEAR,
} from '@/features/notes/noteSemantics'
import type { readPartnerSkills } from './partnerSkills'

const partnerDefinitions = [
  { name: '凌玉灵', tier: 1, functionText: '冲锋加速，仙品后可减队友冷却' },
  { name: '大衍神君', tier: 1, functionText: '强化冲刺/瞬移效果，潜行免疫负面' },
  { name: '黑凤王', tier: 1, functionText: '加速/冲刺触发永久叠速，偏后期成长' },
  { name: '黛儿', tier: 1, functionText: '稳定冲刺并短时加速，仙品可减冷却' },
  { name: '南宫婉', tier: 2, functionText: '稳定瞬移，仙品附带后方减速' },
  { name: '向之礼', tier: 2, functionText: '开局基础速度高，随时间逐步衰减' },
  { name: '冰凤仙子', tier: 2, functionText: '中点前后两段基础速度提升' },
  { name: '银月', tier: 2, functionText: '每15秒永久叠基础速度，偏长线成长' },
  { name: '甲天木', tier: 2, functionText: '有负面则净化瞬移，无负面则短时加速' },
  { name: '元刹', tier: 2, functionText: '范围内船只越多，基础速度加成越高' },
  { name: '天元圣皇', tier: 2, functionText: '冲刺超车后追加冲刺，追赶上限高' },
  { name: '冰魄仙子', tier: 2, functionText: '随机瞬移/加速/冲刺，多效果组合收益' },
] as const

export type Partner = (typeof partnerDefinitions)[number]
export type PartnerName = Partner['name']
export type PartnerCounts = Record<PartnerName, number>
export type PartnerNotes = Partial<Record<PartnerName, NoteNode>>
export type PartnerRow = Partner & {
  count: number
  note?: NoteNode
  skillName: string
  currentSkillText: string
}

export const countsStorageKey = 'fanxiu_xianzhou_marathon_partner_counts'

function normalizeCount(value: unknown): number {
  const numeric = Number(value ?? 0)
  return Number.isFinite(numeric) ? Math.max(0, Math.round(numeric)) : 0
}

export function readPartnerCounts(fallback?: PartnerCounts): PartnerCounts {
  try {
    const stored = localStorage.getItem(countsStorageKey)
    if (!stored && fallback) return fallback
    const parsed = JSON.parse(stored || '{}')
    const data = parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
    return Object.fromEntries(partnerDefinitions.map(({ name }) => [name, normalizeCount(data[name])])) as PartnerCounts
  } catch {
    return fallback ?? Object.fromEntries(partnerDefinitions.map(({ name }) => [name, 0])) as PartnerCounts
  }
}

export function sortedPartners(counts: PartnerCounts): Partner[] {
  return [...partnerDefinitions].sort((left, right) =>
    left.tier - right.tier || counts[right.name] - counts[left.name],
  )
}

const stageQualities = ['绝品', '仙品', '神品']

export function partnerStageLabel(count: number) {
  if (!count) return '未拥有'
  const ownedIndex = count - 1
  const stageIndex = Math.floor(ownedIndex / 6)
  const star = ownedIndex % 6
  const quality = stageQualities[Math.min(stageIndex, stageQualities.length - 1)]
  const overflow = stageIndex >= stageQualities.length ? `+${(stageIndex - stageQualities.length + 1) * 6}张` : ''
  return `${quality}${star}星${overflow}`
}

export function buildPartnerRow(partner: Partner, count: number, skills?: ReturnType<typeof readPartnerSkills>, note?: NoteNode): PartnerRow {
  const stageIndex = count - 1
  const skill = skills?.stages.slice().reverse().find(stage => stage.stageIndex <= stageIndex)
  return {
    ...partner, count, note,
    skillName: skills?.name || '-',
    currentSkillText: count ? skill?.text || partner.functionText : '未拥有',
  }
}

const taxonomy = deriveLegacySemanticsFromTaxonomy(
  [{ key: NOTE_CATEGORY_DEFAULT, weight: 100 }], NOTE_CATEGORY_DEFAULT, NOTE_FORM_MEMO, NOTE_KIND_FANXIU_CHAR,
)

/** All normal and keepalive writes retain the character note's fixed taxonomy and title. */
export function characterNotePayload(name: PartnerName, source: Partial<NoteNode>) {
  return {
    ...source,
    title: name,
    note_categories: taxonomy.note_categories,
    primary_category: taxonomy.primary_category,
    note_form: taxonomy.note_form,
    note_scene: taxonomy.note_scene,
    note_types: taxonomy.note_types,
    node_type: taxonomy.node_type,
    note_kind: taxonomy.note_kind,
    weight_mode: NOTE_WEIGHT_MODE_LINEAR,
  }
}
