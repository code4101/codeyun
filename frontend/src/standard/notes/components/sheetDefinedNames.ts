import type { NoteSheetDefinedNameItem } from '@/api/noteSheets'

export type DefinedNameScopeKey = 'workbook' | `worksheet:${number}`
export type DefinedNameDraftRow = {
  key: string
  scopeKey: DefinedNameScopeKey
  name: string
  formula: string
  comment: string
}

const namePattern = /^[\p{L}_][\p{L}\p{N}_.]*$/u
const a1Reference = /^\$?[A-Za-z]{1,3}\$?\d+$/
const r1c1Reference = /^[Rr]\d*[Cc]\d+$/

export function isDefinedNameValid(name: string) {
  return namePattern.test(name) && !a1Reference.test(name) && !r1c1Reference.test(name)
}

export function getDefinedNameWorksheetScopeKey(sheetId: number): DefinedNameScopeKey {
  return `worksheet:${sheetId}`
}

export function validateDefinedNameDraftRows(
  rows: readonly DefinedNameDraftRow[],
  worksheetIds: readonly number[],
  normalizeFormula: (value: string) => string,
) {
  const scopedNames = new Map<DefinedNameScopeKey, Set<string>>()
  const workbookNames: NoteSheetDefinedNameItem[] = []
  const worksheetNamesBySheetId = new Map(worksheetIds.map(id => [id, [] as NoteSheetDefinedNameItem[]]))
  for (const row of rows) {
    const name = row.name.trim()
    const formula = normalizeFormula(row.formula)
    const comment = row.comment.trim()
    if (!name && !formula && !comment) continue

    const workbook = row.scopeKey === 'workbook'
    const worksheetId = Number(row.scopeKey.slice('worksheet:'.length))
    const names = workbook ? workbookNames : worksheetNamesBySheetId.get(worksheetId)
    if (!names || (!workbook && row.scopeKey !== getDefinedNameWorksheetScopeKey(worksheetId))) {
      return { error: '请选择具体的工作表作用域' }
    }
    if (!name) return { error: '名称不能为空' }
    if (!isDefinedNameValid(name)) return { error: `名称不合法：${name}` }
    if (!formula) return { error: `公式不能为空：${name}` }

    const key = name.toLowerCase()
    const namesInScope = scopedNames.get(row.scopeKey) ?? new Set<string>()
    if (namesInScope.has(key)) return { error: `同一作用域内名称重复：${name}` }
    namesInScope.add(key)
    scopedNames.set(row.scopeKey, namesInScope)
    names.push({ name, formula, comment, scope: workbook ? 'workbook' : 'worksheet' })
  }
  return { workbookNames, worksheetNamesBySheetId }
}
