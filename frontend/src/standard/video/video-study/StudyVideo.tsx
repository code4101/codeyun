import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { CommentsTool } from './CommentsTool'
import { DirectVideo } from './DirectVideo'
import type { StudyDockModel } from './VideoStudyDock'
import { activeSeekFragment } from './seekFragments'
import { subtitleStageLabels } from './subtitleStage'
import { setVideoCaptions } from './videoCaptions'
import { createStudyVideoSession } from './studyVideoSession'
import { isLocalStudy } from './studyVideoTypes'
import type { Segment } from './transcriptParagraphs'
import { useVideoKeyframes } from './useVideoKeyframes'

interface StudyVideoProps {
  id: string
  owner: string
  updateDock: (model: StudyDockModel) => void
  surfaces: { player: HTMLElement | null; comments: HTMLElement | null }
  positions: Readonly<Record<string, number>>
  savePosition: (id: string, seconds: number) => void
  openResource: (id: string) => void
}

function currentSentence(segments: readonly Segment[], time: number) {
  let start = 0
  let end = segments.length
  while (start < end) {
    const middle = (start + end) >>> 1
    if (segments[middle]!.start <= time) start = middle + 1
    else end = middle
  }
  const last = segments[start - 1]
  return last && time < last.end ? start - 1 : -1
}

function localCaptionHint(source: string) {
  if (source.startsWith('ocr-reviewed')) return '画面字幕逐段校对 · 结合语音时间轴'
  if (source.startsWith('ocr-corrected')) return '画面字幕自动校正 · 保留语音时间轴与原始识别稿'
  return '本机语音转写 · 时间按语音停顿估计，专有名词可能有误'
}

export function StudyVideo({ id, owner, updateDock, surfaces, positions, savePosition, openResource }: StudyVideoProps) {
  const session = useState(() => createStudyVideoSession(id, owner, savePosition))[0]
  const { study, media, online, source, loading, connecting, current, error, status, cacheBusy } =
    useSyncExternalStore(session.subscribe, session.getSnapshot)
  const local = isLocalStudy(id)
  const captionKey = `codeyun.video-study.captions:${owner}:${id}`
  const [captions, setCaptions] = useState(() => {
    try { return localStorage.getItem(captionKey) === 'on' } catch { return false }
  })
  const frames = useVideoKeyframes(id, media)
  const activeSentence = currentSentence(study?.segments ?? [], current)
  const activeFragment = activeSeekFragment(study?.segments[activeSentence], current)
  const actions = useRef({ removeFrame: frames.remove, openResource })
  actions.current = { removeFrame: frames.remove, openResource }

  useEffect(session.start, [session])
  useEffect(() => { if (media && study?.segments) setVideoCaptions(media, study.segments, captions) },
    [media, study?.segments, captions])

  function toggleCaptions(enabled: boolean) {
    setCaptions(enabled)
    try { localStorage.setItem(captionKey, enabled ? 'on' : 'off') } catch { /* Captions remain usable. */ }
  }

  useEffect(() => {
    updateDock({
      id, positions, study, cacheBusy, activeSentence, activeFragment, frames: frames.items, seek: session.seek,
      openResource: videoId => actions.current.openResource(videoId),
      deleteFrame: frame => { void actions.current.removeFrame(frame) },
      onCommand(command) {
        switch (command) {
          case 'original':
            if (study?.source_url) window.open(study.source_url, '_blank', 'noopener,noreferrer')
            break
          case 'download': void session.downloadLocalVideo(); break
          case 'export': void session.exportCaptions(); break
          case 'online': case 'local': session.changeSource(command); break
          case 'reconnect': void session.connectOnline(true); break
          case 'play': session.togglePlay(); break
        }
      },
    })
  }, [updateDock, id, positions, study, cacheBusy, activeSentence, activeFragment, frames.items, session])

  const src = source === 'online' ? (online && (online.url || 'dash')) : study?.media_url
  const qualities = online?.qualities || []
  return <>
    {surfaces.player && createPortal(<>
      {error && <p className="study-error" role="alert">{error}</p>}
      {loading && <p className="study-status" role="status">正在读取视频…</p>}
      {study && <section className="study-player">
        <h1 className="video-subtitle-title" data-subtitle-stage={study.subtitle_stage}
          title={subtitleStageLabels[study.subtitle_stage]}>{study.title}</h1>
        <div className="study-source-picker">
          {!local && <>
            <label>视频来源 <select value={source} aria-label="视频来源"
              onChange={event => session.changeSource(event.target.value === 'local' ? 'local' : 'online')}>
              <option value="online">B 站直连</option>
              {study.media_url && <option value="local">本地视频</option>}
            </select></label>
            {source === 'online' && qualities.length > 0 && <label>清晰度 <select value={online?.quality}
              aria-label="视频清晰度" disabled={connecting} onChange={event => session.changeQuality(Number(event.target.value))}>
              {qualities.map(quality => <option key={quality.id} value={quality.id}>{quality.label}</option>)}
            </select></label>}
            {source === 'online' && <button type="button" disabled={connecting} onClick={() => void session.connectOnline(true)}>重新连接</button>}
          </>}
          <button type="button" aria-label="保存图片" disabled={frames.busy || !frames.canCapture}
            onClick={() => void frames.save()}>{frames.busy ? '保存中…' : frames.saved ? '已保存' : '保存图片'}</button>
        </div>
        {frames.error && <p className="study-error" role="alert">{frames.error}</p>}
        {local && !id.startsWith('titan-') && <p className="study-hint">{localCaptionHint(study.subtitle_source)}</p>}
        {connecting && <p className="study-hint" role="status">正在连接 B 站视频…</p>}
        {study.playback_needs_preparation && <p className="study-hint" role="status">
          {cacheBusy ? <span>正在准备网页播放…</span>
            : <button type="button" onClick={() => void session.downloadLocalVideo()}>重试准备播放</button>}
        </p>}
        {status && <p className="study-hint" role="status">{status}</p>}
        {src && <DirectVideo key={`${source}:${src}:${online?.quality ?? ''}`}
          src={src} videoId={id} ownerId={owner} captions={captions} manifest={source === 'online' ? online?.manifest : undefined}
          onReady={session.setMedia} onTime={session.sync} onError={session.mediaError} onCaptions={toggleCaptions} />}
      </section>}
    </>, surfaces.player)}
    {surfaces.comments && createPortal(
      local ? <p className="study-hint">本地课程暂无评论</p> : study && <CommentsTool id={id} seek={session.seek} />,
      surfaces.comments,
    )}
  </>
}
