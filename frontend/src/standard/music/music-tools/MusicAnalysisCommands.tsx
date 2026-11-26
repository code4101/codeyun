import React, { useState, type ReactNode } from 'react'
import type { MusicSeparationEngine, MusicTaskPayload, MultitrackLibrarySource } from '@/api/musicTools'
import './musicAnalysisCommands.css'

type FeaturedWork = NonNullable<MultitrackLibrarySource['featured_works']>[number] & {
  key: string
  sourceName: string
  sourceUrl: string
}

export interface MusicAnalysisCommandsProps {
  mode: 'separate' | 'humming' | 'multitrack'
  changeMode: (mode: MusicAnalysisCommandsProps['mode']) => void
  task: MusicTaskPayload | null
  separation: {
    filename?: string
    engine: MusicSeparationEngine
    sixStemAvailable: boolean
    canReparse: boolean
    reparsing: boolean
    selectFile: (event: Event) => void
    changeEngine: (engine: MusicSeparationEngine) => void
    start: () => void
    reparse: () => void
  }
  humming: {
    filename?: string
    preview: string
    tempo: number
    beats: number
    canRecord: boolean
    recording: boolean
    recordingStarting: boolean
    selectFile: (event: Event) => void
    changeTempo: (tempo: number) => void
    changeBeats: (beats: number) => void
    toggleRecording: () => void
    transcribe: () => void
  }
  multitrack: {
    filename?: string
    url: string
    sourceId: string
    importing: boolean
    sources: readonly MultitrackLibrarySource[]
    works: readonly FeaturedWork[]
    workKey: string
    selected: FeaturedWork | null
    importHint: string
    steps: readonly string[]
    selectFile: (event: Event) => void
    changeUrl: (url: string) => void
    changeSource: (id: string) => void
    importZip: () => void
    selectWork: (key: string) => void
    copyStudy: () => void
    openSource: () => void
  }
}

const modes = [['separate', '分轨'], ['humming', '哼唱转谱'], ['multitrack', '真实分轨 ZIP']] as const

function FilePicker({ value, accept, onChange, extraClass = '' }: {
  value: string; accept: string; onChange: (event: Event) => void; extraClass?: string
}) {
  return <label className={`file-picker command-file ${extraClass}`}>
    <input type="file" accept={accept} onChange={event => onChange(event.nativeEvent)} />
    <span>{value}</span>
  </label>
}

function CommandButton({ children, onClick, disabled, busy, tone = 'default', title }: {
  children: ReactNode; onClick: () => void; disabled?: boolean; busy?: boolean; tone?: 'default' | 'primary' | 'danger'; title?: string
}) {
  return <button type="button" className="command-button" data-tone={tone} disabled={disabled || busy} aria-busy={busy || undefined}
    title={title} onClick={onClick}>
    {busy && <span className="command-spinner" aria-hidden="true" />}{children}
  </button>
}

