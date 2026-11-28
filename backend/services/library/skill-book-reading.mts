import type { JsonBodyProjection } from '../web/forward-python.mts'

export const skillBookReadingPath = '/api/skill-books/local/my-state'

type SkillBookReadingInputs = {
  book_id: string
  pagination_version: number
  page_format: string
  page_capacity_units: number
  anchor: {
    chapter_id: string
    character_count: number
    book_character_start: number
    character_offset: number
    chapter_revision: string
    updated_at: number | null
  } | null
}

export const skillBookReadingProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.skill-book-reading-snapshot+json',
  nativeHeader: 'X-CodeYun-Skill-Book-Reading',
  maxBytes: 64 * 1024,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const { book_id, pagination_version, page_format, page_capacity_units, anchor } = body as SkillBookReadingInputs
    const offset = anchor ? Math.min(anchor.character_count, Math.max(0, anchor.character_offset)) : 0
    let page = 1
    if (anchor && anchor.character_count > 0) {
      // Keep the anchor at the end of the chapter, but calculate the page from its last character.
      const position = Math.max(0, anchor.book_character_start + Math.min(anchor.character_count - 1, offset))
      page += Math.floor(position / Math.max(1, page_capacity_units))
    }
    return {
      book_id,
      chapter_id: anchor?.chapter_id ?? '',
      character_offset: offset,
      chapter_revision: anchor?.chapter_revision ?? '',
      current_page: page,
      pagination_version,
      page_format,
      updated_at: anchor?.updated_at ?? null,
    }
  },
}
