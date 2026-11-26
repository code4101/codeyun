import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore, type ComponentProps, type ComponentType } from 'react'
import { fetchDeviceMedia } from '@/api/deviceFiles'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { CourseFileBrowser, CourseToolbarScope } from './browserContract'
import { chooseClipAttempts, formatClipRange, rememberClip, toCourseMediaItem, type CourseClip } from './clipSelection'
import { probeVideo } from './probeVideo'
import './chanCourse.css'

const candidateLimit = 200
type BrowserProps = ComponentProps<typeof import('../files/DeviceBrowserView').default>

function browseScope(scope?: CourseToolbarScope) {
  return scope?.canBrowse && scope.selectedEntryId && scope.selectedPath
    ? JSON.stringify([scope.selectedEntryId, scope.selectedPath, scope.recursiveDisplay])
    : ''
}

function openClip(browser: CourseFileBrowser, { item, start, end }: CourseClip) {
  return item.sourceRecord
    ? browser.openMediaRecordClip(item.sourceRecord, start, end)
    : browser.openMediaClip(item.id, start, end)
}

export default function ChanCourseRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <ChanCourse key={generation} {...services} />
}

function ChanCourse(services: ReactRouteServices) {
  const browserRef = useRef<CourseFileBrowser | null>(null)
  const scopeRef = useRef<CourseToolbarScope | null>(null)
  const [Browser, setBrowser] = useState<ComponentType<BrowserProps> | null>(null)
  const pending = useRef<AbortController | null>(null)
  const recent = useRef<string[]>([])
  const [clip, setClip] = useState<CourseClip | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const { account, route, navigation } = services

  useEffect(() => {
    let cancelled = false
    const generation = account.getGeneration()
    const stopAccount = account.subscribe(() => {
      if (account.getGeneration() !== generation) pending.current?.abort()
    })
    void import('../files/DeviceBrowserView').then(module => {
      if (!cancelled) setBrowser(() => module.default)
    }).catch(() => { if (!cancelled) setFailed(true) })
    return () => {
      cancelled = true
      pending.current?.abort()
      stopAccount()
    }
  }, [account, attempt])

  const updateScope = useCallback((scope: CourseToolbarScope) => {
    if (browseScope(scope) !== browseScope(scopeRef.current ?? undefined)) pending.current?.abort()
    scopeRef.current = scope
  }, [])
  const attach = useCallback((browser: CourseFileBrowser | null) => {
    browserRef.current = browser
    if (!browser) {
      scopeRef.current = null
      pending.current?.abort()
    }
  }, [])

  async function playRandom() {
    const browser = browserRef.current
    const scope = scopeRef.current
    if (!browser || !scope?.canBrowse || !scope.selectedEntryId || !scope.selectedPath || pending.current) return
    const controller = new AbortController()
    const { signal } = controller
    pending.current = controller
    setBusy(true)
    setNotice('')

    try {
      let candidates: CourseClip[] = []
      let listingFailed = false
      try {
        const result = await fetchDeviceMedia(scope.selectedEntryId, {
          absolute_path: scope.selectedPath,
          recursive: Boolean(scope.recursiveDisplay),
          scan_limit: Math.max(candidateLimit, Number(scope.mediaScanLimit) || candidateLimit),
          sort_program: { rules: [{ field: 'random', direction: 'asc', nulls: 'last' }] },
          offset: 0,
          limit: candidateLimit,
        }, signal)
        candidates = chooseClipAttempts(result.media.map(toCourseMediaItem), recent.current)
      } catch {
        listingFailed = true
      }
      if (signal.aborted) return
      if (!candidates.length) candidates = chooseClipAttempts(scope.mediaItems, recent.current)
      if (!candidates.length) {
        setNotice(listingFailed ? '随机片段加载失败' : '当前结果里没有可随机的视频')
        return
      }
      for (const candidate of candidates) {
        if (signal.aborted) return
        try {
          const { item, start } = candidate
          const url = item.sourceRecord
            ? await browser.ensureMediaRecordPlayableUrl(item.sourceRecord)
            : await browser.ensureMediaPlayableUrl(item.id)
          if (!await probeVideo(url, start, signal) || signal.aborted) continue
          await openClip(browser, candidate)
          if (signal.aborted) return
          recent.current = rememberClip(recent.current, candidate)
          setClip(candidate)
          return
        } catch {
          // Missing or unreadable media must not prevent another candidate.
        }
      }
      if (!signal.aborted) setNotice('随机候选都无法直接播放，请稍后再试或增加加载上限')
    } finally {
      pending.current = null
      if (browserRef.current) setBusy(false)
    }
  }

  async function replay() {
    const browser = browserRef.current
    if (!browser || !clip || pending.current || !browseScope(scopeRef.current ?? undefined)) return
    setNotice('')
    try {
      await openClip(browser, clip)
    } catch {
      if (browserRef.current) setNotice('片段播放失败')
    }
  }

  return <div className="course-file-workspace">
    {!Browser && !failed && <p role="status">正在加载禅课目录…</p>}
    {failed && <p role="alert">禅课目录加载失败 <button type="button" onClick={() => {
      setFailed(false)
      setAttempt(value => value + 1)
    }}>重试</button></p>}
    {Browser && <Browser account={account} route={route} navigation={navigation}
      fixedDeviceId="codepc_mf" fixedRootPath={String.raw`D:\data\m2311禅课合辑`}
      attach={attach} onScope={updateScope} toolbarAfter={scope =>
        <div className="course-toolbar-host">
          <div className="course-clip-controls" aria-label="禅课片段">
            <button type="button" className="course-clip-new" disabled={!scope.canBrowse || busy}
              onClick={() => void playRandom()}>{busy ? '正在查找片段…' : '随机新片段'}</button>
            <button type="button" disabled={!clip || !scope.canBrowse || busy}
              title="重新打开刚才随机到的这个片段" onClick={() => void replay()}>再看此段</button>
            {clip && <span className="course-clip-current" title={clip.item.name}>{clip.item.name} · {formatClipRange(clip)}</span>}
            {notice && <span role="status">{notice}</span>}
          </div>
        </div>} />}
  </div>
}
