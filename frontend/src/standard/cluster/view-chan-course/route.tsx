import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { fetchDeviceMedia } from '@/api/deviceFiles'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { CourseFileBrowser, CourseToolbarScope, CourseToolbarTarget } from './browserContract'
import { chooseClipAttempts, formatClipRange, rememberClip, toCourseMediaItem, type CourseClip } from './clipSelection'
import type { mountChanFileBrowser } from './mountChanFileBrowser'
import { probeVideo } from './probeVideo'
import './chanCourse.css'

const candidateLimit = 200
type MountedBrowser = Awaited<ReturnType<typeof mountChanFileBrowser>>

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
  const stage = useRef<HTMLDivElement>(null)
  const latest = useRef(services)
  latest.current = services
  const mounted = useRef<MountedBrowser | null>(null)
  const targetRef = useRef<CourseToolbarTarget | null>(null)
  const pending = useRef<AbortController | null>(null)
  const recent = useRef<string[]>([])
  const [target, setTarget] = useState<CourseToolbarTarget | null>(null)
  const [clip, setClip] = useState<CourseClip | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const { account, route } = services

  useEffect(() => {
    if (!stage.current) return
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stopAccount = account.subscribe(() => {
      if (account.getGeneration() !== generation) {
        controller.abort()
        pending.current?.abort()
        mounted.current?.unmount()
        mounted.current = null
      }
    })
    const host = stage.current
    void import('./mountChanFileBrowser').then(async ({ mountChanFileBrowser }) => {
      if (controller.signal.aborted) return
      const browser = await mountChanFileBrowser(host, latest.current, controller.signal, next => {
        if (controller.signal.aborted) return
        if (browseScope(next?.scope) !== browseScope(targetRef.current?.scope)) pending.current?.abort()
        targetRef.current = next
        setTarget(next)
      })
      if (controller.signal.aborted) { browser.unmount(); return }
      mounted.current = browser
      browser.sync(latest.current.route.fullPath)
      setLoading(false)
    }).catch(() => {
      if (!controller.signal.aborted) {
        setLoading(false)
        setFailed(true)
      }
    })
    return () => {
      controller.abort()
      pending.current?.abort()
      stopAccount()
      mounted.current?.unmount()
      mounted.current = null
    }
  }, [account, attempt])

  useEffect(() => { mounted.current?.sync(route.fullPath) }, [route.fullPath])

  async function playRandom() {
    const browser = mounted.current?.browser.value
    const scope = targetRef.current?.scope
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
        })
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
      if (mounted.current) setBusy(false)
    }
  }

  async function replay() {
    const browser = mounted.current?.browser.value
    if (!browser || !clip || pending.current || !browseScope(targetRef.current?.scope)) return
    setNotice('')
    try {
      await openClip(browser, clip)
    } catch {
      if (mounted.current) setNotice('片段播放失败')
    }
  }

  return <div className="course-file-workspace">
    {loading && <p role="status">正在加载禅课目录…</p>}
    {failed && <p role="alert">禅课目录加载失败 <button type="button" onClick={() => {
      setFailed(false)
      setLoading(true)
      setAttempt(value => value + 1)
    }}>重试</button></p>}
    <div ref={stage} />
    {target && createPortal(<div className="course-clip-controls" aria-label="禅课片段">
      <button type="button" className="course-clip-new" disabled={!target.scope.canBrowse || busy}
        onClick={() => void playRandom()}>{busy ? '正在查找片段…' : '随机新片段'}</button>
      <button type="button" disabled={!clip || !target.scope.canBrowse || busy}
        title="重新打开刚才随机到的这个片段" onClick={() => void replay()}>再看此段</button>
      {clip && <span className="course-clip-current" title={clip.item.name}>{clip.item.name} · {formatClipRange(clip)}</span>}
      {notice && <span role="status">{notice}</span>}
    </div>, target.host)}
  </div>
}
