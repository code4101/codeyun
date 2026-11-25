import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { fetchDeviceDirectoryItems, fetchDeviceFileText, fetchDeviceMedia, type DeviceDirectoryItem } from '@/api/deviceFiles'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, followCompatibilityUrl, readBrowserQuery } from '@/router/resolveCompatibility'
import { LabelmeBrowser } from './LabelmeBrowser'
import { LabelmeEditorSurface } from './LabelmeEditorSurface'
import type { AnnotationSourceMode, MountedLabelmeEditor } from './labelmeEditorContract'
import {
  DEVICE_ROOT, MAX_SCAN_LIMIT, MIN_SCAN_LIMIT, allowsLabelmePath, findLabelmeImage, formatLabelmePath,
  getAbsoluteParentPath, labelmeQuery, labelmeSearchContent, loadLabelmeOptions, mapLabelmeItems,
  normalizeComparablePath, normalizeLabelmePath, normalizeScanLimit, persistLabelmeOptions, persistLabelmeScope,
  persistedLabelmePath, resolveLabelmeScope,
  type LabelmeItem, type LabelmeItemCache, type LabelmeScope,
} from './labelmeBrowserModel'

const DIRECTORY_PAGE_SIZE = 20
const IMAGE_PAGE_SIZE = 12
const SEARCH_LOAD_CONCURRENCY = 6
const emptyDevices: Device[] = []
const emptyItems: LabelmeItem[] = []
type Options = ReturnType<typeof loadLabelmeOptions>
type Cache = ReadonlyMap<string, LabelmeItemCache>
const emptyCache: Cache = new Map()

interface DirectoryResult {
  key: string
  folders: DeviceDirectoryItem[]
  items: LabelmeItem[]
}

function accountRequest(account: AccountSession) {
  const controller = new AbortController()
  const generation = account.getGeneration()
  const stop = account.subscribe(() => { if (account.getGeneration() !== generation) controller.abort() })
  return { signal: controller.signal, dispose: () => { stop(); controller.abort() } }
}

export function LabelmeRoute({ fixedDevice = '', fixedRoot = '', ...services }: ReactRouteServices & {
  fixedDevice?: string
  fixedRoot?: string
}) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <LabelmeWorkspace key={generation} {...services} fixedDevice={fixedDevice} fixedRoot={fixedRoot} />
}

