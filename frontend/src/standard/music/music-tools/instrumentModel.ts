import type { MusicInstrumentRecord } from '@/api/musicTools'

interface InstrumentCellGroup {
  key: string
  title: string
  count: number
  instruments: MusicInstrumentRecord[]
}

interface InstrumentPivotRow {
  role: string
  count: number
  cells: Record<string, InstrumentCellGroup[]>
}

export type InstrumentColumnMode = 'modern' | 'bayin'

const INSTRUMENT_SOURCE_LABELS: Record<string, string> = {
  hornbostel_sachs: '乐器分类',
  mimo_translations: '多语言译名',
  musescore: 'MuseScore 谱表',
  musicbrainz: 'MusicBrainz 资料',
  general_midi: '通用 MIDI',
}

const INSTRUMENT_ROLE_LABELS: Record<string, string> = {
  melody: '旋律',
  harmony: '和声',
  rhythm: '节奏',
  bass: '低音',
  texture: '织体',
  unknown: '未知',
}

const HS_TOP_CLASS_LABELS: Record<string, string> = {
  idiophones: '体鸣',
  membranophones: '膜鸣',
  chordophones: '弦鸣',
  aerophones: '气鸣',
  electrophones: '电鸣',
}

const BAYIN_KEYWORDS: Record<string, string[]> = {
  金: ['钟', '铃', '钹', '镲', '锣', '铙', '铜', '金属', '钢片', 'bell', 'gong', 'cymbal', 'triangle', 'metallophone', 'steel', 'bronze'],
  石: ['磬', '石', '钟乳石', 'stone', 'lithophone'],
  土: ['埙', '缶', '陶', '瓦', '土', 'clay', 'ocarina'],
  革: ['鼓', '鼗', 'drum', 'timpani', 'tambourine', 'bongo', 'conga', 'djembe', 'tabla', 'bodhran'],
  丝: ['琴', '瑟', '筝', '琵琶', '阮', '胡', '弦', 'harp', 'zither', 'lute', 'violin', 'viola', 'cello', 'bass', 'guitar', 'banjo', 'mandolin', 'fiddle', 'string'],
  木: ['木鱼', '木琴', '梆', '柝', '板', '拍板', '木', 'woodblock', 'xylophone', 'claves', 'castanet', 'slit drum'],
  匏: ['笙', '竽', '葫芦丝', '匏', 'sheng', 'hulusi', 'gourd'],
  竹: ['笛', '箫', '篪', '管子', '竹', 'bamboo', 'flute', 'recorder', 'pipe'],
}

const BAYIN_GROUP_LABELS: Record<string, string> = {
  木管: '竹',
  管乐: '竹',
  簧管: '竹',
  自由簧: '匏',
  铜管: '金',
  弓弦: '丝',
  拨弦: '丝',
  弦乐: '丝',
  吉他: '丝',
  贝斯: '丝',
  合奏: '丝',
  钢琴: '丝',
  有音高打击乐: '木',
  无音高打击乐: '革',
  打击乐: '革',
  民族乐器: '未归类',
  合成器: '未归类',
  合成器主奏: '未归类',
  合成器铺底: '未归类',
  合成器效果: '未归类',
  音效: '未归类',
  人声: '未归类',
  键盘: '未归类',
}

const GM_FAMILY_LABELS: Record<string, string> = {
  Piano: '钢琴',
  'Chromatic Percussion': '有音高打击乐',
  Organ: '风琴',
  Guitar: '吉他',
  Bass: '贝斯',
  Strings: '弦乐',
  Ensemble: '合奏',
  Brass: '铜管',
  Reed: '簧管',
  Pipe: '管乐',
  'Synth Lead': '合成器主奏',
  'Synth Pad': '合成器铺底',
  'Synth Effects': '合成器效果',
  Ethnic: '民族乐器',
  Percussive: '打击乐',
  'Sound Effects': '音效',
}

const MUSESCORE_GROUP_LABELS: Record<string, string> = {
  Woodwinds: '木管',
  Brass: '铜管',
  'Strings - Bowed': '弓弦',
  'Strings - Plucked': '拨弦',
  'Percussion - Pitched': '有音高打击乐',
  'Percussion - Unpitched': '无音高打击乐',
  Keyboards: '键盘',
  'Free Reed': '自由簧',
  Voices: '人声',
  Synthesizers: '合成器',
}

export const DEFAULT_COLLAPSED_INSTRUMENT_ROLES = ['旋律', '低音', '节奏', '和声', '织体', '未知']
const uniqueStrings = (items: Array<string | number | null | undefined>) =>
  Array.from(new Set(items.map((item) => String(item || '').trim()).filter(Boolean)))

