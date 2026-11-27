import type { FanxiuGongfaLinkedItem, FanxiuGongfaProgressionRow, FanxiuGongfaProgressionSection } from '@/api/fanxiu/gongfa'
import { escapeFanxiuHtml as escapeHtml } from '../resourceRenderer'
import { ATTR_LABELS, splitFanxiuList, uniqueLabels } from './wikiPresentation'

// Shared grouping and formula display for the power and Lingjie catalogs.
type ProgressionAttrEntry = {
  key: string;
  label: string;
  value: string;
}

type ProgressionDimensionKey = 'jie' | 'pin' | 'star' | 'grade'

type ProgressionVariableEntry = {
  key: ProgressionDimensionKey;
  symbol: string;
  label: string;
  range: string;
}

type ProgressionFazeTip = {
  code?: string;
  reason?: string;
  text?: string;
}

type ProgressionFazeSummary = {
  title: string;
  meta: string;
  tips: ProgressionFazeTip[];
}

export type ProgressionInheritedBadge = {
  key: string;
  label: string;
  title: string;
  html?: string;
}

type ProgressionStepVariable = {
  symbol: string;
  value: number;
  title: string;
  unit?: string;
  kind?: 'stage' | 'block';
}

type ProgressionParagraphStepPlan = {
  replacement?: string;
  hidden?: boolean;
  badgeLabel?: string;
  badgeTitle?: string;
  stepVariable?: ProgressionStepVariable;
}

type ProgressionStepOccurrence = {
  groupIndex: number;
  paragraphIndex: number;
  part: string;
  tokens: ReturnType<typeof getNumericTokens>;
  bounds: ProgressionGroupStageBounds;
}

type ProgressionStepRunPlan = {
  run: ProgressionStepOccurrence[];
  variableValues: number[];
  varyingIndexes: number[];
  variableSymbol: string;
  variableUnit: string;
  variableKind: ProgressionStepVariable['kind'];
}

export type ProgressionDisplayGroup = {
  key: string;
  rows: FanxiuGongfaProgressionRow[];
  first: FanxiuGongfaProgressionRow;
  startIndex: number;
  merged: boolean;
  title: string;
  meta: string;
  variables: ProgressionVariableEntry[];
  attrEntries: ProgressionAttrEntry[];
  text: string;
  richText: string;
  fazeSummary: ProgressionFazeSummary | null;
}

export type ProgressionViewGroup = ProgressionDisplayGroup & {
  inheritedBadges: ProgressionInheritedBadge[];
  stepVariables: ProgressionStepVariable[];
  displayAttrEntries: ProgressionAttrEntry[];
  displayText: string;
  displayRichText: string;
  displayFazeSummary: ProgressionFazeSummary | null;
}

type ProgressionBuildOptions = {
  allowStaticMerge?: boolean;
  consumeSignature?: (row: FanxiuGongfaProgressionRow) => string;
}

const PROGRESSION_VARIABLES: Record<ProgressionDimensionKey, { symbol: string; label: string; unit: string }> = {
  jie: { symbol: 'x', label: '重数', unit: '重' },
  pin: { symbol: 'y', label: '阶数', unit: '阶' },
  star: { symbol: 'z', label: '星级', unit: '星' },
  grade: { symbol: 'n', label: '等级', unit: '级' },
}

const PROGRESSION_STAGE_ORDER: ProgressionDimensionKey[] = ['jie', 'star', 'grade', 'pin']

