import type { FanxiuGongfaProgressionRow } from '@/api/fanxiu/gongfa'
import type {
  FanxiuLingjieCompactRow, FanxiuLingjieFeatureCard, FanxiuLingjieFeatureGroupLink,
  FanxiuLingjieFeatureSearchItem, FanxiuLingjieMainFeature, FanxiuLingjieRuntimeDamageFamily,
  FanxiuLingjieRuntimeSummary, FanxiuLingjieRuntimeTimelineSample,
} from '@/api/fanxiu/lingjie'
import { formatCountLabel, formatRawValue, splitFanxiuList, uniqueLabels } from './wikiPresentation'
import {
  buildProgressionDisplayGroups, buildProgressionViewGroups, getProgressionDisplayTitle, getProgressionTitleHint,
  type ProgressionDisplayGroup, type ProgressionViewGroup,
} from './wikiProgression'

export function getLingjieMeta(item: FanxiuLingjieFeatureSearchItem | FanxiuLingjieFeatureCard | null | undefined) {
  return [
    item?.quality == null || item.quality === '' ? '品质未知' : `品质 ${item.quality}`,
    formatCountLabel(item?.main_pin_count, '主词条'),
    formatCountLabel(item?.side_jie_group_count, '侧词条组'),
    formatCountLabel(item?.jie_count, '进阶'),
    formatCountLabel(item?.star_count, '升星'),
  ].filter(Boolean).join(' · ')
}

function getLingjieFeatureTypeName(feature: FanxiuLingjieMainFeature | null | undefined) {
  const type = String(feature?.feature_type ?? '')
  if (type === '1') return '主词条'
  if (type === '2') return '侧词条池'
  return type ? `类型 ${type}` : '词条'
}

export function getLingjieMainFeatureTitle(feature: FanxiuLingjieMainFeature, index: number) {
  return `${getLingjieFeatureTypeName(feature)} ${feature.id ?? index + 1}`
}

function getLingjieTargetLabel(link: FanxiuLingjieFeatureGroupLink | null | undefined) {
  const kinds = link?.target_kinds ?? []
  const labels = kinds.map(kind => {
    if (kind === 'main_pin') return '主词条'
    if (kind === 'side_jie') return '进阶侧词条'
    if (kind === 'side_pin') return '品阶侧词条'
    return kind
  })
  return labels.join(' / ')
}

export function getLingjieGroupMeta(link: FanxiuLingjieFeatureGroupLink | null | undefined) {
  return [
    link?.feature_group ? `Group ${link.feature_group}` : '',
    getLingjieTargetLabel(link),
    formatCountLabel(link?.main_pin_count, '主词条'),
    formatCountLabel(link?.side_jie_count, '进阶'),
    formatCountLabel(link?.side_pin_count, '品阶'),
  ].filter(Boolean).join(' · ')
}

function getLingjieRowMeta(row: FanxiuLingjieCompactRow) {
  return [
    row.pin ? `${row.pin}阶` : '',
    row.jie ? `${row.jie}重` : '',
    row.star ? `${row.star}星` : '',
    row.quality ? `品质 ${row.quality}` : '',
    row.featureGroup ? `Group ${row.featureGroup}` : '',
    row.feature ? `Feature ${row.feature}` : '',
    row.skill ? `Skill ${row.skill}` : '',
    row.cd ? `CD ${row.cd}` : '',
  ].filter(Boolean).join(' / ')
}

function getLingjieParamText(row: FanxiuLingjieCompactRow) {
  return formatRawValue(row.param)
}

function asLingjieProgressionRows(rows: FanxiuLingjieCompactRow[] | null | undefined) {
  return (rows ?? []).map(row => ({
    ...row,
    title: row.name || '',
    describe: row.describe || '',
  } as unknown as FanxiuGongfaProgressionRow))
}

export function buildLingjieProgressionViewGroups(rows: FanxiuLingjieCompactRow[] | undefined, renderText: (value: string) => string) {
  const displayGroups = buildProgressionDisplayGroups(asLingjieProgressionRows(rows), { allowStaticMerge: true })
  return buildProgressionViewGroups(displayGroups, renderText)
}

function getLingjieProgressionName(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  return String((group.first as unknown as FanxiuLingjieCompactRow).name || '').trim()
}

export function getLingjieProgressionDisplayTitle(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  const name = getLingjieProgressionName(group)
  const progressionTitle = getProgressionDisplayTitle(group)
  if (!name || name === progressionTitle) return progressionTitle || name
  return `${name} · ${progressionTitle}`
}

export function getLingjieProgressionTitleHint(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  return [
    getLingjieProgressionName(group),
    getProgressionTitleHint(group),
  ].filter(Boolean).join('；')
}

export function getLingjieProgressionMeta(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  const first = group.first as unknown as FanxiuLingjieCompactRow
  return [
    group.rows.length > 1 ? `${group.rows.length}条` : '',
    getLingjieRowMeta(first),
  ].filter(Boolean).join(' / ')
}

export function getLingjieProgressionParamText(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  const values = uniqueLabels(group.rows.map(row => getLingjieParamText(row as unknown as FanxiuLingjieCompactRow)).filter(Boolean))
  if (!values.length) return ''
  if (values.length === 1) return values[0]
  return `${values[0]} -> ${values[values.length - 1]}`
}

