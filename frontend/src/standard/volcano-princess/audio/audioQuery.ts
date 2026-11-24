import type { VolcanoPrincessAudioCategory, VolcanoPrincessAudioSort } from '@/api/volcanoPrincess'
import type { BrowserQuery } from '@/router/resolveCompatibility'

export const categories: Record<VolcanoPrincessAudioCategory, string> = {
  music_or_ambience: '长音乐 / 环境', voice_or_effect: '语音 / 音效', short_clip: '短片段',
}
export const pageSizes = [20, 50, 100, 200] as const
const sortKeys = ['path_id', 'name', 'duration'] as const

function positiveInteger(value: unknown, fallback: number) {
  const number = typeof value === 'string' ? Number.parseInt(value, 10) : NaN
  return Number.isSafeInteger(number) && number > 0 ? number : fallback
}

export function readAudioQuery(query: BrowserQuery) {
  const category: VolcanoPrincessAudioCategory | '' = typeof query.category === 'string' && Object.prototype.hasOwnProperty.call(categories, query.category)
    ? query.category as VolcanoPrincessAudioCategory : ''
  const sort = sortKeys.find(value => value === query.sort) ?? 'path_id'
  return {
    q: typeof query.q === 'string' ? query.q : '', category, sort,
    order: query.order === 'desc' ? 'desc' as const : 'asc' as const,
    page: positiveInteger(query.page, 1), page_size: Math.min(200, positiveInteger(query.page_size, 50)),
    id: positiveInteger(query.id, 0),
  }
}

export const audioDefaults = { q: '', category: '', sort: 'path_id', order: 'asc', page: 1, page_size: 50, id: 0 } as const
export type AudioQuery = ReturnType<typeof readAudioQuery>
export type AudioSort = VolcanoPrincessAudioSort