function stripFanxiuRichTags(value: string) {
  return String(value || '')
    .replace(/<color=#[0-9a-fA-F]{3,8}>/gi, '')
    .replace(/<\/color>/gi, '')
    .replace(/<size=[0-9]{1,3}>/gi, '')
    .replace(/<\/size>/gi, '')
    .trim()
}

function getSectionTitleKey(value: string) {
  return stripFanxiuRichTags(value).replace(/\s+/g, '')
}

function isProgressionSectionTitleLine(value: string, fallbackTitleKeys: Set<string>) {
  const text = stripFanxiuRichTags(value)
  if (!text) return false
  const key = getSectionTitleKey(text)
  if (fallbackTitleKeys.has(key)) return true
  return /^[一二三四五六七八九十百千万0-9]+[阶重星级]效果[:：]/.test(text)
    || /^【[^】]{1,30}】$/.test(text)
}

function trimTrailingBlankSectionLines(section: FanxiuGongfaProgressionSection) {
  while (section.lines?.length && !section.lines[section.lines.length - 1]?.trim()) {
    section.lines.pop()
  }
  while (section.rich_lines?.length && !section.rich_lines[section.rich_lines.length - 1]?.trim()) {
    section.rich_lines.pop()
  }
}

export function splitProgressionSectionsFromText(
  plainValue: string | undefined,
  richValue: string | undefined,
  fallbackSections: FanxiuGongfaProgressionSection[] | undefined,
) {
  const richText = String(richValue || plainValue || '').trim()
  const plainText = String(plainValue || richValue || '').trim()
  if (!richText && !plainText) return []

  const fallbackTitleKeys = new Set(
    (fallbackSections ?? [])
      .map(section => getProgressionSectionTitle(section))
      .map(getSectionTitleKey)
      .filter(Boolean),
  )
  const richLines = (richText || plainText).replace(/\r\n/g, '\n').split('\n')
  const plainLines = (plainText || richText).replace(/\r\n/g, '\n').split('\n')
  const sections: FanxiuGongfaProgressionSection[] = []
  let current: FanxiuGongfaProgressionSection | null = null

  const flush = () => {
    if (!current) return
    trimTrailingBlankSectionLines(current)
    if (getProgressionSectionTitle(current) || getProgressionSectionLines(current).length) {
      sections.push(current)
    }
    current = null
  }

  richLines.forEach((rawRichLine, index) => {
    const rawPlainLine = plainLines[index] ?? stripFanxiuRichTags(rawRichLine)
    const richLine = String(rawRichLine || '').trim()
    const plainLine = String(rawPlainLine || '').trim()
    const titleCandidate = richLine || plainLine

    if (isProgressionSectionTitleLine(titleCandidate, fallbackTitleKeys)) {
      flush()
      current = {
        title: plainLine,
        title_rich: richLine,
        lines: [],
        rich_lines: [],
      }
      return
    }

    if (!current) {
      current = { title: '', title_rich: '', lines: [], rich_lines: [] }
    }

    if (!plainLine && !richLine) {
      if (current.lines?.length || current.rich_lines?.length) {
        const previousLine = current.rich_lines?.[current.rich_lines.length - 1] ?? current.lines?.[current.lines.length - 1] ?? ''
        if (previousLine.trim()) {
          current.lines?.push('')
          current.rich_lines?.push('')
        }
      }
      return
    }

    current.lines?.push(plainLine)
    current.rich_lines?.push(richLine)
  })
  flush()

  const hasStructuredShape = Boolean(fallbackSections?.length) || sections.some(section => getProgressionSectionTitle(section))
  return hasStructuredShape ? sections : []
}

function getProgressionTitle(row: FanxiuGongfaProgressionRow, index: number) {
  const stageTitle = row.jie && `${row.jie}重` || row.star && `${row.star}星` || row.grade && `${row.grade}级`
  return String(row.title || stageTitle || row.name || row.id || `阶段 ${index + 1}`)
}

function getProgressionText(row: FanxiuGongfaProgressionRow) {
  return String(row.describe || row.upgrade_desc || row.top_describe || row.down_describe || '').trim()
}

function getProgressionRichText(row: FanxiuGongfaProgressionRow) {
  return String(
    row.describe_rich
    || row.describe
    || row.upgrade_desc_rich
    || row.upgrade_desc
    || row.top_describe_rich
    || row.top_describe
    || row.down_describe_rich
    || row.down_describe
    || '',
  ).trim()
}

function normalizeProgressionTextList(values: string[] | undefined) {
  if (!Array.isArray(values)) return []
  const lines = values.map(value => String(value || '').trim())
  while (lines.length && !lines[0]) lines.shift()
  while (lines.length && !lines[lines.length - 1]) lines.pop()
  return lines
}

export function getProgressionSectionTitle(section: FanxiuGongfaProgressionSection) {
  return String(section.title_rich || section.title || '').trim()
}

export function getProgressionSectionLines(section: FanxiuGongfaProgressionSection) {
  const richLines = normalizeProgressionTextList(section.rich_lines)
  return richLines.length ? richLines : normalizeProgressionTextList(section.lines)
}

export function getProgressionSections(row: FanxiuGongfaProgressionRow | null | undefined) {
  if (!row) return []
  const sections = splitProgressionSectionsFromText(getProgressionText(row), getProgressionRichText(row), row.describe_sections)
  const source = sections.length ? sections : row.describe_sections ?? []
  return source.filter(section => getProgressionSectionTitle(section) || getProgressionSectionLines(section).length)
}

export function isBlankProgressionLine(line: string) {
  return !String(line || '').trim()
}

function getProgressionMeta(row: FanxiuGongfaProgressionRow) {
  const values = [
    row.pin ? `${row.pin}阶` : '',
    row.jie ? `${row.jie}重` : '',
    row.star ? `${row.star}星` : '',
    row.grade ? `${row.grade}级` : '',
    row.id ? `ID ${row.id}` : '',
  ]
  return values.filter(Boolean).join(' / ')
}

export function progressionConsumeSignature(items: FanxiuGongfaLinkedItem[] | null | undefined) {
  return (items ?? [])
    .map(item => [
      item.id ?? '',
      item.count ?? '',
      item.name ?? '',
      item.icon ?? item.small_icon ?? '',
    ].join(':'))
    .join('|')
}

function getProgressionFazeSignature(row: FanxiuGongfaProgressionRow | null | undefined) {
  const resource = row?.faze_resource
  if (!resource) return 'none'
  const effect = resource.effect_resource
  return [
    resource.name ?? '',
    resource.head_name ?? '',
    resource.show_condition ?? '',
    resource.source ?? '',
    resource.tip_str ?? '',
    effect?.type ?? '',
    effect?.params ?? '',
  ].join('|')
}

function getProgressionAttrEntries(row: FanxiuGongfaProgressionRow) {
  const attr = row.attr ?? row.attributes
  if (!attr || typeof attr !== 'object' || Array.isArray(attr)) return []
  return Object.entries(attr as Record<string, unknown>)
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => ({
      key,
      label: ATTR_LABELS[key] ?? key,
      value: String(value),
    }))
}

function getProgressionStage(row: FanxiuGongfaProgressionRow) {
  for (const key of PROGRESSION_STAGE_ORDER) {
    const value = row[key]
    const numberValue = Number(value)
    if (Number.isFinite(numberValue)) {
      const variable = PROGRESSION_VARIABLES[key]
      return { key, value: numberValue, unit: variable.unit, label: variable.label, symbol: variable.symbol }
    }
  }
  return null
}

