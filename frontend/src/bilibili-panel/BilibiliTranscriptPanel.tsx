import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import axios from 'axios'
import api, { setContextSessionToken } from '@/api'
import { PANEL_AUTH_MESSAGE, PANEL_LOGIN_PARAM, persistSessionTokens } from '@/api/authSession'
import TranscriptTool from '@/standard/video/video-study/TranscriptTool'
import { activeSeekFragment } from '@/standard/video/video-study/seekFragments'
import type { VideoStudy } from '@/standard/video/video-study/studyVideoTypes'
import { useKeyframeLibrary } from '@/standard/video/video-study/useVideoKeyframes'
import {
  BILI_PANEL_CHANNEL, BILI_PANEL_VERSION, currentSentenceIndex, isHostMessage, readPanelParams,
  studyPollDelay, type BiliPanelMessage,
} from './bridge'

function statusOf(error: unknown) {
  return axios.isAxiosError(error) ? error.response?.status : undefined
}

function responseDetail(error: unknown, fallback: string) {
  const detail = axios.isAxiosError(error) ? (error.response?.data as { detail?: unknown } | undefined)?.detail : undefined
  if (typeof detail === 'string' && detail) return detail
  if (error instanceof Error && error.message) return error.message
  return fallback
}

function wait(milliseconds: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal.aborted) { reject(new DOMException('Aborted', 'AbortError')); return }
    const abort = () => {
      clearTimeout(timer)
      reject(new DOMException('Aborted', 'AbortError'))
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort)
      resolve()
    }, milliseconds)
    signal.addEventListener('abort', abort, { once: true })
  })
}

function StateView({ title, detail, actionLabel, onAction, busy, secondaryLabel, onSecondary }: {
  title: string
  detail?: string
  actionLabel?: string
  onAction?: () => void
  busy?: boolean
  secondaryLabel?: string
  onSecondary?: () => void
}) {
  return <div className="bili-panel-state">
    <strong>{title}</strong>
    {detail && <p>{detail}</p>}
    {(actionLabel || secondaryLabel) && <div className="bili-panel-actions">
      {actionLabel && <button type="button" disabled={busy} onClick={onAction}>{busy ? '处理中…' : actionLabel}</button>}
      {secondaryLabel && <button type="button" className="secondary" onClick={onSecondary}>{secondaryLabel}</button>}
    </div>}
  </div>
}