function NumberField({ label, min, max, value, className, change }: {
  label: string; min: number; max: number; value: number; className: string; change: (value: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  return <div className={`command-number ${className}`}>
    <input type="number" aria-label={label} title={label} min={min} max={max} step={1} value={draft ?? value}
      onChange={event => {
        setDraft(event.currentTarget.value)
        const next = event.currentTarget.valueAsNumber
        if (Number.isInteger(next) && next >= min && next <= max) change(next)
      }} onBlur={event => {
        const next = event.currentTarget.valueAsNumber
        if (Number.isFinite(next)) change(Math.min(max, Math.max(min, Math.round(next))))
        setDraft(null)
      }} />
    <div className="command-number-steps">
      <button type="button" aria-label={`增加${label}`} disabled={value >= max} onClick={() => change(value + 1)}><span aria-hidden="true" /></button>
      <button type="button" aria-label={`减少${label}`} disabled={value <= min} onClick={() => change(value - 1)}><span aria-hidden="true" /></button>
    </div>
  </div>
}

function MultitrackCatalog({ options }: { options: MusicAnalysisCommandsProps['multitrack'] }) {
  const { sources, works, workKey, selected, importHint, steps, selectWork, copyStudy, openSource } = options
  return <section className="multitrack-source-panel">
    <div className="multitrack-source-head">
      <strong>真实分轨素材来源</strong>
      <span>优先选完整真实歌曲；需要听清单件乐器时，再用独奏轨/古典数据集。</span>
    </div>
    <div className="multitrack-source-list">
      {sources.map(source => <a key={source.id} className="multitrack-source-card" href={source.url} target="_blank" rel="noreferrer">
        <span>{source.kind}</span><strong>{source.name}</strong>{source.fit && <em>{source.fit}</em>}<p>{source.import_hint}</p>
      </a>)}
    </div>
    {works.length > 0 && <div className="multitrack-work-list">
      <div className="multitrack-work-title">推荐先听</div>
      {works.map(work => <div key={work.key} className={`multitrack-work-item${workKey === work.key ? ' active' : ''}`}
        role="button" tabIndex={0} onClick={() => selectWork(work.key)}
        onKeyDown={event => {
          if (event.target !== event.currentTarget || (event.key !== 'Enter' && event.key !== ' ')) return
          event.preventDefault()
          selectWork(work.key)
        }}>
        <div className="multitrack-work-main"><span>{work.level}</span><strong>{work.title}</strong><em>{work.focus}</em></div>
        <div className="multitrack-work-instruments">
          {work.instruments.map(instrument => <span key={instrument}>{instrument}</span>)}
        </div>
        <p>{work.why}</p><p>{work.study}</p><p className="style-bridge">{work.style_bridge}</p>
        <a href={work.sourceUrl} target="_blank" rel="noreferrer" onClick={event => event.stopPropagation()}>{work.sourceName}</a>
      </div>)}
    </div>}
    {selected && <div className="multitrack-study-panel">
      <div className="multitrack-study-head">
        <div><span>{selected.sourceName}</span><strong>{selected.title}</strong></div>
        <div className="multitrack-study-actions">
          <button type="button" onClick={copyStudy}>复制学习清单</button>
          <button type="button" onClick={openSource}>打开下载页</button>
        </div>
      </div>
      <div className="multitrack-study-grid">
        {([['为什么选', selected.why], ['导入方式', importHint], ['拆听顺序', selected.study], ['风格迁移', selected.style_bridge]])
          .map(([label, detail]) => <div key={label}><span>{label}</span><p>{detail}</p></div>)}
      </div>
      <div className="multitrack-study-steps">{steps.map(step => <span key={step}>{step}</span>)}</div>
    </div>}
  </section>
}

export function MusicAnalysisCommands({ mode, changeMode, task, separation, humming, multitrack }: MusicAnalysisCommandsProps) {
  const running = Boolean(task?.running)
  return <>
    <section className="command-bar">
      <div className="command-mode" role="group" aria-label="解析模式">
        {modes.map(([key, label]) => <button key={key} type="button" className={mode === key ? 'active' : ''}
          aria-pressed={mode === key} onClick={() => changeMode(key)}>{label}</button>)}
      </div>
      <div key={mode} className="command-fields">
        {mode === 'separate' ? <>
          <FilePicker value={separation.filename || '选择音频或视频文件'}
            accept="audio/*,video/mp4,video/x-m4v,video/quicktime,video/webm,video/x-matroska,video/x-msvideo" onChange={separation.selectFile} />
          <select className="engine-select" value={separation.engine} aria-label="分离模式" title="分离模式" disabled={running}
            onChange={event => separation.changeEngine(event.currentTarget.value as MusicSeparationEngine)}>
            <option value="demucs">四轨分离</option>
            <option value="audio_separator_6s" disabled={!separation.sixStemAvailable}>六轨细分</option>
          </select>
          <CommandButton tone="primary" disabled={!separation.filename} busy={running} onClick={separation.start}>分离音轨</CommandButton>
          <CommandButton disabled={!separation.canReparse || running} busy={separation.reparsing}
            title="保留原始文件，清掉旧分轨和旧谱面后重新解析" onClick={separation.reparse}>重新解析</CommandButton>
        </> : mode === 'humming' ? <>
          <CommandButton tone={humming.recording ? 'danger' : 'default'} disabled={running || !humming.canRecord}
            busy={humming.recordingStarting} onClick={humming.toggleRecording}>
            <svg className="command-microphone" aria-hidden="true" viewBox="0 0 16 16">
              <rect x="6" y="1" width="4" height="9" rx="2" />
              <path d="M3 7a5 5 0 0 0 10 0M8 12v3m-3 0h6" />
            </svg>{humming.recording ? '停止录音' : '录音'}
          </CommandButton>
          <FilePicker value={humming.filename || (humming.preview ? '已录制一段哼唱' : '选择哼唱音频')} extraClass="humming-picker"
            accept="audio/*,video/webm,video/mp4,video/quicktime" onChange={humming.selectFile} />
          <NumberField label="BPM" className="tempo-input" min={40} max={240} value={humming.tempo} change={humming.changeTempo} />
          <NumberField label="每小节拍数" className="beats-input" min={2} max={12} value={humming.beats} change={humming.changeBeats} />
          <CommandButton tone="primary" disabled={!humming.filename || humming.recording} busy={running}
            onClick={humming.transcribe}>生成主旋律</CommandButton>
          {humming.preview && <audio className="recording-preview" src={humming.preview} controls />}
        </> : <>
          <FilePicker value={multitrack.filename || '选择真实分轨 ZIP'} accept=".zip,application/zip,application/x-zip-compressed"
            onChange={multitrack.selectFile} />
          <div className="multitrack-url-input">
            <input type="text" aria-label="ZIP 直链" placeholder="或粘贴 ZIP 直链" value={multitrack.url}
              onChange={event => multitrack.changeUrl(event.currentTarget.value)} />
            {multitrack.url && <button type="button" aria-label="清除 ZIP 直链" onClick={() => multitrack.changeUrl('')}>×</button>}
          </div>
          <select className="engine-select multitrack-source-select" aria-label="素材来源" title="素材来源" value={multitrack.sourceId}
            onChange={event => multitrack.changeSource(event.currentTarget.value)}>
            <option value="">手动下载的分轨包</option>
            {multitrack.sources.map(source => <option key={source.id} value={source.id}>{source.name}</option>)}
          </select>
          <CommandButton tone="primary" disabled={!multitrack.filename && !multitrack.url.trim()} busy={multitrack.importing}
            onClick={multitrack.importZip}>导入试听</CommandButton>
        </>}
      </div>
    </section>
    {mode === 'multitrack' && <MultitrackCatalog options={multitrack} />}
    {task && <div className="task-alert" data-tone={task.status} role="alert">
      {task.status === 'failed' ? task.error || task.message : task.message}
    </div>}
  </>
}