export const compactList = (items: Array<string | number | null | undefined>, limit = 3) => {
  const values = uniqueStrings(items)
  if (values.length <= limit) {
    return values.join(' / ')
  }
  return `${values.slice(0, limit).join(' / ')} +${values.length - limit}`
}

export const translateInstrumentSource = (source: string) => INSTRUMENT_SOURCE_LABELS[source] || source

export const translateInstrumentRole = (role: string) => INSTRUMENT_ROLE_LABELS[role] || role

export const chineseInstrumentName = (row: MusicInstrumentRecord) => compactList(row.zh_names?.length ? row.zh_names : [row.name], 4)

const chineseTopClass = (value: string) => {
  const text = String(value || '').trim()
  if (!text) return ''
  const parts = text.split('/').map((part) => part.trim()).filter(Boolean)
  const chinesePart = parts.find((part) => /[\u4e00-\u9fa5]/.test(part))
  if (chinesePart) return chinesePart
  return HS_TOP_CLASS_LABELS[text.toLowerCase()] || text
}

const instrumentRoleLabels = (item: MusicInstrumentRecord) =>
  uniqueStrings((item.derived_roles?.length ? item.derived_roles : ['unknown']).map(translateInstrumentRole))

const instrumentTopClassLabels = (item: MusicInstrumentRecord) => {
  const labels = uniqueStrings((item.hs_top_classes || []).map(chineseTopClass))
  return labels.length ? labels : ['未分类']
}

const instrumentBayinLabels = (item: MusicInstrumentRecord) => {
  const modernGroups = uniqueStrings([
    ...(item.musescore || []).map((entry) => MUSESCORE_GROUP_LABELS[entry.group] || entry.group),
    ...(item.general_midi || []).map((entry) => GM_FAMILY_LABELS[entry.family] || entry.family),
    item.playback.gm_family ? GM_FAMILY_LABELS[item.playback.gm_family] || item.playback.gm_family : '',
  ])
  const text = [
    item.name,
    ...item.zh_names,
    ...item.aliases,
    ...item.hs_top_classes,
    ...(item.hornbostel_sachs || []).map((entry) => entry.label),
    ...modernGroups,
  ].join(' ').toLowerCase()
  for (const [label, keywords] of Object.entries(BAYIN_KEYWORDS)) {
    if (keywords.some((keyword) => text.includes(keyword.toLowerCase()))) {
      return [label]
    }
  }
  const groupLabels = uniqueStrings(modernGroups.map((group) => BAYIN_GROUP_LABELS[group]).filter((label) => label && label !== '未归类'))
  if (groupLabels.length) return groupLabels
  const topClasses = instrumentTopClassLabels(item)
  if (topClasses.includes('弦鸣')) return ['丝']
  if (topClasses.includes('膜鸣')) return ['革']
  if (topClasses.includes('气鸣')) return ['竹']
  if (topClasses.includes('体鸣')) return ['木']
  return ['未归类']
}

const instrumentColumnLabels = (item: MusicInstrumentRecord, mode: InstrumentColumnMode) =>
  mode === 'bayin' ? instrumentBayinLabels(item) : instrumentTopClassLabels(item)

export const roleSummary = (item: MusicInstrumentRecord) => compactList(instrumentRoleLabels(item), 6)

export const topClassSummary = (item: MusicInstrumentRecord) => compactList(instrumentTopClassLabels(item), 6)

export const bayinSummary = (item: MusicInstrumentRecord) => compactList(instrumentBayinLabels(item), 4)

export const hornbostelSummary = (item: MusicInstrumentRecord) =>
  compactList(item.hornbostel_sachs.map((entry) => `${entry.code} ${entry.label}`), 4)

export const musescoreSummary = (item: MusicInstrumentRecord) =>
  compactList(
    item.musescore.map((entry) => {
      const group = MUSESCORE_GROUP_LABELS[entry.group] || entry.group
      return entry.staves ? `${group} / ${entry.staves}` : group
    }),
    5,
  )

export const gmSummary = (item: MusicInstrumentRecord) =>
  compactList(
    item.general_midi.map((entry) => `${entry.program} ${GM_FAMILY_LABELS[entry.family] || entry.family}`),
    5,
  )

export const sourceSummary = (item: MusicInstrumentRecord) => compactList(item.sources.map(translateInstrumentSource), 5)

export function filterInstruments(records: MusicInstrumentRecord[], search: string, source: string, role: string) {
  const query = search.trim().toLowerCase()
  return records.filter((item) => {
    if (source && !item.sources.includes(source)) {
      return false
    }
    if (role && !item.derived_roles.includes(role)) {
      return false
    }
    if (!query) {
      return true
    }
    const haystack = [
      item.name,
      ...item.zh_names,
      ...item.aliases,
      ...item.hs_top_classes,
      ...instrumentBayinLabels(item),
      ...item.derived_roles,
      ...(item.hornbostel_sachs || []).map((entry) => `${entry.code} ${entry.label}`),
    ].join(' ').toLowerCase()
    return haystack.includes(query)
  })
}

