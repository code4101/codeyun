import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { fetchDeviceDirectoryItems, type DeviceDirectoryItem, type DeviceDirectoryListing } from '@/api/deviceFiles'
import { errorMessage } from '@/api/httpErrors'
import { resolveCodeyunPreviewKind } from '@/features/files/filePreviewRegistry'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { DeviceDirectoryBrowser } from './DeviceDirectoryBrowser'
import type { FileMediaBinding, MountedFileMedia } from './fileMediaContract'
import {
  DEFAULT_DIRECTORY_PAGE_SIZE,
  DEVICE_ROOT_SENTINEL,
  MAX_DEVICE_MEDIA_SCAN_LIMIT,
  MIN_DEVICE_MEDIA_SCAN_LIMIT,
  formatPathInput,
  getAbsoluteParentPath,
  getQueryBoolean,
  getQueryString,
  isDeviceRootPath,
  loadPersistedDirectorySortProgram,
  loadPersistedMediaScanLimit,
  loadPersistedPath,
  loadPersistedRecursiveDisplay,
  normalizeMediaScanLimit,
  normalizePathInput,
  persistMediaScanLimit,
  persistRecursiveDisplay,
  persistSelectedPath,
} from './fileBrowserPreferences'
import styles from './fileBrowserRoute.module.css'

interface Scope {
  entryId: string
  path: string
  recursive: boolean
}

interface DirectoryResult {
  key: string
  listing?: DeviceDirectoryListing
  error?: string
}

interface FilePreviewRequest {
  key: string
  item: DeviceDirectoryItem
}

function FileMediaHost({ account, binding, preview }: {
  account: ReactRouteServices['account']
  binding: FileMediaBinding
  preview?: FilePreviewRequest
}) {
  const host = useRef<HTMLDivElement>(null)
  const latest = useRef({ binding, preview })
  latest.current = { binding, preview }
  const mounted = useRef<MountedFileMedia | null>(null)
  const opened = useRef<FilePreviewRequest | undefined>(undefined)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const generation = account.getGeneration()
    const lifetime = new AbortController()
    const destroy = () => {
      lifetime.abort()
      mounted.current?.unmount()
      mounted.current = null
      opened.current = undefined
    }
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) destroy() })
    setReady(false)
    setError('')
    void import('./mountFileMedia').then(module => {
      if (lifetime.signal.aborted) return
      const { binding, preview } = latest.current
      mounted.current = module.mountFileMedia(element, account, {
        ...binding,
        signal: lifetime.signal,
        reloadDirectory: () => { if (!lifetime.signal.aborted) latest.current.binding.reloadDirectory() },
        setSidebar: visible => { if (!lifetime.signal.aborted) latest.current.binding.setSidebar(visible) },
      })
      if (preview) {
        opened.current = preview
        mounted.current.preview(preview.item)
      }
      setReady(true)
    }).catch(reason => { if (!lifetime.signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); destroy() }
  }, [account, attempt])

  useLayoutEffect(() => { mounted.current?.update(binding.state) }, [binding.state])
  useEffect(() => {
    if (preview && mounted.current && opened.current !== preview) {
      opened.current = preview
      mounted.current.preview(preview.item)
    }
  }, [preview])
  return <div className={styles.media}>
    {error ? <p role="alert">{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试预览</button></p>
      : !ready && <p role="status">正在加载媒体预览…</p>}
    <div ref={host} />
  </div>
}

export default function FilesRoute(services: ReactRouteServices) {
  const generation = useSyncExternalStore(services.account.subscribe, services.account.getGeneration)
  return <FileBrowser key={generation} {...services} />
}

