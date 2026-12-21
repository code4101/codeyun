import api from '@/api'
import { createVideoPlayerPreferences, type VideoPlayerSettings } from './videoPlayerPreferences'
import { isLocalStudy, studyEndpoint, videoStudyError, type VideoStudy } from './studyVideoTypes'

type Source = VideoPlayerSettings['source']
type OnlineVideo = { url?: string; manifest?: string; direct?: boolean; quality: number; qualities?: { id: number; label: string }[] }
type Resume = { time: number; playing: boolean }
const initialResume: Resume = { time: 0, playing: false }

/** One video session owns its requests, timers and media listeners. A route change disposes the session. */
export function createStudyVideoSession(id: string, owner: string, savePosition: (id: string, seconds: number) => void) {
  const endpoint = studyEndpoint(id)
  const preferences = createVideoPlayerPreferences(owner)
  const localOnly = isLocalStudy(id)
  const cacheKey = `codeyun.video-study.cache:${owner}:${id}`
  let lifetime: AbortController | undefined
  let connection: AbortController | undefined
  let assetsTimer: ReturnType<typeof setTimeout> | undefined
  let cacheTimer: ReturnType<typeof setTimeout> | undefined
  let tracked: { element: HTMLVideoElement; lastWrite: number; restore: () => void } | undefined
  let resume = initialResume
  let snapshot = {
    study: undefined as VideoStudy | undefined,
    media: undefined as HTMLVideoElement | undefined,
    online: undefined as OnlineVideo | undefined,
    source: (localOnly ? 'local' : 'online') as Source,
    connecting: false,
    loading: true,
    current: 0,
    error: '',
    status: '',
    cacheBusy: false,
  }
  const subscribers = new Set<() => void>()
  function update(patch: Partial<typeof snapshot>) {
    snapshot = { ...snapshot, ...patch }
    subscribers.forEach(listener => listener())
  }

  function track(force = false) {
    if (!tracked) return
    const seconds = Math.floor(tracked.element.currentTime)
    const now = Date.now()
    if (!Number.isFinite(seconds) || seconds <= 0 || (!force && now - tracked.lastWrite < 5000)) return
    tracked.lastWrite = now
    savePosition(id, seconds)
  }

  const flushPosition = () => track(true)
  function releasePlayback() {
    flushPosition()
    tracked?.element.removeEventListener('pause', flushPosition)
    tracked?.element.removeEventListener('seeked', flushPosition)
    tracked?.element.removeEventListener('loadedmetadata', tracked.restore)
    tracked = undefined
  }

  function setMedia(element: HTMLVideoElement) {
    if (!lifetime || lifetime.signal.aborted) return
    releasePlayback()
    const saved = resume
    resume = initialResume
    const restore = () => {
      element.currentTime = saved.time
      if (saved.playing) void element.play().catch(() => {})
    }
    tracked = { element, lastWrite: 0, restore }
    element.addEventListener('pause', flushPosition)
    element.addEventListener('seeked', flushPosition)
    update({ media: element, current: saved.time })
    if (element.readyState >= 1) restore()
    else element.addEventListener('loadedmetadata', restore, { once: true })
  }

  async function connectOnline(refresh = false, relay = false) {
    if (localOnly || !lifetime || lifetime.signal.aborted) return
    connection?.abort()
    const request = new AbortController()
    connection = request
    releasePlayback()
    update({ connecting: true, online: undefined, media: undefined, error: '' })
    try {
      const { data } = await api.get<OnlineVideo>(`${endpoint}/online`, {
        params: { refresh, relay, quality: preferences.read().quality },
        timeout: 60_000, signal: request.signal,
      })
      if (!request.signal.aborted) update({ online: data, connecting: false })
    } catch (error) {
      if (!request.signal.aborted) update({
        error: videoStudyError(error, '连接 B 站失败，请重试或切换本地视频'), connecting: false,
      })
    }
  }

  function changeSource(source: Source) {
    if (localOnly || (source === 'local' && !snapshot.study?.media_url)) return
    preferences.update({ source })
    releasePlayback()
    connection?.abort()
    resume = initialResume
    update({ source, media: undefined, current: 0, online: undefined, connecting: false, error: '' })
    if (source === 'online') void connectOnline()
  }

  function changeQuality(quality: number) {
    preferences.update({ quality })
    resume = { time: snapshot.media?.currentTime || snapshot.current, playing: Boolean(snapshot.media && !snapshot.media.paused) }
    void connectOnline()
  }

  function seek(time: number) {
    const media = snapshot.media
    if (!media) return
    media.currentTime = time
    update({ current: time })
    void media.play().catch(() => {
      if (snapshot.media === media && !lifetime?.signal.aborted) update({ error: '请点击播放器开始播放' })
    })
  }

  function sync() {
    const current = snapshot.media?.currentTime || 0
    if (snapshot.current !== current) update({ current })
    track()
  }

  function saveCacheRun(run: string) {
    try {
      if (run) localStorage.setItem(cacheKey, run)
      else localStorage.removeItem(cacheKey)
    } catch { /* Tasks still execute if local storage is unavailable. */ }
  }

  async function refreshLocalVideo(signal: AbortSignal) {
    const { data } = await api.get<VideoStudy>(endpoint, { signal })
    if (!signal.aborted && snapshot.study && data.media_url) {
      update({ study: { ...snapshot.study, media_url: data.media_url, playback_needs_preparation: false } })
    }
  }

  async function pollCache(run: string, signal: AbortSignal) {
    if (signal.aborted) return
    try {
      const { data } = await api.get<{ status: string }>(`/video-study/cache-runs/${encodeURIComponent(run)}`, { signal })
      if (signal.aborted) return
      if (data.status === 'succeeded') {
        await refreshLocalVideo(signal)
        if (!signal.aborted) {
          saveCacheRun('')
          update({ cacheBusy: false, status: localOnly ? '' : '已下载，可切换到本地视频' })
        }
        return
      }
      if (['failed', 'cancelled', 'interrupted'].includes(data.status)) {
        saveCacheRun('')
        update({ cacheBusy: false, status: '', error: localOnly ? '网页播放版本准备失败，请重试' : '下载未完成，当前播放不受影响' })
        return
      }
    } catch (error) {
      if (signal.aborted) return
      if ((error as { response?: { status?: number } })?.response?.status === 404) {
        saveCacheRun('')
        update({ cacheBusy: false, status: '' })
        return
      }
    }
    cacheTimer = setTimeout(() => void pollCache(run, signal), 4000)
  }

  async function downloadLocalVideo() {
    const signal = lifetime?.signal
    const study = snapshot.study
    const preparation = study?.playback_needs_preparation
    if (!signal || signal.aborted || snapshot.cacheBusy || !study || study.media_url || (localOnly && !preparation)) return
    update({ cacheBusy: true, status: '', error: '' })
    try {
      // Let submitted jobs finish in the background and persist the account-scoped run ID.
      const { data } = await api.post<{ available?: boolean; run_id?: string }>(`${endpoint}/cache`)
      if (data.run_id) saveCacheRun(data.run_id)
      if (signal.aborted) return
      if (data.available) {
        await refreshLocalVideo(signal)
        if (!signal.aborted) update({ cacheBusy: false })
      } else if (data.run_id) {
        update({ status: preparation ? '' : '已加入后台下载，不影响当前播放' })
        void pollCache(data.run_id, signal)
      } else throw new Error('Missing cache run ID')
    } catch (error) {
      if (!signal.aborted) update({ cacheBusy: false, error: videoStudyError(error,
        preparation ? '播放准备任务提交失败' : '下载提交失败') })
    }
  }

  const assetsDelay = 10_000
  const activeAssetsDelay = 4_000
  function activityParams() {
    const media = snapshot.media
    return { playing: Boolean(media && !media.paused), position: Math.max(0, media?.currentTime || snapshot.current || 0) }
  }

  function nextAssetsDelay() {
    const media = snapshot.media
    return media && !media.paused ? activeAssetsDelay : assetsDelay
  }

  async function refreshAssets(signal: AbortSignal) {
    if (signal.aborted) return
    const study = snapshot.study
    if (study && study.subtitle_stage !== 'complete' && study.subtitle_status !== 'unavailable') {
      try {
        const { data } = await api.get<VideoStudy>(endpoint, { signal, params: activityParams() })
        const currentStudy = snapshot.study
        if (!signal.aborted && currentStudy) {
          const revisionChanged = Boolean(data.subtitle_revision) && data.subtitle_revision !== currentStudy.subtitle_revision
          const changed = data.subtitle_status !== currentStudy.subtitle_status || data.subtitle_source !== currentStudy.subtitle_source
            || data.subtitle_stage !== currentStudy.subtitle_stage || revisionChanged
            || (data.segments?.length ?? 0) !== currentStudy.segments.length
          const mediaUrl = data.media_url || currentStudy.media_url
          if (changed || mediaUrl !== currentStudy.media_url) {
            update({ study: { ...currentStudy, segments: changed ? data.segments : currentStudy.segments,
              subtitle_source: data.subtitle_source, subtitle_status: data.subtitle_status, subtitle_stage: data.subtitle_stage,
              subtitle_revision: data.subtitle_revision, media_url: mediaUrl } })
          }
        }
      } catch { /* Optional asset failures leave playback alone. */ }
    }
    if (!signal.aborted) assetsTimer = setTimeout(() => void refreshAssets(signal), nextAssetsDelay())
  }

  async function load(signal: AbortSignal) {
    try {
      const { data } = await api.get<VideoStudy>(endpoint, { signal, params: activityParams() })
      if (signal.aborted) return
      const source = localOnly || (preferences.read().source === 'local' && data.media_url) ? 'local' : 'online'
      let run = ''
      try { run = localStorage.getItem(cacheKey) || '' } catch { /* No saved job to resume. */ }
      update({ study: data, source, loading: false, cacheBusy: Boolean(run) })
      if (run) void pollCache(run, signal)
      if (source === 'online') void connectOnline()
      else if (data.playback_needs_preparation && !run) void downloadLocalVideo()
    } catch (error) {
      if (!signal.aborted) update({ error: videoStudyError(error, '加载失败，请稍后刷新'), loading: false })
    }
  }

  let captionUrl = ''
  async function exportCaptions() {
    const signal = lifetime?.signal
    if (!signal || signal.aborted) return
    try {
      const { data } = await api.get<Blob>(`${endpoint}/subtitles.vtt`, { responseType: 'blob', signal })
      if (signal.aborted) return
      if (captionUrl) URL.revokeObjectURL(captionUrl)
      captionUrl = URL.createObjectURL(data)
      const anchor = document.createElement('a')
      anchor.href = captionUrl
      anchor.download = `${id}.vtt`
      anchor.click()
    } catch (error) {
      if (!signal.aborted) update({ error: videoStudyError(error, '字幕导出失败') })
    }
  }

  function start() {
    const controller = new AbortController()
    lifetime = controller
    update({ loading: true, error: '' })
    window.addEventListener('pagehide', flushPosition)
    void load(controller.signal)
    assetsTimer = setTimeout(() => void refreshAssets(controller.signal), assetsDelay)
    return () => {
      controller.abort()
      connection?.abort()
      clearTimeout(assetsTimer)
      clearTimeout(cacheTimer)
      window.removeEventListener('pagehide', flushPosition)
      releasePlayback()
      if (captionUrl) URL.revokeObjectURL(captionUrl)
    }
  }

  return {
    start,
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      subscribers.add(listener)
      return () => { subscribers.delete(listener) }
    },
    seek, sync, setMedia, changeSource, changeQuality, connectOnline, downloadLocalVideo, exportCaptions,
    mediaError() {
      if (snapshot.connecting) return
      if (snapshot.source === 'online' && snapshot.online?.direct === true) {
        resume = { time: snapshot.media?.currentTime ?? snapshot.current, playing: Boolean(snapshot.media && !snapshot.media.paused) }
        void connectOnline(false, true)
        return
      }
      update({ error: '视频加载失败，可在「播放」菜单重新连接或切换来源' })
    },
    togglePlay() {
      const media = snapshot.media
      if (!media) return
      if (media.paused) void media.play().catch(() => { if (snapshot.media === media) update({ error: '请点击播放器开始播放' }) })
      else media.pause()
    },
  }
}
