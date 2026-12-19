import React, { useEffect, useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { BodyCanvas, type BodyCanvasControls } from './BodyCanvas'
import { describeMarks, parseMarks, regionAt, storageKey, views, type BodyMark } from './bodyMap'
import { createUuid } from '@/utils/randomId'
import './legacyBodyMap.css'

function readMarks() {
  try {
    return { marks: parseMarks(localStorage.getItem(storageKey) ?? localStorage.getItem('codeyun.body-map.v1')), error: '' }
  } catch {
    return { marks: [], error: '浏览器存储不可用，请复制标注保留。' }
  }
}

export default function LegacyBodyMap() {
  const viewer = useRef<BodyCanvasControls>(null)
  const [initial] = useState(readMarks)
  const [marks, setMarks] = useState<BodyMark[]>(initial.marks)
  const [selectedId, setSelectedId] = useState(initial.marks[0]?.id ?? '')
  const [message, setMessage] = useState('')
  const [storageError, setStorageError] = useState(initial.error)
  const [summaryOpen, setSummaryOpen] = useState(false)
  const selected = marks.find(mark => mark.id === selectedId)
  const summary = describeMarks(marks)

  function persist(next: BodyMark[]) {
    try { localStorage.setItem(storageKey, JSON.stringify(next)); setStorageError('') }
    catch { setStorageError('自动保存失败，请复制标注保留。') }
  }

  useEffect(() => { if (!initial.error) persist(initial.marks) }, [initial])

  function update(next: BodyMark[]) {
    setMarks(next)
    persist(next)
  }

  function add(point: Pick<BodyMark, 'view' | 'x' | 'y'>) {
    if (marks.length >= 100) { setMessage('最多保留 100 个标注，请先删除不需要的标注。'); return }
    const mark: BodyMark = { ...point, id: createUuid(), radius: 10, region: regionAt(point.view, point.x, point.y), note: '' }
    update([...marks, mark])
    setSelectedId(mark.id)
    setMessage('已添加标注。')
  }

  function edit(changes: Partial<Pick<BodyMark, 'region' | 'radius' | 'note'>>) {
    update(marks.map(mark => mark.id === selectedId ? { ...mark, ...changes } : mark))
  }

  function remove(id: string) {
    const remaining = marks.filter(mark => mark.id !== id)
    update(remaining)
    if (selectedId === id) setSelectedId(remaining[remaining.length - 1]?.id ?? '')
  }

  async function copy() {
    try { await navigator.clipboard.writeText(summary); setMessage('已复制标注。') }
    catch { setSummaryOpen(true); setMessage('请在下方文本框中选中并复制。') }
  }

  return <main className="body-map">
    <header className="page-heading">
      <div><h1>人体模型</h1><p>切换视角、缩放查看，自由添加位置标注。</p></div>
      <span className="model-badge">男性 · 体表示意</span>
    </header>
    <div className="body-layout">
      <BodyCanvas ref={viewer} marks={marks} selectedId={selectedId} add={add} select={setSelectedId} message={setMessage} />
      <aside className="records" aria-label="位置标注">
        <div className="records-title"><h2>我的标注 <span>{marks.length}</span></h2>
          <button type="button" disabled={!marks.length} onClick={() => void copy()}>复制标注</button></div>
        {marks.length === 0 ? <div className="empty-state"><h3>查看与标注</h3>
          <p>选择「点选标注」后，在图上点击位置即可记录，并可调整范围和填写说明。</p></div>
          : <CatalogViewport className="mark-viewport" label="标注列表"><div className="mark-list">
            {marks.map((mark, index) => <button type="button" key={mark.id} aria-pressed={selectedId === mark.id}
              className={`mark-item${selectedId === mark.id ? ' selected' : ''}`}
              onClick={() => { setSelectedId(mark.id); viewer.current?.focusMark(mark) }}>
              <span className="mark-number">{index + 1}</span><span><strong>{mark.region}</strong>
                <small>{views.find(view => view.id === mark.view)?.label} · {mark.note || '暂无说明'}</small></span>
            </button>)}
          </div></CatalogViewport>}
        {selected && <form className="mark-editor" onSubmit={event => event.preventDefault()}>
          <label>位置名称 <small>自动提示，可修改</small><input value={selected.region} maxLength={100} aria-label="位置名称"
            onChange={event => edit({ region: event.target.value })} /></label>
          <label>标注范围<input value={selected.radius} type="range" min={3} max={35} aria-label="标注范围"
            onChange={event => edit({ radius: Number(event.target.value) })} />
            <span className="range-labels"><small>一个点</small><small>一大片</small></span></label>
          <label>补充说明<textarea value={selected.note} rows={3} maxLength={2000} aria-label="补充说明"
            placeholder="填写与这个位置有关的说明……" onChange={event => edit({ note: event.target.value })} /></label>
          <button className="delete-button" type="button" onClick={() => remove(selected.id)}>删除这处标注</button>
        </form>}
        <p className="save-note">{storageError || '标注自动保存在当前浏览器，可复制文字或下载当前视角图片。'}</p>
        {message && <p className="status-message" role="status">{message}</p>}
        {marks.length > 0 && <button type="button" className="text-button" aria-expanded={summaryOpen}
          onClick={() => setSummaryOpen(value => !value)}>{summaryOpen ? '收起文字标注' : '查看文字标注'}</button>}
        {summaryOpen && <textarea className="summary" value={summary} readOnly rows={7} aria-label="文字标注"
          onFocus={event => event.currentTarget.select()} />}
      </aside>
    </div>
  </main>
}
