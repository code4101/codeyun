// 前端直接生成 xlsx 下载：表格、列表类页面的「下载 xlsx」都走这里，不必为导出另写后端接口。
// 需要以模板原件为底、保留样式的导出（如 Coding RL 登记表）仍走后端接口。

export type XlsxCell = string | number | boolean | null | undefined

/** 按列名顺序把行写成单表 xlsx 并下载；colWidths 为 {列名: px}，换算成 Excel 列宽。 */
export async function downloadXlsx(
  fileName: string,
  columns: string[],
  rows: Record<string, XlsxCell>[] | XlsxCell[][],
  options: { sheetName?: string; colWidths?: Record<string, number> } = {},
) {
  const XLSX = await import('xlsx')
  const body = rows.map(row => (Array.isArray(row) ? row : columns.map(c => row[c])).map(v => v ?? ''))
  const sheet = XLSX.utils.aoa_to_sheet([columns, ...body])
  if (options.colWidths) sheet['!cols'] = columns.map(c => ({ wpx: options.colWidths![c] ?? 100 }))
  sheet['!autofilter'] = { ref: sheet['!ref'] ?? 'A1' }
  const book = XLSX.utils.book_new()
  // 表名不能超过 31 字，也不能含 \ / ? * [ ] :
  XLSX.utils.book_append_sheet(book, sheet, (options.sheetName ?? 'Sheet1').replace(/[\\/?*[\]:]/g, ' ').slice(0, 31))
  XLSX.writeFile(book, fileName.endsWith('.xlsx') ? fileName : `${fileName}.xlsx`)
}
