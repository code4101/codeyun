import { readFileSync } from 'node:fs'

interface OpenScoreRecord {
  id: string
  part_names: string[]
  part_roles: string[]
  [field: string]: unknown
}

/** Keep the parser's part names and roles out of the public catalog projection. */
export function readOpenScoreCatalog() {
  const source = new URL('../../core/freebill/open_score_catalog.json', import.meta.url)
  const records: OpenScoreRecord[] = JSON.parse(readFileSync(source, 'utf8'))
  return {
    works: records.map(({ part_names, part_roles: _part_roles, ...summary }) => ({
      ...summary, part_count: part_names.length,
    })),
  }
}