function getProgressionTemplateSignature(row: FanxiuGongfaProgressionRow) {
  const text = getProgressionText(row)
  return text.replace(/(?<![#\w])([+-]?\d+(?:\.\d+)?)(%?)/g, '{n}')
}

export function getNumericTokens(text: string) {
  const tokens: Array<{ raw: string; value: number; suffix: string; start: number; end: number }> = []
  const pattern = /(?<![#\w])([+-]?\d+(?:\.\d+)?)(%?)/g
  for (const match of text.matchAll(pattern)) {
    const raw = match[0]
    const value = Number(match[1])
    if (!Number.isFinite(value) || match.index === undefined) continue
    tokens.push({
      raw,
      value,
      suffix: match[2] || '',
      start: match.index,
      end: match.index + raw.length,
    })
  }
  return tokens
}

export function nearlyEqual(left: number, right: number) {
  return Math.abs(left - right) < 1e-8
}

export function formatFormulaNumber(value: number) {
  if (nearlyEqual(value, Math.round(value))) return String(Math.round(value))
  return String(Number(value.toFixed(4)))
}

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function parseSignedCoefficient(value: string) {
  if (!value || value === '+') return 1
  if (value === '-') return -1
  return Number(value)
}

function formatLinearFormulaParts(intercept: number, slope: number, symbol: string) {
  if (nearlyEqual(slope, 0)) return formatFormulaNumber(intercept)
  const slopeText = nearlyEqual(Math.abs(slope), 1) ? '' : formatFormulaNumber(Math.abs(slope))
  const variablePart = `${slope < 0 ? '-' : ''}${slopeText}${symbol}`
  if (nearlyEqual(intercept, 0)) return variablePart
  if (intercept < 0 && slope > 0) return `${variablePart}${formatFormulaNumber(intercept)}`
  const joiner = slope > 0 ? '+' : ''
  return `${formatFormulaNumber(intercept)}${joiner}${variablePart}`
}

function parseLinearFormulaText(value: string, symbol: string) {
  const text = value.trim()
  if (!text.includes(symbol)) {
    const numeric = Number(text)
    return Number.isFinite(numeric) ? { intercept: numeric, slope: 0 } : null
  }

  const escapedSymbol = escapeRegExp(symbol)
  const withIntercept = text.match(new RegExp(`^([+-]?\\d+(?:\\.\\d+)?)([+-]\\d*(?:\\.\\d+)?)${escapedSymbol}$`))
  if (withIntercept) {
    const intercept = Number(withIntercept[1])
    const slope = parseSignedCoefficient(withIntercept[2])
    if (Number.isFinite(intercept) && Number.isFinite(slope)) return { intercept, slope }
  }

  const onlyVariable = text.match(new RegExp(`^([+-]?\\d*(?:\\.\\d+)?)${escapedSymbol}$`))
  if (onlyVariable) {
    const slope = parseSignedCoefficient(onlyVariable[1])
    if (Number.isFinite(slope)) return { intercept: 0, slope }
  }

  return null
}

function formatFormulaWithSuffix(intercept: number, slope: number, symbol: string, suffix: string) {
  const formula = formatLinearFormulaParts(intercept, slope, symbol)
  return nearlyEqual(slope, 0) ? `${formula}${suffix}` : `(${formula})${suffix}`
}

function blocksAdditiveFormulaMerge(value: string | undefined) {
  return value === '*' || value === '×' || value === '/'
}

function normalizeMergedFormulaText(text: string, symbol: string) {
  const escapedSymbol = escapeRegExp(symbol)
  const formulaThenConstant = new RegExp(`\\(([^()]*${escapedSymbol}[^()]*)\\)%([+-])(\\d+(?:\\.\\d+)?)%`, 'g')
  const constantThenFormula = new RegExp(`(\\d+(?:\\.\\d+)?)%([+-])\\(([^()]*${escapedSymbol}[^()]*)\\)%`, 'g')

  return text
    .replace(formulaThenConstant, (match: string, formulaText: string, operator: string, constantText: string, offset: number, source: string) => {
      if (blocksAdditiveFormulaMerge(source[offset - 1]) || blocksAdditiveFormulaMerge(source[offset + match.length])) return match
      const formula = parseLinearFormulaText(formulaText, symbol)
      const constant = Number(constantText)
      if (!formula || !Number.isFinite(constant)) return match
      const delta = operator === '-' ? -constant : constant
      return formatFormulaWithSuffix(formula.intercept + delta, formula.slope, symbol, '%')
    })
    .replace(constantThenFormula, (match: string, constantText: string, operator: string, formulaText: string, offset: number, source: string) => {
      if (blocksAdditiveFormulaMerge(source[offset - 1]) || blocksAdditiveFormulaMerge(source[offset + match.length])) return match
      const formula = parseLinearFormulaText(formulaText, symbol)
      const constant = Number(constantText)
      if (!formula || !Number.isFinite(constant)) return match
      if (operator === '-') {
        return formatFormulaWithSuffix(constant - formula.intercept, -formula.slope, symbol, '%')
      }
      return formatFormulaWithSuffix(formula.intercept + constant, formula.slope, symbol, '%')
    })
}

export function buildLinearFormula(xs: number[], ys: number[], symbol = 'x') {
  if (xs.length !== ys.length || xs.length < 2) return null
  const denominator = xs[xs.length - 1] - xs[0]
  if (nearlyEqual(denominator, 0)) return null
  const slope = (ys[ys.length - 1] - ys[0]) / denominator
  const intercept = ys[0] - slope * xs[0]
  if (!ys.every((value, index) => nearlyEqual(value, intercept + slope * xs[index]))) return null
  return formatLinearFormulaParts(intercept, slope, symbol)
}

function mergeNumericTemplate(text: string, rows: FanxiuGongfaProgressionRow[], stages: number[], symbol: string) {
  const tokenRows = rows.map(row => getNumericTokens(getProgressionText(row)))
  const firstTokens = tokenRows[0] ?? []
  if (!firstTokens.length || tokenRows.some(tokens => tokens.length !== firstTokens.length)) return null
  const replacements = new Map<number, string>()
  let variableCount = 0
  for (let index = 0; index < firstTokens.length; index += 1) {
    const suffix = firstTokens[index].suffix
    if (tokenRows.some(tokens => tokens[index].suffix !== suffix)) return null
    const values = tokenRows.map(tokens => tokens[index].value)
    if (values.every(value => nearlyEqual(value, values[0]))) continue
    const formula = buildLinearFormula(stages, values, symbol)
    if (!formula) return null
    replacements.set(index, suffix ? `(${formula})${suffix}` : formula)
    variableCount += 1
  }
  if (!variableCount) return { text, variableCount }
  let merged = ''
  let cursor = 0
  firstTokens.forEach((token, index) => {
    merged += text.slice(cursor, token.start)
    merged += replacements.get(index) ?? token.raw
    cursor = token.end
  })
  merged += text.slice(cursor)
  return { text: normalizeMergedFormulaText(merged, symbol), variableCount }
}

function getProgressionAttrSignature(row: FanxiuGongfaProgressionRow) {
  return getProgressionAttrEntries(row).map(attr => attr.key).join('|')
}

function getProgressionIdRange(rows: FanxiuGongfaProgressionRow[]) {
  const ids = rows.map(row => Number(row.id)).filter(Number.isFinite)
  if (ids.length !== rows.length) return ''
  return `ID ${ids[0]}-${ids[ids.length - 1]}`
}

function buildProgressionVariableEntries(stages: Array<ReturnType<typeof getProgressionStage>>) {
  const first = stages[0]
  const last = stages[stages.length - 1]
  if (!first || !last) return []
  return [{
    key: first.key,
    symbol: first.symbol,
    label: first.label,
    range: `${formatFormulaNumber(first.value)}-${formatFormulaNumber(last.value)}${first.unit}`,
  }]
}

function getProgressionStepVariableLabel(variable: ProgressionStepVariable) {
  return `${variable.symbol}=${formatFormulaNumber(variable.value)}${variable.unit || ''}`
}

function getGroupStepVariables(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  return 'stepVariables' in group ? group.stepVariables : []
}

export function getProgressionDisplayTitle(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  const stepVariables = getGroupStepVariables(group)
  if (!group.variables.length && stepVariables.length === 1 && stepVariables[0].kind === 'stage') {
    return getProgressionStepVariableLabel(stepVariables[0])
  }
  const title = group.variables.length
    ? group.variables.map(variable => `${variable.symbol}=${variable.range}`).join('，')
    : group.title
  const stepLabels = stepVariables.map(getProgressionStepVariableLabel)
  return [title, ...stepLabels].filter(Boolean).join('，')
}

export function getProgressionTitleHint(group: ProgressionDisplayGroup | ProgressionViewGroup) {
  const variableHints = group.variables.map(variable => `${variable.symbol} 表示${variable.label}`)
  const stepHints = getGroupStepVariables(group).map(variable => variable.title)
  return [...variableHints, ...stepHints].filter(Boolean).join('；')
}

function formatProgressionNumberRange(values: unknown[], label: string) {
  const numericValues = values.map(value => Number(value)).filter(Number.isFinite)
  if (!numericValues.length) return ''
  if (numericValues.every(value => nearlyEqual(value, numericValues[0]))) {
    return `${label} ${formatFormulaNumber(numericValues[0])}`
  }
  if (numericValues.every((value, index) => index === 0 || nearlyEqual(value, numericValues[index - 1] + 1))) {
    return `${label} ${formatFormulaNumber(numericValues[0])}-${formatFormulaNumber(numericValues[numericValues.length - 1])}`
  }
  return `${label} ${uniqueLabels(numericValues.map(formatFormulaNumber)).slice(0, 4).join('、')}`
}

function buildProgressionFazeSummary(rows: FanxiuGongfaProgressionRow[]): ProgressionFazeSummary | null {
  const resources = rows.map(row => row.faze_resource).filter(Boolean)
  if (!resources.length) return null
  const first = resources[0]
  const title = String(first?.name || first?.head_name || first?.id || '规则资源')
  const typeValues = uniqueLabels(resources.map(resource => resource?.effect_resource?.type).filter(value => value !== null && value !== undefined && value !== ''))
  const meta = [
    formatProgressionNumberRange(resources.map(resource => resource?.id), 'Faze'),
    formatProgressionNumberRange(resources.map(resource => resource?.last_grade), '上阶 Faze'),
    formatProgressionNumberRange(resources.map(resource => resource?.effect_resource?.id), 'Effect'),
    typeValues.length === 1 ? `Type ${typeValues[0]}` : '',
  ].filter(Boolean).join(' / ')
  const seen = new Set<string>()
  const tips: ProgressionFazeTip[] = []
  for (const resource of resources) {
    for (const tip of resource?.tips ?? []) {
      const text = String(tip?.text || '').trim()
      if (!text) continue
      const key = `${tip?.code ?? ''}|${text}`
      if (seen.has(key)) continue
      seen.add(key)
      tips.push({ code: tip?.code, reason: tip?.reason, text })
    }
  }
  return { title, meta, tips }
}

function buildMergedAttrEntries(rows: FanxiuGongfaProgressionRow[], stages: number[], symbol: string) {
  const attrRows = rows.map(row => getProgressionAttrEntries(row))
  const firstAttrs = attrRows[0] ?? []
  const entries: ProgressionAttrEntry[] = []
  let variableCount = 0
  for (let index = 0; index < firstAttrs.length; index += 1) {
    const key = firstAttrs[index].key
    const label = firstAttrs[index].label
    const rawValues = attrRows.map(attrs => attrs[index]?.value)
    const numericValues = rawValues.map(value => Number(value))
    if (numericValues.every(Number.isFinite)) {
      if (numericValues.every(value => nearlyEqual(value, numericValues[0]))) {
        entries.push({ key, label, value: formatFormulaNumber(numericValues[0]) })
        continue
      }
      const formula = buildLinearFormula(stages, numericValues, symbol)
      if (!formula) return null
      variableCount += 1
      entries.push({ key, label, value: formula })
      continue
    }
    const uniqueValues = uniqueLabels(rawValues)
    if (uniqueValues.length !== 1) return null
    entries.push({ key, label, value: uniqueValues[0] })
  }
  return { entries, variableCount }
}

function areProgressionRowsCompatible(rows: FanxiuGongfaProgressionRow[], options: ProgressionBuildOptions) {
  if (!rows.length) return false
  const firstSignature = getProgressionTemplateSignature(rows[0])
  const firstAttrSignature = getProgressionAttrSignature(rows[0])
  const consumeSignature = options.consumeSignature ?? (row => progressionConsumeSignature(row.consume_items))
  const firstConsumeSignature = consumeSignature(rows[0])
  const firstFazeSignature = getProgressionFazeSignature(rows[0])
  return rows.every(row => {
    return !hasFeatureLink(row)
      && getProgressionTemplateSignature(row) === firstSignature
      && getProgressionAttrSignature(row) === firstAttrSignature
      && consumeSignature(row) === firstConsumeSignature
      && getProgressionFazeSignature(row) === firstFazeSignature
  })
}

function canMergeProgressionRows(rows: FanxiuGongfaProgressionRow[], options: ProgressionBuildOptions) {
  return rows.length >= 3 && areProgressionRowsCompatible(rows, options)
}

function buildMergedProgressionGroup(
  rows: FanxiuGongfaProgressionRow[],
  startIndex: number,
  options: ProgressionBuildOptions = {},
): ProgressionDisplayGroup | null {
  if (!canMergeProgressionRows(rows, options)) return null
  const stages = rows.map(row => getProgressionStage(row))
  if (stages.some(stage => !stage)) return null
  const stageValues = stages.map(stage => stage?.value ?? 0)
  if (!stageValues.every((value, index) => index === 0 || nearlyEqual(value, stageValues[index - 1] + 1))) return null
  const unit = stages[0]?.unit ?? ''
  if (stages.some(stage => stage?.unit !== unit)) return null
  const variableSymbol = stages[0]?.symbol ?? 'x'
  const baseText = getProgressionText(rows[0])
  const mergedText = baseText
    ? mergeNumericTemplate(baseText, rows, stageValues, variableSymbol)
    : { text: '', variableCount: 0 }
  if (!mergedText) return null
  const mergedAttrs = buildMergedAttrEntries(rows, stageValues, variableSymbol)
  if (!mergedAttrs) return null
  if (!options.allowStaticMerge && mergedText.variableCount + mergedAttrs.variableCount <= 0) return null
  const startStage = stageValues[0]
  const endStage = stageValues[stageValues.length - 1]
  const idRange = getProgressionIdRange(rows)
  return {
    key: `merged-${rows[0].row_key ?? rows[0].id ?? startIndex}-${rows.length}`,
    rows,
    first: rows[0],
    startIndex,
    merged: true,
    title: `${startStage}-${endStage}${unit}`,
    meta: [`${rows.length}条`, idRange].filter(Boolean).join(' / '),
    variables: buildProgressionVariableEntries(stages),
    attrEntries: mergedAttrs.entries,
    text: mergedText.text,
    richText: mergedText.text,
    fazeSummary: buildProgressionFazeSummary(rows),
  }
}

function buildSingleProgressionGroup(row: FanxiuGongfaProgressionRow, index: number): ProgressionDisplayGroup {
  return {
    key: String(row.row_key ?? row.id ?? index),
    rows: [row],
    first: row,
    startIndex: index,
    merged: false,
    title: getProgressionTitle(row, index),
    meta: getProgressionMeta(row),
    variables: [],
    attrEntries: getProgressionAttrEntries(row),
    text: getProgressionText(row),
    richText: getProgressionRichText(row),
    fazeSummary: buildProgressionFazeSummary([row]),
  }
}

export function buildProgressionDisplayGroups(rows: FanxiuGongfaProgressionRow[], options: ProgressionBuildOptions = {}) {
  const groups: ProgressionDisplayGroup[] = []
  let index = 0
  while (index < rows.length) {
    let end = index + 1
    while (end < rows.length) {
      const candidate = rows.slice(index, end + 1)
      const stages = candidate.map(row => getProgressionStage(row))
      const continuous = stages.every(Boolean)
        && stages.every((stage, stageIndex) => stageIndex === 0 || (
          stage?.unit === stages[0]?.unit
          && nearlyEqual((stage?.value ?? 0), (stages[stageIndex - 1]?.value ?? 0) + 1)
        ))
      if (!continuous || !areProgressionRowsCompatible(candidate, options)) break
      end += 1
    }
    let merged: ProgressionDisplayGroup | null = null
    for (let candidateEnd = end; candidateEnd > index + 1; candidateEnd -= 1) {
      merged = buildMergedProgressionGroup(rows.slice(index, candidateEnd), index, options)
      if (merged) break
    }
    if (merged) {
      groups.push(merged)
      index += merged.rows.length
      continue
    }
    groups.push(buildSingleProgressionGroup(rows[index], index))
    index += 1
  }
  return groups
}

function normalizeProgressionDisplayText(value: string) {
  return value.replace(/\s+/g, ' ').trim()
}

export function splitProgressionParagraphs(value: string) {
  return String(value || '')
    .replace(/\s+(?=(?:<color=#[0-9a-fA-F]{3,8}>)?每(?:周|日)首次)/g, '\n\n')
    .replace(/\s+(?=(?:<color=#[0-9a-fA-F]{3,8}>)?【[^】]{1,30}】(?:<\/color>)?活动持续期间)/g, '\n\n')
    .split(/\n\s*\n+/)
    .map(part => part.trim())
    .filter(Boolean)
}

function getProgressionParagraphPlanKey(groupIndex: number, paragraphIndex: number) {
  return `${groupIndex}:${paragraphIndex}`
}

export function getProgressionParagraphTemplateSignature(value: string) {
  return value.replace(/(?<![#\w])([+-]?\d+(?:\.\d+)?)(%?)/g, '{n}')
}

function getProgressionGroupStageBounds(group: ProgressionDisplayGroup) {
  const stages = group.rows.map(row => getProgressionStage(row)).filter(Boolean)
  if (!stages.length || stages.length !== group.rows.length) return null
  const first = stages[0]
  const last = stages[stages.length - 1]
  if (!first || !last) return null
  if (stages.some(stage => stage?.key !== first.key || stage?.unit !== first.unit || stage?.symbol !== first.symbol)) return null
  return {
    key: first.key,
    symbol: first.symbol,
    label: first.label,
    unit: first.unit,
    start: first.value,
    end: last.value,
  }
}

type ProgressionGroupStageBounds = NonNullable<ReturnType<typeof getProgressionGroupStageBounds>>

function getProgressionGroupStageSpan(bounds: ProgressionGroupStageBounds) {
  return bounds.end - bounds.start + 1
}

function getProgressionStepIndexKey(bounds: ProgressionGroupStageBounds) {
  return [
    bounds.key,
    bounds.symbol,
    bounds.unit,
    formatFormulaNumber(getProgressionGroupStageSpan(bounds)),
  ].join('|')
}

function isProgressionBlockStepBounds(bounds: ProgressionGroupStageBounds) {
  return bounds.key === 'jie'
    && bounds.unit === '重'
    && bounds.start >= 5
    && getProgressionGroupStageSpan(bounds) >= 5
}

function getAbsoluteProgressionStepIndex(bounds: ProgressionGroupStageBounds) {
  if (isProgressionBlockStepBounds(bounds)) {
    return Math.floor(bounds.start / 5)
  }
  return null
}

function buildProgressionGroupStepIndexes(boundsList: Array<ProgressionGroupStageBounds | null>) {
  const grouped = new Map<string, Array<{ index: number; bounds: ProgressionGroupStageBounds; span: number }>>()
  boundsList.forEach((bounds, index) => {
    if (!bounds) return
    const absoluteIndex = getAbsoluteProgressionStepIndex(bounds)
    if (absoluteIndex !== null && Number.isFinite(absoluteIndex)) {
      return
    }
    const span = getProgressionGroupStageSpan(bounds)
    if (!Number.isFinite(span) || span <= 0) return
    const key = getProgressionStepIndexKey(bounds)
    const items = grouped.get(key) ?? []
    items.push({ index, bounds, span })
    grouped.set(key, items)
  })

  const indexes = new Map<number, number>()
  boundsList.forEach((bounds, index) => {
    if (!bounds) return
    const absoluteIndex = getAbsoluteProgressionStepIndex(bounds)
    if (absoluteIndex !== null && Number.isFinite(absoluteIndex)) {
      indexes.set(index, absoluteIndex)
    }
  })
  Array.from(grouped.values()).forEach(items => {
    const sorted = [...items].sort((left, right) => left.bounds.start - right.bounds.start)
    if (!sorted.length) return
    const positiveDiffs = sorted
      .slice(1)
      .map((item, index) => item.bounds.start - sorted[index].bounds.start)
      .filter(diff => Number.isFinite(diff) && diff > 0)
    const stageStep = sorted[0].span > 1 ? sorted[0].span : positiveDiffs[0] ?? 1
    if (!Number.isFinite(stageStep) || nearlyEqual(stageStep, 0)) return
    const baseStart = sorted[0].bounds.start

    sorted.forEach(item => {
      const value = ((item.bounds.start - baseStart) / stageStep) + 1
      if (Number.isFinite(value) && nearlyEqual(value, Math.round(value))) {
        indexes.set(item.index, Math.round(value))
      }
    })
  })

  return indexes
}

function getProgressionStepVariableSymbol(primarySymbol: string) {
  const symbol = primarySymbol.trim()
  if (/^[a-z]$/.test(symbol)) return symbol.toUpperCase()
  return ['X', 'Y', 'Z', 'N', 'M', 'K'].find(candidate => candidate !== symbol) ?? 'T'
}

function isPrimaryStageProgressionRun(run: ProgressionStepOccurrence[]) {
  if (run.length < 2) return false
  const first = run[0]
  return run.every(item => {
    if (
      item.bounds.key !== first.bounds.key
      || item.bounds.unit !== first.bounds.unit
      || item.bounds.symbol !== first.bounds.symbol
      || getProgressionGroupStageSpan(item.bounds) !== 1
    ) return false
    return true
  })
}

function buildProgressionRunVariableSpec(
  run: ProgressionStepOccurrence[],
  groupStepIndexes: Map<number, number>,
) {
  const first = run[0]
  if (!first) return null
  if (isPrimaryStageProgressionRun(run)) {
    return {
      symbol: first.bounds.symbol,
      unit: first.bounds.unit,
      kind: 'stage' as const,
      values: run.map(item => item.bounds.start),
    }
  }
  const values = run
    .map(item => groupStepIndexes.get(item.groupIndex))
    .filter((value): value is number => typeof value === 'number')
  if (values.length !== run.length) return null
  return {
    symbol: getProgressionStepVariableSymbol(first.bounds.symbol),
    unit: '',
    kind: 'block' as const,
    values,
  }
}

function formatStepVariableFormula(firstValue: number, delta: number, variableSymbol: string) {
  if (nearlyEqual(delta, 0)) return formatFormulaNumber(firstValue)
  const firstText = formatFormulaNumber(firstValue)
  const deltaText = formatFormulaNumber(Math.abs(delta))
  const deltaTerm = nearlyEqual(Math.abs(delta), 1)
    ? `(${variableSymbol}-1)`
    : `${deltaText}(${variableSymbol}-1)`
  if (nearlyEqual(firstValue, 0)) return delta > 0 ? deltaTerm : `-${deltaTerm}`
  return `${firstText}${delta > 0 ? '+' : '-'}${deltaTerm}`
}

export function buildProgressionStepFormulaText(
  text: string,
  tokenRows: Array<ReturnType<typeof getNumericTokens>>,
  varyingIndexes: number[],
  variableSymbol: string,
  variableValues: number[],
) {
  const firstTokens = tokenRows[0] ?? []
  const replacements = new Map<number, string>()

  for (const tokenIndex of varyingIndexes) {
    const token = firstTokens[tokenIndex]
    if (!token) return null
    const values = tokenRows.map(tokens => tokens[tokenIndex]?.value).filter((value): value is number => typeof value === 'number')
    if (values.length !== tokenRows.length) return null
    const formula = buildLinearFormula(variableValues, values, variableSymbol)
    if (!formula) return null
    replacements.set(tokenIndex, token.suffix ? `(${formula})${token.suffix}` : formula)
  }

  let merged = ''
  let cursor = 0
  firstTokens.forEach((token, index) => {
    merged += text.slice(cursor, token.start)
    merged += replacements.get(index) ?? token.raw
    cursor = token.end
  })
  merged += text.slice(cursor)
  return normalizeMergedFormulaText(merged, variableSymbol)
}

function buildProgressionStepRunPlan(
  run: ProgressionStepOccurrence[],
  groupStepIndexes: Map<number, number>,
): ProgressionStepRunPlan | null {
  if (run.length < 2) return null
  const stageStarts = run.map(item => item.bounds.start)
  const stageStep = stageStarts[1] - stageStarts[0]
  if (!Number.isFinite(stageStep) || nearlyEqual(stageStep, 0)) return null
  if (!stageStarts.every((value, index) => index === 0 || nearlyEqual(value - stageStarts[index - 1], stageStep))) return null

  const variableSpec = buildProgressionRunVariableSpec(run, groupStepIndexes)
  if (!variableSpec) return null
  const variableValues = variableSpec.values
  const variableStep = variableValues[1] - variableValues[0]
  if (!Number.isFinite(variableStep) || nearlyEqual(variableStep, 0)) return null
  if (!variableValues.every((value, index) => index === 0 || nearlyEqual(value - variableValues[index - 1], variableStep))) return null

  const firstTokens = run[0].tokens
  const varyingIndexes: number[] = []
  for (let tokenIndex = 0; tokenIndex < firstTokens.length; tokenIndex += 1) {
    const values = run.map(item => item.tokens[tokenIndex].value)
    if (values.every(value => nearlyEqual(value, values[0]))) continue
    const delta = (values[1] - values[0]) / variableStep
    if (!Number.isFinite(delta) || !values.every((value, index) => nearlyEqual(value, values[0] + delta * (variableValues[index] - variableValues[0])))) {
      return null
    }
    varyingIndexes.push(tokenIndex)
  }
  if (!varyingIndexes.length) return null
  if (run.length === 2) {
    const span = getProgressionGroupStageSpan(run[0].bounds)
    const sameSpan = run.every(item => nearlyEqual(getProgressionGroupStageSpan(item.bounds), span))
    const adjacentSpan = nearlyEqual(stageStep, span)
    const adjacentVariable = nearlyEqual(variableStep, 1)
    if (varyingIndexes.length !== 1 || !sameSpan || !adjacentSpan || !adjacentVariable || span <= 1) return null
  }
  return {
    run,
    variableValues,
    varyingIndexes,
    variableSymbol: variableSpec.symbol,
    variableUnit: variableSpec.unit,
    variableKind: variableSpec.kind,
  }
}

function buildProgressionStepParagraphPlans(groups: ProgressionDisplayGroup[]) {
  const groupParts = groups.map(group => splitProgressionParagraphs(group.text))
  const groupBounds = groups.map(group => getProgressionGroupStageBounds(group))
  const groupStepIndexes = buildProgressionGroupStepIndexes(groupBounds)
  const plans = new Map<string, ProgressionParagraphStepPlan>()

  for (let groupIndex = 0; groupIndex < groups.length; groupIndex += 1) {
    const parts = groupParts[groupIndex] ?? []
    const bounds = groupBounds[groupIndex]
    if (!bounds) continue

    for (let paragraphIndex = 0; paragraphIndex < parts.length; paragraphIndex += 1) {
      const planKey = getProgressionParagraphPlanKey(groupIndex, paragraphIndex)
      if (plans.has(planKey)) continue

      const part = parts[paragraphIndex]
      const tokens = getNumericTokens(part)
      if (!tokens.length) continue
      const signature = getProgressionParagraphTemplateSignature(part)
      const run: ProgressionStepOccurrence[] = [{ groupIndex, paragraphIndex, part, tokens, bounds }]

      for (let nextGroupIndex = groupIndex + 1; nextGroupIndex < groups.length; nextGroupIndex += 1) {
        const nextBounds = groupBounds[nextGroupIndex]
        if (!nextBounds || nextBounds.key !== bounds.key || nextBounds.unit !== bounds.unit) break
        const nextParts = groupParts[nextGroupIndex] ?? []
        const matchedParagraphIndex = nextParts.findIndex(nextPart => getProgressionParagraphTemplateSignature(nextPart) === signature)
        if (matchedParagraphIndex < 0) break
        const nextPart = nextParts[matchedParagraphIndex]
        const nextTokens = getNumericTokens(nextPart)
        if (
          nextTokens.length !== tokens.length
          || nextTokens.some((token, tokenIndex) => token.suffix !== tokens[tokenIndex].suffix)
        ) break
        run.push({
          groupIndex: nextGroupIndex,
          paragraphIndex: matchedParagraphIndex,
          part: nextPart,
          tokens: nextTokens,
          bounds: nextBounds,
        })
      }

      let runPlan: ProgressionStepRunPlan | null = null
      for (let candidateLength = run.length; candidateLength >= 2; candidateLength -= 1) {
        runPlan = buildProgressionStepRunPlan(run.slice(0, candidateLength), groupStepIndexes)
        if (runPlan) break
      }
      if (!runPlan) continue

      const { variableValues, varyingIndexes, variableSymbol, variableUnit, variableKind } = runPlan
      const first = runPlan.run[0]
      const formulaText = buildProgressionStepFormulaText(
        first.part,
        runPlan.run.map(item => item.tokens),
        varyingIndexes,
        variableSymbol,
        variableValues,
      )
      if (!formulaText) continue
      const variableRange = `${variableSymbol}=${formatFormulaNumber(variableValues[0])}-${formatFormulaNumber(variableValues[variableValues.length - 1])}${variableUnit}`
      const summary = `${variableRange}\n${formulaText}`
      plans.set(planKey, {
        replacement: formulaText,
        stepVariable: {
          symbol: variableSymbol,
          value: variableValues[0],
          unit: variableUnit,
          kind: variableKind,
          title: summary,
        },
      })
      runPlan.run.slice(1).forEach((occurrence, occurrenceIndex) => {
        const variableValue = variableValues[occurrenceIndex + 1]
        plans.set(getProgressionParagraphPlanKey(occurrence.groupIndex, occurrence.paragraphIndex), {
          hidden: true,
          badgeLabel: '公式同上',
          badgeTitle: summary,
          stepVariable: {
            symbol: variableSymbol,
            value: variableValue,
            unit: variableUnit,
            kind: variableKind,
            title: summary,
          },
        })
      })
    }
  }

  return plans
}

function getProgressionAttrDisplaySignature(entries: ProgressionAttrEntry[]) {
  return entries.map(entry => `${entry.key}:${entry.value}`).join('|')
}

function getProgressionAttrSummary(entries: ProgressionAttrEntry[]) {
  return entries.map(entry => `${entry.label} ${entry.value}`).join('，')
}

function renderProgressionAttrTooltip(entries: ProgressionAttrEntry[], renderText: (value: string) => string) {
  if (!entries.length) return ''
  return entries.map(entry => [
    '<div class="inherit-tooltip-entry">',
    `<b>${escapeHtml(entry.label)}</b>`,
    `<span>${renderText(entry.value)}</span>`,
    '</div>',
  ].join('')).join('')
}

function getProgressionFazeBehaviorSignature(summary: ProgressionFazeSummary | null) {
  if (!summary) return ''
  const stableMeta = summary.meta
    .split('/')
    .map(part => part.trim())
    .filter(part => part && !/^(Faze|上阶 Faze|Effect)\b/.test(part))
    .join('/')
  const tips = summary.tips.map(tip => `${tip.code ?? ''}:${tip.text ?? ''}`).join('|')
  return [summary.title, stableMeta, tips].join('|')
}

function getProgressionFazeSummaryText(summary: ProgressionFazeSummary | null) {
  if (!summary) return ''
  const tips = summary.tips.map(tip => `${tip.code ? `${tip.code} ` : ''}${tip.text ?? ''}`)
  return [summary.title, ...tips].filter(Boolean).join('\n')
}

function renderProgressionFazeSummaryTooltip(summary: ProgressionFazeSummary | null, renderText: (value: string) => string) {
  if (!summary) return ''
  const title = summary.title
    ? `<div class="inherit-tooltip-title">${renderText(summary.title)}</div>`
    : ''
  const tips = summary.tips.map(tip => [
    '<div class="inherit-tooltip-entry">',
    tip.code ? `<b>${escapeHtml(String(tip.code))}</b>` : '',
    `<span>${renderText(tip.text ?? '')}</span>`,
    '</div>',
  ].join('')).join('')
  return [title, tips].filter(Boolean).join('')
}

function addProgressionStepVariable(target: ProgressionStepVariable[], variable: ProgressionStepVariable | undefined) {
  if (!variable) return
  const exists = target.some(item => {
    return item.symbol === variable.symbol
      && item.unit === variable.unit
      && item.kind === variable.kind
      && nearlyEqual(item.value, variable.value)
  })
  if (!exists) target.push(variable)
}

export function buildProgressionViewGroups(groups: ProgressionDisplayGroup[], renderText: (value: string) => string) {
  const paragraphStepPlans = buildProgressionStepParagraphPlans(groups)

  return groups.map((group, index): ProgressionViewGroup => {
    const previous = index > 0 ? groups[index - 1] : null
    const inheritedBadges: ProgressionInheritedBadge[] = []
    const stepVariables: ProgressionStepVariable[] = []
    let displayAttrEntries = group.attrEntries
    let displayText = group.text
    let displayRichText = group.richText
    let displayFazeSummary = group.fazeSummary

    if (previous && group.attrEntries.length && getProgressionAttrDisplaySignature(group.attrEntries) === getProgressionAttrDisplaySignature(previous.attrEntries)) {
      displayAttrEntries = []
      inheritedBadges.push({
        key: 'attr',
        label: '属性同上',
        title: getProgressionAttrSummary(group.attrEntries),
        html: renderProgressionAttrTooltip(group.attrEntries, renderText),
      })
    }

    if (group.text) {
      const previousTextKeys = previous
        ? new Set(splitProgressionParagraphs(previous.text).map(normalizeProgressionDisplayText))
        : new Set<string>()
      const parts = splitProgressionParagraphs(group.text)
      const displayParts: string[] = []
      const hiddenRepeatedParts: string[] = []
      let hasStepHiddenPart = false

      for (let partIndex = 0; partIndex < parts.length; partIndex += 1) {
        const part = parts[partIndex]
        const plan = paragraphStepPlans.get(getProgressionParagraphPlanKey(index, partIndex))
        addProgressionStepVariable(stepVariables, plan?.stepVariable)
        if (plan?.hidden) {
          hasStepHiddenPart = true
          continue
        }
        if (previousTextKeys.has(normalizeProgressionDisplayText(part))) {
          hiddenRepeatedParts.push(part)
          continue
        }
        displayParts.push(plan?.replacement ?? part)
      }

      if (hiddenRepeatedParts.length) {
        inheritedBadges.push({
          key: 'text',
          label: displayParts.length ? '基础效果同上' : '效果同上',
          title: hiddenRepeatedParts.join('\n\n'),
        })
      }

      if (hasStepHiddenPart) {
        const hiddenStepPlans = parts
          .map((_, partIndex) => paragraphStepPlans.get(getProgressionParagraphPlanKey(index, partIndex)))
          .filter((plan): plan is ProgressionParagraphStepPlan => Boolean(plan?.hidden))
        const badgeGroups = new Map<string, string[]>()
        hiddenStepPlans.forEach(plan => {
          const label = plan.badgeLabel || '等差变化'
          const titles = badgeGroups.get(label) ?? []
          if (plan.badgeTitle) titles.push(plan.badgeTitle)
          badgeGroups.set(label, titles)
        })
        Array.from(badgeGroups.entries()).forEach(([label, titles], badgeIndex) => {
          inheritedBadges.push({
            key: `step-text-${badgeIndex}`,
            label,
            title: uniqueLabels(titles).filter(Boolean).join('\n\n'),
          })
        })
      }

      if (displayParts.length < parts.length || displayParts.some((part, partIndex) => part !== parts[partIndex])) {
        displayText = displayParts.join('\n\n')
        displayRichText = displayText
      }
    }

    if (previous && group.fazeSummary && getProgressionFazeBehaviorSignature(group.fazeSummary) === getProgressionFazeBehaviorSignature(previous.fazeSummary)) {
      displayFazeSummary = null
      inheritedBadges.push({
        key: 'faze',
        label: '规则奖励同上',
        title: getProgressionFazeSummaryText(group.fazeSummary),
        html: renderProgressionFazeSummaryTooltip(group.fazeSummary, renderText),
      })
    }

    return {
      ...group,
      inheritedBadges,
      stepVariables,
      displayAttrEntries,
      displayText,
      displayRichText,
      displayFazeSummary,
    }
  })
}

function shouldUseProgressionRichText(group: ProgressionViewGroup) {
  return !group.merged
    && Boolean(group.displayText)
    && normalizeProgressionDisplayText(group.displayText) === normalizeProgressionDisplayText(group.text)
}

export function getProgressionRenderedText(group: ProgressionViewGroup) {
  return shouldUseProgressionRichText(group)
    ? String(group.displayRichText || group.displayText || '').trim()
    : String(group.displayText || '').trim()
}

export function shouldRenderProgressionSections(group: ProgressionViewGroup) {
  return shouldUseProgressionRichText(group) && getProgressionSections(group.first).length > 0
}

export function hasFeatureLink(row: FanxiuGongfaProgressionRow) {
  const link = row.feature_link
  return Boolean(link?.feature || link?.source_describe || link?.config_descriptions || link?.timelines || link?.effect_paths || link?.sound_ids)
}

export const PROGRESSION_ORDER = ['special_jie', 'renjie_jie', 'star', 'upgrade', 'gongfa_jie', 'lingjie_jie']

export const PROGRESSION_LABELS: Record<string, string> = {
  gongfa_jie: '功法进阶',
  lingjie_jie: '灵界进阶',
  renjie_jie: '人界重数',
  special_jie: '特殊进阶',
  star: '升星',
  upgrade: '升级',
}

export function getFeatureLinkTitle(row: FanxiuGongfaProgressionRow) {
  const link = row.feature_link
  if (!link) return ''
  const configTitle = [link.config_descriptions, link.timelines].filter(Boolean).join(' / ')
  return configTitle || `Feature ${link.feature || row.feature || ''}`.trim()
}

export function getFeatureLinkStatus(row: FanxiuGongfaProgressionRow) {
  const link = row.feature_link
  if (!link) return ''
  if (link.config_descriptions || link.timelines || link.effect_paths) {
    return '客户端动作配置'
  }
  return '未找到客户端动作配置'
}

export function getFeatureLinkEffects(row: FanxiuGongfaProgressionRow) {
  return splitFanxiuList(row.feature_link?.effect_paths, 5)
}

export function getProgressionSummary(item: { progression_counts?: Record<string, number> } | null | undefined) {
  const counts = item?.progression_counts ?? {}
  return PROGRESSION_ORDER
    .filter(key => counts[key])
    .slice(0, 3)
    .map(key => `${PROGRESSION_LABELS[key] ?? key} ${counts[key]}`)
    .join(' · ')
}