const roleOrder = ['旋律', '低音', '节奏', '和声', '织体', '未知']
const topClassOrder = ['弦鸣', '气鸣', '体鸣', '膜鸣', '电鸣', '未分类']
const bayinOrder = ['金', '石', '土', '革', '丝', '木', '匏', '竹', '未归类']
const cellGroupOrder = [
  '键盘',
  '弓弦',
  '拨弦',
  '木管',
  '铜管',
  '自由簧',
  '有音高打击乐',
  '无音高打击乐',
  '打击乐',
  '民族乐器',
  '合成器',
  '人声',
  '音效',
  '其他资料',
]
const sortByOrder = (values: string[], order: string[]) =>
  [...values].sort((a, b) => {
    const aIndex = order.indexOf(a)
    const bIndex = order.indexOf(b)
    if (aIndex !== -1 || bIndex !== -1) {
      return (aIndex === -1 ? 999 : aIndex) - (bIndex === -1 ? 999 : bIndex)
    }
    return a.localeCompare(b, 'zh-Hans-CN')
  })
const primaryInstrumentCellGroup = (instrument: MusicInstrumentRecord) => {
  const musescoreGroups = uniqueStrings(
    instrument.musescore.map((entry) => MUSESCORE_GROUP_LABELS[entry.group] || entry.group),
  )
  if (musescoreGroups.length) return musescoreGroups[0]
  const playbackFamily = instrument.playback.gm_family
    ? GM_FAMILY_LABELS[instrument.playback.gm_family] || instrument.playback.gm_family
    : ''
  if (playbackFamily) return playbackFamily
  const gmFamilies = uniqueStrings(instrument.general_midi.map((entry) => GM_FAMILY_LABELS[entry.family] || entry.family))
  if (gmFamilies.length) return gmFamilies[0]
  return '其他资料'
}

const makeInstrumentCellGroupKey = (role: string, topClass: string, group: string) => `${role}::${topClass}::${group}`

const buildInstrumentCellGroups = (
  role: string,
  topClass: string,
  instruments: MusicInstrumentRecord[],
): InstrumentCellGroup[] => {
  const groups = new Map<string, MusicInstrumentRecord[]>()
  for (const instrument of instruments) {
    const group = primaryInstrumentCellGroup(instrument)
    const members = groups.get(group)
    if (members) members.push(instrument)
    else groups.set(group, [instrument])
  }
  return sortByOrder(Array.from(groups.keys()), cellGroupOrder).map((group) => {
    const groupInstruments = [...(groups.get(group) || [])].sort((a, b) =>
      chineseInstrumentName(a).localeCompare(chineseInstrumentName(b), 'zh-Hans-CN'),
    )
    return {
      key: makeInstrumentCellGroupKey(role, topClass, group),
      title: group,
      count: groupInstruments.length,
      instruments: groupInstruments,
    }
  })
}

export function buildInstrumentPivot(records: MusicInstrumentRecord[], mode: InstrumentColumnMode) {
  const rawRows = new Map<string, { count: number; cells: Record<string, MusicInstrumentRecord[]> }>()
  const visibleColumns = new Set<string>()
  for (const instrument of records) {
    const labels = instrumentColumnLabels(instrument, mode)
    for (const label of labels) visibleColumns.add(label)
    for (const role of instrumentRoleLabels(instrument)) {
      let row = rawRows.get(role)
      if (!row) {
        row = { count: 0, cells: {} }
        rawRows.set(role, row)
      }
      row.count += 1
      for (const label of labels) (row.cells[label] ??= []).push(instrument)
    }
  }
  const columns = sortByOrder([...visibleColumns], mode === 'bayin' ? bayinOrder : topClassOrder)
  const rows: InstrumentPivotRow[] = sortByOrder([...rawRows.keys()], roleOrder).map(role => {
    const { count, cells } = rawRows.get(role)!
    return {
      role,
      count,
      cells: Object.fromEntries(Object.entries(cells).map(([label, instruments]) =>
        [label, buildInstrumentCellGroups(role, label, instruments)])),
    }
  })
  return { columns, rows }
}

export const instrumentDescription = (row: MusicInstrumentRecord) => {
  const description = row.musicbrainz?.description || row.musicbrainz?.comment || ''
  if (description) {
    return description
  }
  const parts = [
    topClassSummary(row) ? `发声方式：${topClassSummary(row)}` : '',
    roleSummary(row) ? `常见用途：${roleSummary(row)}` : '',
    musescoreSummary(row) ? `记谱归类：${musescoreSummary(row)}` : '',
  ].filter(Boolean)
  return parts.length ? parts.join('；') : '暂无更详细说明。'
}