function LabelmeWorkspace({ account, navigation, route, fixedDevice, fixedRoot }: ReactRouteServices & {
  fixedDevice: string
  fixedRoot: string
}) {
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [deviceError, setDeviceError] = useState('')
  const [deviceAttempt, retryDevices] = useState(0)
  const [directoryAttempt, reloadDirectory] = useState(0)
  const [result, setResult] = useState<DirectoryResult | null>(null)
  const [directoryError, setDirectoryError] = useState('')
  const [loadingDirectory, setLoadingDirectory] = useState(false)
  const [pathDraft, setPathDraft] = useState<{ key: string; text: string }>()
  const [pathError, setPathError] = useState('')
  const [directoryPage, setDirectoryPage] = useState(1)
  const [imagePage, setImagePage] = useState(1)
  const [keyword, setKeyword] = useState('')
  const [includeContent, setIncludeContent] = useState(false)
  const [searchingContent, setSearchingContent] = useState(false)
  const [cached, setCached] = useState<{ key: string; items: Cache }>({ key: '', items: emptyCache })
  const [options, setOptions] = useState<{ entryId: string; values: Options }>()
  const [sourceMode, setSourceMode] = useState<AnnotationSourceMode>('labelme')
  const mounted = useRef<MountedLabelmeEditor>(null)
  const scope = resolveLabelmeScope(route.query, devices ?? emptyDevices, fixedDevice, fixedRoot)
  const { entryId, path, image } = scope
  const scopeKey = JSON.stringify([entryId, path])
  const current = result?.key === scopeKey ? result : null
  const storedOptions = options?.entryId === entryId ? options.values : loadLabelmeOptions(entryId)
  const { recursive, limit } = storedOptions
  const cache = cached.key === scopeKey ? cached.items : emptyCache
  const items = useMemo(() => {
    if (!current) return emptyItems
    const target = findLabelmeImage(current.items, image, path, fixedRoot)
    return target && !current.items.includes(target) ? [target, ...current.items] : current.items
  }, [current, image, path, fixedRoot])
  const selected = findLabelmeImage(items, image, path, fixedRoot) ?? items[0]
  const needle = keyword.trim().toLowerCase()
  const filtered = needle ? items.filter(item => [item.name, item.relativePath,
    includeContent ? cache.get(item.absolutePath)?.searchContent ?? '' : '',
  ].some(value => value.toLowerCase().includes(needle))) : items
  const selectedIndex = filtered.findIndex(item => item.id === selected?.id)
  const belongsToScope = entryId && (path === DEVICE_ROOT || allowsLabelmePath(path, fixedRoot))
  const canonical = (next: LabelmeScope) => compatibilityHref({ path: route.path, query: labelmeQuery(route.query, next), hash: route.hash })
  const canonicalPath = entryId ? canonical(scope) : ''

  function open(next: LabelmeScope, replace = false) {
    setPathError('')
    setPathDraft(undefined)
    const target = canonical(next)
    if (target !== route.fullPath) navigation[replace ? 'replace' : 'push'](target)
    else if (mounted.current?.confirmDiscard('刷新文件列表') ?? true) reloadDirectory(value => value + 1)
  }

  function changeOptions(next: Options) {
    if (!entryId || (next.limit === limit && next.recursive === recursive)) return
    if (mounted.current?.confirmDiscard('刷新文件列表') === false) return
    setOptions({ entryId, values: next })
    persistLabelmeOptions(entryId, next)
  }

  function openImage(item: LabelmeItem) {
    if (item.absolutePath !== selected?.absolutePath) open({ ...scope, image: item.absolutePath })
  }

  function updateCache(item: LabelmeItem, data: LabelmeItemCache, fromSearch = false) {
    setCached(previous => {
      const entries = new Map(previous.key === scopeKey ? previous.items : emptyCache)
      const old = entries.get(item.absolutePath)
      if (fromSearch && old?.searchContent !== undefined) return previous
      entries.set(item.absolutePath, { ...old, ...data })
      return { key: scopeKey, items: entries }
    })
  }

  useEffect(() => {
    const work = accountRequest(account)
    setDeviceError('')
    void fetchDevices(work.signal).then(value => {
      if (!work.signal.aborted) setDevices(value)
    }).catch(error => {
      if (!work.signal.aborted) setDeviceError(errorMessage(error))
    })
    return work.dispose
  }, [account, deviceAttempt])

  useLayoutEffect(() => navigation.beforeLeave?.(destination => {
    const url = followCompatibilityUrl(new URL(destination, window.location.href)).url
    if (url.pathname !== route.path) return mounted.current?.confirmDiscard('离开页面') ?? true
    const next = resolveLabelmeScope(readBrowserQuery(url.search), devices ?? emptyDevices, fixedDevice, fixedRoot)
    const compared = normalizeComparablePath(next.path)
    if (next.entryId !== entryId) return mounted.current?.confirmDiscard('切换设备') ?? true
    if (compared !== normalizeComparablePath(path)) return mounted.current?.confirmDiscard('切换目录') ?? true
    if (normalizeComparablePath(next.image) !== normalizeComparablePath(image)) {
      const item = findLabelmeImage(items, next.image, next.path, fixedRoot) ?? items[0]
      if (item?.absolutePath !== selected?.absolutePath) return mounted.current?.confirmDiscard('切换图片') ?? true
    }
    return true
  }), [navigation, route.path, devices, fixedDevice, fixedRoot, entryId, path, image, items, selected])

  useEffect(() => {
    if (!entryId) return
    persistLabelmeScope({ entryId, path, image })
    if (canonicalPath !== route.fullPath) navigation.replace(canonicalPath)
  }, [entryId, path, image, canonicalPath, route.fullPath, navigation])

  useEffect(() => {
    if (!belongsToScope) return
    const work = accountRequest(account)
    setDirectoryError('')
    setLoadingDirectory(true)
    setDirectoryPage(1)
    setImagePage(1)
    const directory = fetchDeviceDirectoryItems(entryId, { absolute_path: path }, work.signal)
    const media = path === DEVICE_ROOT ? Promise.resolve(null) : fetchDeviceMedia(entryId, {
      absolute_path: path, recursive, scan_limit: limit, sort_mode: 'path', limit: 0,
    }, work.signal)
    void Promise.all([directory, media]).then(([listing, images]) => {
      if (work.signal.aborted) return
      setResult({ key: scopeKey,
        folders: listing.items.filter(item => item.is_dir && allowsLabelmePath(item.path, fixedRoot)),
        items: images ? mapLabelmeItems(images.media, fixedRoot) : [],
      })
    }).catch(error => {
      if (!work.signal.aborted) setDirectoryError(errorMessage(error))
    }).finally(() => { if (!work.signal.aborted) setLoadingDirectory(false) })
    return work.dispose
  }, [account, belongsToScope, directoryAttempt, entryId, fixedRoot, limit, path, recursive, scopeKey])

  useEffect(() => {
    if (selectedIndex >= 0) setImagePage(Math.floor(selectedIndex / IMAGE_PAGE_SIZE) + 1)
    else setImagePage(1)
  }, [selectedIndex])

  useEffect(() => {
    setSearchingContent(false)
    if (!includeContent || !needle || !items.length) return
    const work = accountRequest(account)
    const pending = items.filter(item => cache.get(item.absolutePath)?.searchContent === undefined)
    if (!pending.length) return work.dispose
    setSearchingContent(true)
    let index = 0
    async function load() {
      for (;;) {
        const item = pending[index++]
        if (!item || work.signal.aborted) return
        let text = ''
        try {
          const file = await fetchDeviceFileText(entryId, { absolute_path: item.jsonAbsolutePath }, work.signal)
          text = labelmeSearchContent(file.text)
        } catch { /* Missing annotation files leave filename search available. */ }
        if (!work.signal.aborted) updateCache(item, { searchContent: text }, true)
      }
    }
    void Promise.all(Array.from({ length: Math.min(SEARCH_LOAD_CONCURRENCY, pending.length) }, load)).then(() => {
      if (!work.signal.aborted) setSearchingContent(false)
    })
    return work.dispose
  }, [account, includeContent, needle, items, entryId, scopeKey])

  const parent = getAbsoluteParentPath(path)
  const canGoUp = Boolean(parent && allowsLabelmePath(parent, fixedRoot) && normalizeComparablePath(parent) !== normalizeComparablePath(path))
  const folderCount = current?.folders.length ?? 0
  const visiblePath = pathDraft?.key === scopeKey ? pathDraft.text : formatLabelmePath(path)
  const cachedItems = items.map(item => cache.get(item.absolutePath)?.shapeCount)

  if (!entryId) return <main className="labelme-workspace">
    {deviceError ? <p role="alert">{deviceError} <button type="button" onClick={() => retryDevices(value => value + 1)}>重试</button></p>
      : !devices ? <p role="status">正在读取设备…</p>
        : <section className="labelme-workspace-empty">
          <h2>{fixedDevice ? `未找到设备 ${fixedDevice}` : '还没有可用设备'}</h2>
          <button type="button" onClick={() => navigation.push('/cluster/runtime')}>去运行管理</button>
        </section>}
  </main>

  return <main className="labelme-workspace" aria-label="图片标注">
    {directoryError && <p role="alert">{directoryError} <button type="button" onClick={() => reloadDirectory(value => value + 1)}>重试目录</button></p>}
    {pathError && <p role="alert">{pathError}</p>}
    {!!image && current && !findLabelmeImage(items, image, path, fixedRoot) && <p role="status">未找到可标注图片：{image}</p>}
    <LabelmeBrowser directory={{
      devices: (devices ?? emptyDevices).map(device => ({ id: device.id, label: device.name || device.device_id })),
      entryId, deviceLocked: Boolean(fixedDevice), loadingDevices: !devices, fixedRoot,
      path: visiblePath, pathPlaceholder: '输入绝对路径或系统根目录', canBrowse: Boolean(belongsToScope), canGoUp,
      loadingListing: loadingDirectory || (!current && !directoryError), recursive, scanLimit: limit,
      minScanLimit: MIN_SCAN_LIMIT, maxScanLimit: MAX_SCAN_LIMIT, entries: current?.folders ?? [],
      page: Math.min(directoryPage, Math.max(1, Math.ceil(folderCount / DIRECTORY_PAGE_SIZE))), pageSize: DIRECTORY_PAGE_SIZE,
      onEntryChange: id => { if (!fixedDevice && id !== entryId && devices?.some(device => device.id === id)) {
        open({ entryId: id, path: persistedLabelmePath(id, fixedRoot), image: '' })
      } },
      onPathChange: text => { setPathDraft({ key: scopeKey, text }); setPathError('') },
      onPathCommit: load => {
        const next = normalizeLabelmePath(visiblePath)
        if (!(next === DEVICE_ROOT && !fixedRoot) && !allowsLabelmePath(next, fixedRoot)) {
          setPathDraft(undefined)
          if (load) setPathError(fixedRoot ? `当前页面只允许浏览 ${fixedRoot} 及其子目录` : '请输入设备上的绝对路径')
          return
        }
        if (load) open({ ...scope, path: next, image: '' })
      },
      onGoUp: () => { if (canGoUp) open({ ...scope, path: parent, image: '' }) },
      onRecursiveChange: value => changeOptions({ ...storedOptions, recursive: value }),
      onLimitChange: value => changeOptions({ ...storedOptions, limit: normalizeScanLimit(value) }),
      onDirectoryOpen: value => { if (allowsLabelmePath(value, fixedRoot)) open({ ...scope, path: value, image: '' }) },
      onPageChange: setDirectoryPage,
    }} images={{
      items: filtered, selectedId: selected?.id ?? '',
      page: Math.min(imagePage, Math.max(1, Math.ceil(filtered.length / IMAGE_PAGE_SIZE))), pageSize: IMAGE_PAGE_SIZE,
      imageCount: items.length, keyword, includeContent, loadingContent: searchingContent,
      searchPlaceholder: includeContent ? '按文件名、路径或标注正文筛选' : '按文件名或相对路径筛选',
      visitedCount: cachedItems.filter(count => count !== undefined).length,
      knownShapeCount: cachedItems.reduce<number>((sum, count) => sum + Math.max(0, count ?? 0), 0),
      onSearch: setKeyword, onIncludeContentChange: setIncludeContent, onPageChange: setImagePage,
      onItemOpen: id => { const item = items.find(value => value.id === id); if (item) openImage(item) },
    }} />
    {selected && <LabelmeEditorSurface key={scopeKey} account={account} mounted={mounted} binding={{
      state: { entryId, path, item: selected, sourceMode, hasPreviousItem: selectedIndex > 0,
        hasNextItem: selectedIndex >= 0 && selectedIndex < filtered.length - 1 },
      onBrowse: offset => { const item = filtered[selectedIndex + offset]; if (item) openImage(item) },
      onCache: updateCache,
      onRename: next => {
        if (!allowsLabelmePath(next, fixedRoot)) return
        open({ ...scope, image: next }, true)
        reloadDirectory(value => value + 1)
      },
      onModeChange: setSourceMode,
    }} />}
  </main>
}
