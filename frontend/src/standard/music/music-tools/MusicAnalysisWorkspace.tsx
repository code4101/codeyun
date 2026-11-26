import React, { memo, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { MusicJob, MusicToolInfo } from '@/api/musicTools'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import '@/directives/contextMenu.css'
import { MusicAnalysisCommands } from './MusicAnalysisCommands'
import { MusicAnalysisPlayer } from './MusicAnalysisPlayer'
import { MusicCreativePanel } from './MusicCreativePanel'
import { MusicScorePanel } from './MusicScorePanel'
import { createMusicAnalysisWorkspace, formatMusicJobDate, musicJobStatusText, type MusicCommandMode } from './musicAnalysisController'
import './musicAnalysisWorkspace.css'

type Workspace = ReturnType<typeof createMusicAnalysisWorkspace>
const Commands = memo(MusicAnalysisCommands)
const Player = memo(MusicAnalysisPlayer)
const CreativePanel = memo(MusicCreativePanel)
const ScorePanel = memo(MusicScorePanel)

const MusicHistory = memo(function MusicHistory({ history, selectedJobId, selectJob, requestRename }: {
  history: MusicJob[]
  selectedJobId: string
  selectJob: Workspace['selectJob']
  requestRename: (job: MusicJob) => void
}) {
  const list = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (list.current) return registerContextMenuSurface(list.current, { selector: '.history-item' })
  }, [])
  return (
    <section className="history-pane" aria-label="解析历史">
      <header><div className="pane-title">解析历史</div></header>
      <div className="history-list" ref={list}>
        {!history.length && <div className="history-empty">暂无历史</div>}
        {history.map(job => (
          <button key={job.job_id} type="button" className={`history-item${job.job_id === selectedJobId ? ' active' : ''}`}
            title={job.error || job.task_message || job.filename}
            onClick={() => void selectJob(job)}
            onContextMenu={event => { event.preventDefault(); requestRename(job) }}>
            <span className="history-name">{job.filename}</span>
            <span className="history-meta">{musicJobStatusText(job.status)} · {formatMusicJobDate(job.updated_at || job.created_at)}</span>
          </button>
        ))}
      </div>
    </section>
  )
})

function RenameHistoryDialog({ job, workspace, close }: { job: MusicJob; workspace: Workspace; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const nameInput = useRef<HTMLInputElement>(null)
  const headingId = useId()
  const descriptionId = useId()
  const [name, setName] = useState(job.filename)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    nameInput.current?.focus()
    return () => element?.close()
  }, [])

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (savingRef.current) return
    if (!name.trim()) {
      setError('名称不能为空')
      return
    }
    savingRef.current = true
    setSaving(true)
    try {
      await workspace.renameHistoryJob(job.job_id, name)
      close()
    } catch (error) {
      console.error(error)
      const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : '重命名失败')
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  return (
    <dialog ref={dialog} className="music-history-rename" aria-labelledby={headingId} aria-describedby={descriptionId}
      onCancel={event => { event.preventDefault(); if (!savingRef.current) close() }}>
      <form onSubmit={submit}>
        <header>
          <h2 id={headingId}>重命名解析历史</h2>
          <button type="button" className="music-dialog-close" aria-label="关闭" disabled={saving} onClick={close}>×</button>
        </header>
        <div className="music-dialog-body">
          <p id={descriptionId}>给这条解析历史起一个更容易识别的名字</p>
          <input ref={nameInput} aria-label="解析历史名称" value={name} aria-invalid={Boolean(error)}
            disabled={saving} onChange={event => { setName(event.currentTarget.value); setError('') }} />
          <div className="music-dialog-error" role={error ? 'alert' : undefined}>{error}</div>
        </div>
        <footer>
          <button type="button" disabled={saving} onClick={close}>取消</button>
          <button type="submit" disabled={saving}>保存</button>
        </footer>
      </form>
    </dialog>
  )
}

function MusicAnalysisView({ workspace, active }: { workspace: Workspace; active: boolean }) {
  const { command, player, history, selectedJobId, manualCopyText, hasPianoTrack, notice } =
    useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const [renameTarget, setRenameTarget] = useState<MusicJob | null>(null)
  if (!active) return null

  return (
    <div className="music-analysis-host">
      <div className="music-command-host"><Commands {...command} /></div>
      <section className="workspace-layout">
        <MusicHistory history={history} selectedJobId={selectedJobId} selectJob={workspace.selectJob}
          requestRename={setRenameTarget} />
        {player.files.length ? (
          <section className="workspace">
            <div className="music-player-host"><Player {...player} /></div>
            <div className="music-creative-host">
              <CreativePanel workspace={workspace.creativeWorkspace} manualCopyText={manualCopyText}
                copyPrompt={workspace.copyPrompt} clearManualCopy={workspace.clearManualCopy} formatDate={formatMusicJobDate} />
            </div>
            <div className="music-score-host"><ScorePanel workspace={workspace.scoreWorkspace} hasPianoTrack={hasPianoTrack} /></div>
          </section>
        ) : (
          <section className="empty-state">
            <div className="empty-title">上传音频或视频后开始分轨</div>
            <div className="empty-text">解析完成后会保存到历史，刷新页面也可以继续试听。</div>
          </section>
        )}
      </section>
      {notice && <div className="music-workspace-notice" data-tone={notice.tone} role={notice.tone === 'error' ? 'alert' : 'status'}>
        {notice.message}
      </div>}
      {renameTarget && <RenameHistoryDialog key={renameTarget.job_id} job={renameTarget} workspace={workspace}
        close={() => setRenameTarget(null)} />}
    </div>
  )
}

export function MusicAnalysisWorkspace({ initialMode, toolInfo, active }: {
  initialMode: MusicCommandMode
  toolInfo: MusicToolInfo | null
  active: boolean
}) {
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  useEffect(() => {
    const next = createMusicAnalysisWorkspace(initialMode)
    next.start()
    setWorkspace(next)
    return next.dispose
  }, [initialMode])

  useLayoutEffect(() => workspace?.setToolInfo(toolInfo), [workspace, toolInfo])

  return workspace && <MusicAnalysisView workspace={workspace} active={active} />
}
