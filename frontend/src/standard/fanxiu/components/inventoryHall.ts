import type { FanxiuInventoryItem, FanxiuInventoryType } from '@/api/fanxiu/inventory'
import type { NoteNode } from '@/api/noteRepository'

export const INVENTORY_TYPES: readonly FanxiuInventoryType[] = ['', '攻击', '防御', '灵力', '辅助']

const qualityLabels = [
  '珍品', '绝品',
  '仙品一星', '仙品二星', '仙品三星', '仙品四星', '仙品五星', '仙品六星',
  '神品一星', '神品二星', '神品三星', '神品四星', '神品五星', '神品六星',
  '神品七星', '神品八星', '神品九星', '神品十星',
] as const
const ordinalDigits = '一二三四五六七八九十'

export type InventorySnapshot<Key extends string> = Record<Key, FanxiuInventoryItem[]>
export type InventorySection<Key extends string> = { key: Key; title: string }

export function inventoryDate(date = new Date()) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0'),
  ].join('-')
}

export function normalizeInventoryDate(value: string | null | undefined) {
  const date = String(value || '').trim()
  return /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : inventoryDate()
}

export function qualityLabel(quality: number | null) {
  return quality === null ? '' : qualityLabels[quality] ?? ''
}

export function parseInventoryQuality(value: string) {
  const text = value.replace(/\s+/g, '')
  if (!text) return null
  if (text === '珍' || text === '珍品') return 0
  if (text === '绝' || text === '绝品') return 1
  if (text === '仙' || text === '仙品') return 2
  if (text === '神' || text === '神品') return 8

  const match = /^([仙神])品?(10|[一二三四五六七八九十1-9])星?$/.exec(text)
  if (!match) return undefined
  const star = Number(match[2]) || ordinalDigits.indexOf(match[2]) + 1
  return match[1] === '仙' && star <= 6 ? star + 1 : star + 7
}

export function adjustInventoryQuality(quality: number | null, delta: 1 | -1) {
  const next = (quality ?? -1) + delta
  return next < 0 ? null : Math.min(next, qualityLabels.length - 1)
}

export function shenlianLabel(value: number) {
  const rank = Math.floor(value / 8)
  const remainder = value % 8
  return `${rank ? `${rank}阶` : ''}${remainder ? `${remainder}/8` : ''}`
}

function optionalInteger(value: unknown) {
  if (value == null || String(value).trim() === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? Math.round(number) : null
}

export function normalizeInventoryItem(item: Partial<FanxiuInventoryItem> | null, idPrefix: string): FanxiuInventoryItem {
  const quality = optionalInteger(item?.quality)
  const type = String(item?.type || '').trim() as FanxiuInventoryType
  return {
    id: String(item?.id || (globalThis.crypto?.randomUUID?.() ?? `${idPrefix}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`)),
    name: String(item?.name || ''),
    category: String(item?.category || '').trim(),
    rank: Number.isFinite(Number(item?.rank)) ? Number(item?.rank) : 0,
    shenlian: Math.max(optionalInteger(item?.shenlian) ?? 0, 0),
    type: INVENTORY_TYPES.includes(type) ? type : '',
    quality: quality === null ? null : Math.min(Math.max(quality, 0), qualityLabels.length - 1),
    main_use: String(item?.main_use || ''),
    acquisition: String(item?.acquisition || ''),
    date: normalizeInventoryDate(item?.date),
    note_id: item?.note_id ? String(item.note_id) : null,
  }
}

export function sortInventoryRows(items: FanxiuInventoryItem[]) {
  return [...items].sort((left, right) => right.date.localeCompare(left.date) || left.id.localeCompare(right.id))
}

export function normalizeInventorySnapshot<Key extends string>(
  snapshot: Partial<InventorySnapshot<Key>> | null, sections: readonly InventorySection<Key>[], idPrefix: string,
): InventorySnapshot<Key> {
  return Object.fromEntries(sections.map(({ key }) => [
    key, sortInventoryRows((Array.isArray(snapshot?.[key]) ? snapshot[key] : []).map(item => normalizeInventoryItem(item, idPrefix))),
  ])) as InventorySnapshot<Key>
}

export function inventoryNoteFields(item: FanxiuInventoryItem) {
  return { title: item.name, weight: item.rank, start_at: new Date(`${item.date}T00:00:00`).getTime() }
}

export function syncInventoryNote(note: NoteNode, item: FanxiuInventoryItem): NoteNode {
  return { ...note, ...inventoryNoteFields(item) }
}