export function getLingjieProgressionSectionCount(groups: ProgressionViewGroup[], rows: FanxiuLingjieCompactRow[] | undefined) {
  const rowCount = rows?.length ?? 0
  if (!rowCount || groups.length === rowCount) return String(rowCount)
  return `${groups.length}组 / ${rowCount}条`
}

const LINGJIE_CAREER_LABELS: Record<string, string> = {
  jian: '剑',
  mo: '魔',
  sha: '煞',
  xian: '仙',
}

function formatLingjieRuntimeCareers(value: unknown) {
  const values = Array.isArray(value) ? value : splitFanxiuList(value, 8)
  return uniqueLabels(values.map(item => LINGJIE_CAREER_LABELS[String(item)] ?? item)).join(' / ')
}

function formatRuntimeMs(value: unknown) {
  const numberValue = Number(value)
  if (!Number.isFinite(numberValue)) return String(value || '')
  if (numberValue >= 1000) return `${Number((numberValue / 1000).toFixed(2))}s`
  return `${Math.round(numberValue)}ms`
}

function formatRuntimePercent(value: unknown) {
  const text = String(value ?? '').trim()
  if (!text) return ''
  return text.includes('%') ? text : `${text}%`
}

export function formatRuntimeMsList(value: unknown, limit = 8) {
  return splitFanxiuList(value, limit).map(formatRuntimeMs).filter(Boolean).join('、')
}

export function formatRuntimePercentList(value: unknown, hitCount: unknown) {
  const values = splitFanxiuList(value, 12).map(formatRuntimePercent).filter(Boolean)
  if (!values.length) return ''
  const uniqueValues = uniqueLabels(values)
  const count = Number(hitCount)
  if (uniqueValues.length === 1 && Number.isFinite(count) && count > 1) {
    return `${uniqueValues[0]} × ${count}`
  }
  return values.join('、')
}

export function getRuntimeTimelineBadges(value: unknown) {
  return splitFanxiuList(value, 6).map((item) => {
    const parts = item.split(':')
    if (parts.length >= 3) {
      const career = LINGJIE_CAREER_LABELS[parts[0]] ?? parts[0]
      return `${career} · ${parts.slice(2).join(':')}`
    }
    return item
  })
}

function getRuntimeListCount(value: unknown) {
  return splitFanxiuList(value, 999).length
}

export function getRuntimeSummaryStats(summary: FanxiuLingjieRuntimeSummary | null | undefined) {
  if (!summary) return []
  return [
    formatCountLabel(summary.projected_skill_count, '投影技能'),
    formatCountLabel(summary.profile_count, '职业画像'),
    formatCountLabel(summary.timeline_count, 'Timeline'),
    summary.careers?.length ? `职业 ${formatLingjieRuntimeCareers(summary.careers)}` : '',
  ].filter(Boolean)
}

export function getRuntimeFamilyTitle(family: FanxiuLingjieRuntimeDamageFamily, index: number) {
  const hitCount = Number(family.hit_count)
  const total = formatRuntimePercent(family.total_hurt_percent)
  if (Number.isFinite(hitCount) && hitCount > 0) {
    return `${hitCount}段伤害${total ? ` · 总${total}` : ''}`
  }
  return `伤害模式 ${index + 1}`
}

export function getRuntimeFamilyMeta(family: FanxiuLingjieRuntimeDamageFamily) {
  return [
    formatLingjieRuntimeCareers(family.careers),
    formatCountLabel(family.hit_count, '命中'),
    family.target_max ? `目标 ${family.target_max}` : '',
  ].filter(Boolean).join(' · ')
}

export function getRuntimeFamilyBadges(family: FanxiuLingjieRuntimeDamageFamily) {
  return [
    family.skill_count ? `技能 ${family.skill_count}` : '',
    family.timeline_count ? `Timeline ${family.timeline_count}` : '',
    family.first_hit_ms && family.last_hit_ms ? `时段 ${formatRuntimeMs(family.first_hit_ms)}-${formatRuntimeMs(family.last_hit_ms)}` : '',
    family.cd_times ? `CD ${family.cd_times}` : '',
  ].filter(Boolean)
}

export function getRuntimeTimelineTitle(timeline: FanxiuLingjieRuntimeTimelineSample, index: number) {
  return String(timeline.q_desc || timeline.timeline_id || `Timeline ${index + 1}`)
}

export function getRuntimeTimelineMeta(timeline: FanxiuLingjieRuntimeTimelineSample) {
  return [
    timeline.timeline_id ? `ID ${timeline.timeline_id}` : '',
    formatLingjieRuntimeCareers(timeline.careers),
    timeline.q_track_time ? `时长 ${formatRuntimeMs(timeline.q_track_time)}` : '',
    formatCountLabel(timeline.hurt_event_count, '伤害帧'),
    formatCountLabel(getRuntimeListCount(timeline.effect_resources), '特效'),
    formatCountLabel(getRuntimeListCount(timeline.sound_ids), '音效'),
  ].filter(Boolean).join(' · ')
}