export default function BilibiliTranscriptPanel() {
  const [params] = useState(() => readPanelParams(window.location.search))
  const { hostOrigin } = params
  const [videoId, setVideoId] = useState(params.videoId)
  const [time, setTime] = useState(0)
  const [study, setStudy] = useState<VideoStudy | null>(null)
  const [loading, setLoading] = useState(true)
  const [loginRequired, setLoginRequired] = useState(false)
  const [missing, setMissing] = useState(false)
  const [error, setError] = useState('')
  const [importing, setImporting] = useState(false)
  const [importMessage, setImportMessage] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const importAbort = useRef<AbortController | null>(null)
  const timeRef = useRef(0)
  const playingRef = useRef(false)
  const frameRequests = useRef(new Map<string, {
    resolve: (frame: { time: number; image: string }) => void
    reject: (reason: Error) => void
    timer: ReturnType<typeof setTimeout>
  }>())
  const frameSequence = useRef(0)
  const [capturingFrame, setCapturingFrame] = useState(false)
  const [captureError, setCaptureError] = useState('')
  const keyframes = useKeyframeLibrary(videoId, Boolean(videoId && study?.subtitle_status === 'ready'))

  const postToHost = useCallback((message: BiliPanelMessage) => {
    if (window.parent === window) return
    window.parent.postMessage({
      channel: BILI_PANEL_CHANNEL,
      version: BILI_PANEL_VERSION,
      ...message,
    }, hostOrigin || '*')
  }, [hostOrigin])

  useEffect(() => {
    function onMessage(event: MessageEvent) {
      if (event.source !== window.parent) return
      if (hostOrigin && event.origin !== hostOrigin) return
      if (!isHostMessage(event.data)) return
      const message = event.data
      if (message.type === 'frame' || message.type === 'frame-error') {
        const pending = frameRequests.current.get(message.requestId)
        if (!pending) return
        frameRequests.current.delete(message.requestId)
        clearTimeout(pending.timer)
        if (message.type === 'frame') pending.resolve({ time: message.time, image: message.image })
        else pending.reject(new Error(message.message))
        return
      }
      if (message.type === 'time') {
        const nextTime = Math.max(0, message.time)
        timeRef.current = nextTime
        if (typeof message.paused === 'boolean') playingRef.current = !message.paused
        setTime(nextTime)
      } else if (message.type === 'video') {
        setVideoId(message.videoId)
        timeRef.current = 0
        playingRef.current = false
        setTime(0)
      } else if (message.type === 'state') {
        setVideoId(message.videoId)
        const nextTime = Math.max(0, message.time)
        timeRef.current = nextTime
        if (typeof message.paused === 'boolean') playingRef.current = !message.paused
        setTime(nextTime)
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [hostOrigin])

  useEffect(() => () => {
    for (const pending of frameRequests.current.values()) {
      clearTimeout(pending.timer)
      pending.reject(new Error('面板已关闭'))
    }
    frameRequests.current.clear()
  }, [])

  useEffect(() => {
    postToHost({ type: 'ready' })
    postToHost({ type: 'request-state' })
  }, [postToHost])

  useEffect(() => {
    function onPanelAuth(event: MessageEvent) {
      if (event.origin !== window.location.origin) return
      const message = event.data as { type?: unknown; token?: unknown; refreshToken?: unknown } | null
      if (!message || typeof message !== 'object' || message.type !== PANEL_AUTH_MESSAGE) return
      if (typeof message.token !== 'string' || !message.token) return
      const refreshToken = typeof message.refreshToken === 'string' && message.refreshToken ? message.refreshToken : null
      setContextSessionToken(message.token)
      try {
        persistSessionTokens(message.token, refreshToken)
      } catch { /* The in-memory token still authenticates this panel. */ }
      setLoginRequired(false)
      setError('')
      setReloadToken(value => value + 1)
    }
    window.addEventListener('message', onPanelAuth)
    return () => window.removeEventListener('message', onPanelAuth)
  }, [])

  useEffect(() => {
    if (!videoId) { setLoading(false); return }
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let loaded = false
    const controller = new AbortController()
    setLoading(true)
    setStudy(null)
    setMissing(false)
    setError('')
    setLoginRequired(false)

    async function loadStudy(first: boolean) {
      try {
        const { data } = await api.get<VideoStudy>(`/video-study/${encodeURIComponent(videoId)}`, {
          signal: controller.signal,
          params: { playing: playingRef.current, position: timeRef.current },
        })
        if (cancelled) return
        loaded = true
        setStudy(data)
        setMissing(false)
        setLoading(false)
        setLoginRequired(false)
        setError('')
        const delay = studyPollDelay(data, playingRef.current)
        if (delay) timer = setTimeout(() => void loadStudy(false), delay)
      } catch (cause) {
        if (cancelled) return
        const status = statusOf(cause)
        if (status === 401) {
          setLoginRequired(true)
          setLoading(false)
          return
        }
        if (status === 404) {
          if (!loaded) {
            setMissing(true)
            setStudy(null)
            setLoading(false)
          }
          return
        }
        if (first || !loaded) {
          setError(responseDetail(cause, '无法连接 CodeYun，请确认本地服务已启动'))
          setLoading(false)
        } else {
          timer = setTimeout(() => void loadStudy(false), 4_000)
        }
      }
    }

    void loadStudy(true)
    return () => {
      cancelled = true
      controller.abort()
      if (timer) clearTimeout(timer)
    }
  }, [videoId, reloadToken])

  useEffect(() => {
    importAbort.current?.abort()
    importAbort.current = null
    setImporting(false)
    setImportMessage('')
  }, [videoId])

  useEffect(() => () => importAbort.current?.abort(), [])

  const importVideo = useCallback(async () => {
    if (!videoId || importing) return
    importAbort.current?.abort()
    const controller = new AbortController()
    importAbort.current = controller
    setImporting(true)
    setError('')
    setImportMessage('正在提交导入…')
    try {
      const { data } = await api.post('/video-study/imports', {
        url: `https://www.bilibili.com/video/${videoId}/`,
      }, { signal: controller.signal })
      const runId = String(data?.id || '')
      if (!runId) throw new Error('导入任务缺少运行 ID')
      while (!controller.signal.aborted) {
        const { data: run } = await api.get(`/video-study/imports/${encodeURIComponent(runId)}`, { signal: controller.signal })
        if (run.status === 'succeeded') {
          if (controller.signal.aborted) return
          setImporting(false)
          setImportMessage('')
          setReloadToken(value => value + 1)
          return
        }
        if (['failed', 'cancelled', 'interrupted'].includes(run.status)) {
          throw new Error(run.error || run.message || '导入失败')
        }
        setImportMessage(run.stage === 'waiting-resource' ? '正在等待导入…' : run.message || '正在读取视频信息…')
        await wait(2_500, controller.signal)
      }
    } catch (cause) {
      if (controller.signal.aborted) return
      setImporting(false)
      setImportMessage('')
      setError(responseDetail(cause, '导入失败，请稍后重试'))
    }
  }, [videoId, importing])

  const seek = useCallback((seconds: number) => {
    timeRef.current = seconds
    setTime(seconds)
    postToHost({ type: 'seek', time: seconds })
  }, [postToHost])

  function captureFrame() {
    return new Promise<{ time: number; image: string }>((resolve, reject) => {
      if (window.parent === window) { reject(new Error('请在 B 站视频页的字幕面板中保存画面')); return }
      const requestId = `${Date.now().toString(36)}-${++frameSequence.current}`
      const timer = setTimeout(() => {
        if (!frameRequests.current.delete(requestId)) return
        reject(new Error('未收到视频画面，请确认 B 站视频已加载后重试'))
      }, 8000)
      frameRequests.current.set(requestId, { resolve, reject, timer })
      postToHost({ type: 'capture-frame', requestId })
    })
  }

  async function saveFrame() {
    if (!videoId || capturingFrame || keyframes.busy) return
    setCaptureError('')
    setCapturingFrame(true)
    try {
      const captured = await captureFrame()
      await keyframes.create(() => captured)
    } catch (cause) {
      setCaptureError(cause instanceof Error && cause.message ? cause.message : '保存画面失败，请稍后重试')
    } finally {
      setCapturingFrame(false)
    }
  }

  const retry = useCallback(() => setReloadToken(value => value + 1), [])
  const openLogin = useCallback(() => {
    const url = new URL('/login', window.location.origin)
    url.searchParams.set(PANEL_LOGIN_PARAM, '1')
    window.open(url.toString(), '_blank')
  }, [])
  const segments = study?.segments ?? []
  const currentSentence = useMemo(() => currentSentenceIndex(segments, time), [segments, time])
  const currentFragment = useMemo(() => activeSeekFragment(segments[currentSentence], time),
    [segments, currentSentence, time])

  let content: React.ReactNode
  if (!videoId) {
    content = <StateView title="未识别视频" detail="请从 B 站视频页打开字幕面板。" />
  } else if (loginRequired) {
    content = <StateView title="请先登录 CodeYun" detail="字幕按 CodeYun 账号保存在本机，登录后会自动同步并加载当前视频字幕。"
      actionLabel="打开登录页" onAction={openLogin} secondaryLabel="登录后重新加载" onSecondary={retry} />
  } else if (loading && !study && !missing) {
    content = <StateView title="正在读取字幕…" />
  } else if (missing) {
    content = importing
      ? <StateView title="正在导入视频" detail={importMessage || '正在读取视频信息…'} />
      : <StateView title="视频尚未加入 CodeYun" detail={error || `导入后会生成并保存 ${videoId} 的字幕。`}
        actionLabel="导入并生成字幕" onAction={() => void importVideo()} />
  } else if (error && !study) {
    content = <StateView title="无法连接 CodeYun" detail={error} actionLabel="重试" onAction={retry} />
  } else if (!study) {
    content = <StateView title="没有读取到视频信息" actionLabel="重试" onAction={retry} />
  } else if (study.subtitle_status === 'ready' && segments.length > 0) {
    content = <TranscriptTool key={videoId} videoId={videoId} segments={segments}
      subtitleStatus={study.subtitle_status} subtitleStage={study.subtitle_stage}
      currentSentence={currentSentence} currentFragment={currentFragment} editable active frames={keyframes.items}
      frameSave={{ busy: capturingFrame || keyframes.busy, saved: keyframes.saved,
        error: captureError || keyframes.error, save: () => void saveFrame() }}
      onSeek={seek} onDeleteFrame={frame => { void keyframes.remove(frame) }} />
  } else if (importing) {
    content = <StateView title="正在生成字幕" detail={importMessage || '正在读取视频信息…'} />
  } else if (['pending', 'catalog', 'processing'].includes(study.subtitle_status)) {
    content = <StateView title="字幕生成中" detail={error || `CodeYun 正在为 ${videoId} 准备字幕，完成后会自动显示。`} />
  } else if (study.subtitle_status === 'failed') {
    content = <StateView title="字幕生成失败" detail={error || '可以重新提交生成字幕。'}
      actionLabel="重试生成字幕" onAction={() => void importVideo()} />
  } else if (study.subtitle_status === 'unavailable') {
    content = <StateView title="暂无独立字幕" detail={error || 'CodeYun 没有找到这个视频的独立字幕。'}
      actionLabel="重新生成字幕" onAction={() => void importVideo()} />
  } else {
    content = <StateView title="字幕为空" detail={error || '这个视频的字幕内容为空。'}
      actionLabel="重新生成字幕" onAction={() => void importVideo()} />
  }

  return <div className="library-reader-theme-dialog is-reader-theme-standard bili-panel-root">{content}</div>
}
