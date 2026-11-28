import type { BinaryBodyProjection } from '../web/forward-python.mts'

export const jobExportPath = '/api/job-intel/jobs/export.csv'

type ExportSnapshot = {
  columns: string[]
  // Numeric cells use their existing Python representation, including large integers and decimal zeroes.
  rows: (string | [string])[][]
  total: number
  max_rows: number
}

function csvLine(cells: string[]): string {
  return cells.map(cell => /[",\r\n]/.test(cell) ? `"${cell.replaceAll('"', '""')}"` : cell).join(',')
}

function safeText(cell: string): string {
  return /^[=+@\t\r\n-]/.test(cell) ? `'${cell}` : cell
}

export const jobExportProjection: BinaryBodyProjection = {
  mediaType: 'application/vnd.codeyun.job-export-snapshot+json',
  outputMediaType: 'text/csv; charset=utf-8',
  nativeHeader: 'X-CodeYun-Job-Export',
  loopbackOnly: true,
  preserveCacheControl: true,
  maxBytes: 8 * 1024 * 1024,
  transform(input) {
    const { columns, rows, total, max_rows } = input as ExportSnapshot
    const csv = [csvLine(columns)]
    for (const row of rows) csv.push(csvLine(row.map(cell => typeof cell === 'string' ? safeText(cell) : cell[0])))
    if (total > rows.length) {
      csv.push(csvLine([`# 已截断：共 ${total} 条，仅导出前 ${rows.length} 条（上限 ${max_rows}）；请缩小筛选条件后再导出`]))
    }
    return Buffer.from(`\uFEFF${csv.join('\r\n')}\r\n`)
  },
}