function FileBrowser({ account, route, navigation }: ReactRouteServices) {
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [deviceError, setDeviceError] = useState('')
  const [deviceAttempt, retryDevices] = useState(0)
  const [directoryAttempt, retryDirectory] = useState(0)
  const [directory, setDirectory] = useState<DirectoryResult | null>(null)
  const [page, setPage] = useState({ key: '', number: 1 })
  const [sidebar, setSidebar] = useState(true)
  const [pathError, setPathError] = useState('')
  const [preview, setPreview] = useState<FilePreviewRequest>()
  const [scanLimit, setScanLimit] = useState<{ entryId: string; value: number }>()
  const requestedEntryId = getQueryString(route.query.entry_id)
  const entryId = devices?.find(device => device.id === requestedEntryId)?.id ?? devices?.[0]?.id ?? ''
  const scopeQueryMatchesDevice = !requestedEntryId || requestedEntryId === entryId
  const requestedPath = scopeQueryMatchesDevice ? getQueryString(route.query.path) : ''
  const path = (requestedPath && normalizePathInput(requestedPath)) || loadPersistedPath(entryId)
  const storageKey = `device_media_gallery_${entryId || 'default'}`
  const recursive = (scopeQueryMatchesDevice ? getQueryBoolean(route.query.recursive) : null)
    ?? (Boolean(requestedPath) || loadPersistedRecursiveDisplay(storageKey))
  const limit = scanLimit?.entryId === entryId ? scanLimit.value : loadPersistedMediaScanLimit(storageKey)
  const scopeKey = JSON.stringify([entryId, path])
  const requestKey = JSON.stringify([scopeKey, directoryAttempt])
  const current = directory?.key === requestKey ? directory : null
  const listing = current?.listing ?? null
  const loading = Boolean(entryId && !current)

  function href(scope: Scope) {
    const query: ReactRouteServices['route']['query'] = { ...route.query, entry_id: scope.entryId }
    if (isDeviceRootPath(scope.path)) delete query.path
    else query.path = scope.path
    if (scope.recursive) query.recursive = '1'
    else if (isDeviceRootPath(scope.path)) delete query.recursive
    else query.recursive = '0'
    return compatibilityHref({ path: route.path, query, hash: route.hash })
  }

  function open(scope: Scope, replace = false) {
    setPathError('')
    const target = href(scope)
    if (target === route.fullPath) retryDirectory(attempt => attempt + 1)
    else navigation[replace ? 'replace' : 'push'](target)
  }

  useEffect(() => {
    const request = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) request.abort() })
    setDeviceError('')
    void fetchDevices(request.signal).then(value => {
      if (!request.signal.aborted) setDevices(value)
    }).catch(reason => {
      if (!request.signal.aborted) setDeviceError(errorMessage(reason))
    })
    return () => { stop(); request.abort() }
  }, [account, deviceAttempt])

  useEffect(() => {
    if (!entryId) return
    const target = href({ entryId, path, recursive })
    if (target !== route.fullPath) navigation.replace(target)
  }, [entryId, path, recursive, navigation, route.fullPath])

  useEffect(() => {
    if (!entryId) return
    const request = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) request.abort() })
    persistSelectedPath(entryId, path)
    void fetchDeviceDirectoryItems(entryId, {
      absolute_path: path,
      sort_program: loadPersistedDirectorySortProgram(storageKey),
    }, request.signal).then(value => {
      if (!request.signal.aborted) setDirectory({ key: requestKey, listing: value })
    }).catch(reason => {
      if (!request.signal.aborted) setDirectory({ key: requestKey, error: errorMessage(reason) || '目录读取失败' })
    })
    return () => { stop(); request.abort() }
  }, [account, entryId, path, requestKey, storageKey])

  useEffect(() => {
    setPreview(current => current?.key === scopeKey ? current : undefined)
    setPathError('')
  }, [scopeKey])

  if (deviceError) return <section className={styles.empty}>
    <h2>设备列表加载失败</h2>
    <p role="alert">{deviceError}</p>
    <button type="button" onClick={() => retryDevices(attempt => attempt + 1)}>重新加载</button>
  </section>
  if (!devices) return <p className={styles.empty} role="status">正在读取设备…</p>
  if (!entryId) return <section className={styles.empty}>
    <h2>还没有可用设备</h2>
    <p>先到运行管理里添加本地或远程设备入口，再从设备上下文里浏览真实目录。</p>
    <button type="button" onClick={() => navigation.push('/cluster/runtime')}>去运行管理</button>
  </section>

  const directories = listing?.items.filter(item => item.is_dir) ?? []
  const files = listing?.items.filter(item => {
    if (item.is_dir) return false
    const kind = resolveCodeyunPreviewKind(item.name || item.path)
    return kind === 'generic' || kind === 'unsupported'
  }) ?? []
  const parent = getAbsoluteParentPath(path)
  const galleryVisible = !isDeviceRootPath(path)
  const previewRequest = preview?.key === scopeKey ? preview : undefined
  const directoriesVisible = !galleryVisible || sidebar

  return <section className={styles.workspace} aria-label="浏览文件">
    {galleryVisible && <button className={styles.sidebar} type="button" aria-expanded={sidebar}
      onClick={() => setSidebar(!sidebar)}>{sidebar ? '收起边栏和目录' : '展开边栏和目录'}</button>}
    {directoriesVisible && <DeviceDirectoryBrowser model={{
      devices, entryId, path: formatPathInput(path), canBrowse: true, canGoUp: Boolean(parent), loading, recursive,
      deviceLocked: false, loadingDevices: false, fixedRoot: '', pathPlaceholder: '输入绝对路径，例如 D:\\data',
      scanLimit: limit, minScanLimit: MIN_DEVICE_MEDIA_SCAN_LIMIT, maxScanLimit: MAX_DEVICE_MEDIA_SCAN_LIMIT,
      directories, files, previewingPath: null,
      page: page.key === requestKey ? page.number : 1, pageSize: DEFAULT_DIRECTORY_PAGE_SIZE,
      chooseDevice: nextEntry => open({
        entryId: nextEntry, path: loadPersistedPath(nextEntry),
        recursive: loadPersistedRecursiveDisplay(`device_media_gallery_${nextEntry}`),
      }),
      commitPath: (input, load) => {
        if (!load) return
        const target = normalizePathInput(input)
        if (target) open({ entryId, path: target, recursive })
        else setPathError('请输入绝对路径')
      },
      goUp: () => { if (parent) open({ entryId, path: parent, recursive }) },
      changeRecursive: value => {
        persistRecursiveDisplay(storageKey, value)
        open({ entryId, path, recursive: value }, true)
      },
      changeScanLimit: value => {
        const next = normalizeMediaScanLimit(value)
        persistMediaScanLimit(storageKey, next)
        setScanLimit({ entryId, value: next })
      },
      openDirectory: nextPath => open({ entryId, path: nextPath, recursive }),
      previewFile: item => setPreview({ key: scopeKey, item }),
      changePage: number => setPage({ key: requestKey, number }),
    }} />}
    {pathError && <p className={styles.error} role="alert">{pathError}</p>}
    {current?.error && <p className={styles.error} role="alert">目录读取失败：{current.error}{' '}
      <button type="button" onClick={() => retryDirectory(attempt => attempt + 1)}>重试</button>
    </p>}
    {(galleryVisible || previewRequest) && <FileMediaHost key={scopeKey} account={account} preview={previewRequest} binding={{
      state: { entryId, path, recursive, scanLimit: limit, listing, loading, showSidebar: sidebar },
      navigation, setSidebar, reloadDirectory: () => retryDirectory(attempt => attempt + 1),
    }} />}
  </section>
}
