import type { Device } from '@/api/deviceEntries'
import type { DeviceImageRecord } from '@/api/deviceFiles'
import {
  formatPathInput, isAbsolutePath, isSameOrSubPath, normalizeComparablePath, normalizePathInput,
} from '@/features/files/pathConstraints'
import { getAbsoluteParentPath } from '@/standard/cluster/files/fileBrowserPreferences'
import type { BrowserQuery } from '@/router/resolveCompatibility'

export { getAbsoluteParentPath, normalizeComparablePath }

export const DEVICE_ROOT = '__device_root__'
const ROOT_LABEL = '系统根目录'
export const MIN_SCAN_LIMIT = 100
export const MAX_SCAN_LIMIT = 50000
const DEFAULT_SCAN_LIMIT = 2000

export interface LabelmeItem {
  id: string
  name: string
  relativePath: string
  absolutePath: string
  jsonAbsolutePath: string
  width: number | null
  height: number | null
}

export interface LabelmeItemCache {
  shapeCount?: number
  searchContent?: string
}

export interface LabelmeScope {
  entryId: string
  path: string
  image: string
}

export const formatLabelmePath = (path: string) => formatPathInput(path, DEVICE_ROOT, ROOT_LABEL)
export const normalizeLabelmePath = (path: string) => normalizePathInput(path, DEVICE_ROOT, ROOT_LABEL)

export function allowsLabelmePath(path: string, root: string) {
  return isAbsolutePath(path) && (!root || (
    !path.split(/[\\/]/).some(segment => segment.trim() === '..') && isSameOrSubPath(path, root)
  ))
}

function readPreference(key: string) {
  try { return localStorage.getItem(key) || '' } catch { return '' }
}

function writePreference(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* Browsing remains available without storage. */ }
}

const entryPreference = 'device_labelme_browser_entry'
const pathPreference = (entry: string) => `device_labelme_browser_path:${entry || 'default'}`
const settingsPrefix = (entry: string) => `device_labelme_browser_${entry || 'default'}`

export const persistedLabelmePath = (entry: string, root: string) => {
  const path = normalizeLabelmePath(readPreference(pathPreference(entry)))
  return (allowsLabelmePath(path, root) && path) || root || DEVICE_ROOT
}

export function persistLabelmeScope(scope: LabelmeScope) {
  writePreference(entryPreference, scope.entryId)
  writePreference(pathPreference(scope.entryId), scope.path)
}

export function normalizeScanLimit(value: unknown) {
  const parsed = Number.parseInt(String(value ?? ''), 10)
  if (!Number.isFinite(parsed) || parsed <= 0) return DEFAULT_SCAN_LIMIT
  return Math.min(MAX_SCAN_LIMIT, Math.max(MIN_SCAN_LIMIT, parsed))
}

export function loadLabelmeOptions(entryId: string) {
  const prefix = settingsPrefix(entryId)
  return {
    recursive: ['1', 'true'].includes(readPreference(`${prefix}_recursive`).trim().toLowerCase()),
    limit: normalizeScanLimit(readPreference(`${prefix}_scan_limit`)),
  }
}

export function persistLabelmeOptions(entryId: string, options: ReturnType<typeof loadLabelmeOptions>) {
  const prefix = settingsPrefix(entryId)
  writePreference(`${prefix}_recursive`, options.recursive ? '1' : '0')
  writePreference(`${prefix}_scan_limit`, String(options.limit))
}

const deviceKeys = ['entry_id', 'device_id', 'device']
const imageKeys = ['image', 'image_path', 'file', 'absolute_path']

function readQuery(query: BrowserQuery, key: string) {
  const raw = query[key]
  return (Array.isArray(raw) ? raw[0] : raw) || ''
}

function firstQuery(query: BrowserQuery, keys: string[]) {
  for (const key of keys) {
    const value = readQuery(query, key)
    if (value) return value
  }
  return ''
}

function normalizeDeviceKey(value: string) {
  return value.trim().toLowerCase().replace(/[-_\s]+/g, '')
}

export function resolveLabelmeScope(query: BrowserQuery, devices: readonly Device[], fixedDevice: string, root: string): LabelmeScope {
  const selector = fixedDevice || firstQuery(query, deviceKeys)
  const entry = selector ? (devices.find(device => device.id === selector) ?? devices.find(device =>
    [device.device_id, device.name, device.id].some(value => normalizeDeviceKey(value) === normalizeDeviceKey(selector)))) : undefined
  const preferred = fixedDevice ? undefined : devices.find(device => device.id === readPreference(entryPreference)) ?? devices[0]
  const entryId = (entry ?? preferred)?.id || ''
  const scopeMatchesDevice = !selector || Boolean(entry)
  const rawImage = scopeMatchesDevice ? firstQuery(query, imageKeys).trim() : ''
  const image = isAbsolutePath(rawImage) && !allowsLabelmePath(rawImage, root) ? '' : rawImage
  const imageDirectory = isAbsolutePath(image) ? getAbsoluteParentPath(image) : ''
  const requested = scopeMatchesDevice ? readQuery(query, 'path') : ''
  const path = normalizeLabelmePath(requested)
  const targetRequiresDirectory = allowsLabelmePath(imageDirectory, root) && (!requested || !allowsLabelmePath(path, root) || !isSameOrSubPath(image, path))
  return { entryId, image, path: targetRequiresDirectory ? imageDirectory
    : requested ? ((allowsLabelmePath(path, root) && path) || root || DEVICE_ROOT) : persistedLabelmePath(entryId, root) }
}

export function labelmeQuery(query: BrowserQuery, scope: LabelmeScope): BrowserQuery {
  const next = { ...query }
  for (const key of [...deviceKeys, ...imageKeys]) delete next[key]
  next.entry_id = scope.entryId
  next.path = scope.path
  if (scope.image) next.image = scope.image
  return next
}

function makeItem(id: string, name: string, relativePath: string, absolutePath: string, width: number | null, height: number | null): LabelmeItem {
  const extension = absolutePath.lastIndexOf('.')
  const separator = Math.max(absolutePath.lastIndexOf('\\'), absolutePath.lastIndexOf('/'))
  const jsonAbsolutePath = `${extension > separator ? absolutePath.slice(0, extension) : absolutePath}.json`
  return { id, name, relativePath, absolutePath, jsonAbsolutePath, width, height }
}

export function mapLabelmeItems(records: DeviceImageRecord[], root: string) {
  return records.flatMap(record => {
    const path = record.absolute_path || record.path
    return (record.kind ?? 'image') === 'image' && allowsLabelmePath(path, root)
      ? [makeItem(String(record.id), record.name, record.relative_path || record.name, path, record.width ?? null, record.height ?? null)]
      : []
  })
}

export function findLabelmeImage(items: LabelmeItem[], target: string, path: string, root: string) {
  if (!target) return undefined
  const comparable = normalizeComparablePath(target)
  if (!isAbsolutePath(target)) return items.find(item => [item.relativePath, item.name]
    .some(value => normalizeComparablePath(value) === comparable))
  if (!allowsLabelmePath(target, root)) return undefined
  const existing = items.find(item => normalizeComparablePath(item.absolutePath) === comparable)
  if (existing) return existing
  const segments = target.split(/[\\/]/)
  const name = segments[segments.length - 1]
  if (!name) return undefined
  const relative = isSameOrSubPath(target, path) ? target.slice(path.length).replace(/^[\\/]+/, '') : name
  return makeItem(`absolute:${target}`, name, relative || name, target, null, null)
}

const excludedSearchKeys = new Set(['imageData', 'imageHeight', 'imageWidth', 'points'])

function annotationTokens(value: unknown): string[] {
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return [String(value)]
  if (Array.isArray(value)) return value.flatMap(annotationTokens)
  if (value && typeof value === 'object') return Object.entries(value).flatMap(([key, nested]) => (
    excludedSearchKeys.has(key) ? [] : [key, ...annotationTokens(nested)]
  ))
  return []
}

export function labelmeSearchContent(raw: string) {
  try { return annotationTokens(JSON.parse(raw)).join('\n') } catch { return raw }
}
