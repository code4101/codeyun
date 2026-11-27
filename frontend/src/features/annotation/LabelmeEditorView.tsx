import React, { useId, useLayoutEffect, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { useControlledSortable } from '@/utils/useControlledSortable'
import { MAX_ZOOM_PERCENT, MIN_ZOOM_PERCENT, ZOOM_STEP, type EditableShape, type LabelmeEditorController,
  type LabelmeEditorView as EditorView } from './labelmeEditorController'
import '@/directives/contextMenu.css'
import './labelmeEditor.css'

interface Props {
  view: EditorView
  editor: LabelmeEditorController
}

function Button({ children, action, disabled, kind = '', label }: {
  children: ReactNode
  action: () => void
  disabled?: boolean
  kind?: string
  label?: string
}) {
  return <button type="button" className={`labelme-button ${kind}`} disabled={disabled}
    aria-label={label} onClick={action}>{children}</button>
}

export function LabelmeEditorView({ view, editor }: Props) {
  return <section className="annotation-editor-layout" aria-busy={view.loading || undefined}>
    <section className="annotation-stage-panel panel-card">
      <StageToolbar view={view} editor={editor} />
      {view.doc && view.imageUrl ? <Stage view={{ ...view, doc: view.doc }} editor={editor} />
        : <div className="annotation-main-empty">
          <div className="empty-badge subtle">标注面板</div>
          <h3>当前还没有可编辑图片</h3>
          <p>进入一个包含图片的设备目录后，这里会显示当前图片及其 LabelMe 标注内容。</p>
        </div>}
    </section>
    <Inspector view={view} editor={editor} />
    {view.loading && <div className="labelme-loading-mask" role="status" aria-label="正在加载图片" />}
    {view.notice && createPortal(<div className="labelme-editor">
      <div className={`labelme-notice ${view.notice.kind}`} role={view.notice.kind === 'error' ? 'alert' : 'status'}>
        {view.notice.message}
      </div>
    </div>, document.body)}
    {view.dialog && <RenameDialog key={view.dialog.title} request={view.dialog} close={editor.resolveDialog} />}
  </section>
}

function StageToolbar({ view, editor }: Props) {
  const progress = (view.zoom - MIN_ZOOM_PERCENT) / (MAX_ZOOM_PERCENT - MIN_ZOOM_PERCENT) * 100
  return <div className="stage-toolbar">
    <div className="stage-toolbar-main">
      <div className="stage-title-row">
        <div className="stage-title">{view.item.name || '未选择图片'}</div>
        {view.labelme && <span className={`labelme-tag ${view.dirty ? 'warning' : 'success'}`}>{view.dirty ? '未保存' : '已同步'}</span>}
        <Button kind="labelme-link labelme-small rename-image-button"
          disabled={view.renaming || !view.labelme} action={editor.renameCurrentLabelmeItem}>重命名</Button>
      </div>
      <div className="stage-path">{view.item.relativePath || '先选择设备目录与图片'}</div>
      <div className="stage-meta">{view.doc ? `${view.doc.imageWidth} × ${view.doc.imageHeight}` : '--'}</div>
    </div>
    <div className="stage-toolbar-actions">
      <StageHelp />
      <Button disabled={!view.hasPrevious} action={() => editor.openRelativeItem(-1)}>上一张</Button>
      <Button disabled={!view.hasNext} action={() => editor.openRelativeItem(1)}>下一张</Button>
      {view.ocr && <Button disabled={view.ocrLoading} action={editor.rerunCurrentOcr}>重新识别</Button>}
      <Button kind={view.tool === 'draw' ? 'labelme-primary' : ''}
        disabled={!view.doc} action={editor.toggleDrawMode}>{view.tool === 'draw' ? '取消新矩形' : '新矩形'}</Button>
      <Button disabled={!view.selected} action={editor.deleteSelectedShape}>删除选中</Button>
      <Button kind="labelme-link labelme-neutral zoom-fit-button" disabled={!view.doc} action={editor.fitStageToViewport}>适应</Button>
      <label className="zoom-control">
        <span>缩放</span>
        <span className="labelme-zoom-track" style={{ '--labelme-zoom': `${progress}%` } as CSSProperties}>
          <input type="range" min={MIN_ZOOM_PERCENT} max={MAX_ZOOM_PERCENT} step={1} value={view.zoom}
            aria-label="缩放比例" onChange={event => editor.handleZoomSliderChange(event.currentTarget.valueAsNumber)}
            onKeyDown={event => {
              if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return
              event.preventDefault()
              const direction = event.key === 'ArrowRight' || event.key === 'ArrowUp' ? 1 : -1
              editor.handleZoomSliderChange(view.zoom + direction * ZOOM_STEP)
            }} />
        </span>
        <span>{view.zoom}%</span>
      </label>
      {view.labelme && <Button kind="labelme-primary" disabled={!view.doc || !view.dirty || view.saving}
        action={editor.saveCurrentDocument}>保存</Button>}
    </div>
  </div>
}

function StageHelp() {
  const popup = useRef<HTMLDivElement>(null)
  function toggle(event: MouseEvent<HTMLButtonElement>) {
    const element = popup.current
    if (!element) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const width = Math.min(300, window.innerWidth - 24)
    element.style.left = `${Math.max(12, Math.min(window.innerWidth - width - 12, bounds.left + (bounds.width - width) / 2))}px`
    element.style.top = `${bounds.bottom + 8}px`
    element.togglePopover()
  }
  return <>
    <button type="button" className="labelme-button labelme-help-button" aria-label="标注操作说明" onClick={toggle}><span>?</span></button>
    <div ref={popup} className="help-popover" popover="auto">
      <div>1. 用上面的设备和路径定位目录。</div>
      <div>2. 从上方图片列表切换文件。</div>
      <div>3. 点“新矩形”后在图上拖动，或在图上右键后点“新建矩形”。</div>
      <div>4. `Ctrl + S` 保存，`Delete` 删除，`Esc` 取消新建。</div>
      <div>5. `Ctrl + 滚轮` 或 `Ctrl + +/-` 缩放，`Ctrl + 0` 适应窗口。</div>
      <div>6. 按住空格后拖动画面，或用鼠标中键拖动画面。</div>
    </div>
  </>
}

function Stage({ view, editor }: { view: EditorView & { doc: NonNullable<EditorView['doc']> }; editor: LabelmeEditorController }) {
  const scroll = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = scroll.current!
    editor.setStageScroll(element)
    const unregister = registerContextMenuSurface(element)
    element.addEventListener('wheel', editor.handleStageWheel, { passive: false })
    return () => {
      element.removeEventListener('wheel', editor.handleStageWheel)
      unregister()
      editor.setStageScroll(null)
    }
  }, [editor])
  return <div className="stage-body">
    <div className="stage-hint">{view.stageHint}</div>
    <div ref={scroll} className={`stage-scroll${view.panReady ? ' is-pan-ready' : ''}${view.panning ? ' is-panning' : ''}`}
      onScroll={editor.closeStageContextMenu} onMouseDownCapture={event => editor.handleStageViewportMouseDown(event.nativeEvent)}
      onContextMenu={event => { event.preventDefault(); editor.handleStageContextMenu(event.nativeEvent) }}>
      <div className="stage-workspace" style={view.workspaceStyle}>
        <div ref={editor.setStage} className="annotation-stage" style={view.stageStyle}
          onMouseDown={event => editor.handleStageMouseDown(event.nativeEvent)}>
          <img className="stage-image" src={view.imageUrl} alt={view.item.name} draggable={false} />
          <svg className="stage-overlay" viewBox={`0 0 ${view.doc.imageWidth} ${view.doc.imageHeight}`} preserveAspectRatio="none">
            {view.doc.editableShapes.map(shape => {
              const selected = shape.id === view.selected?.id
              return <g key={shape.id}>
                <Shape shape={shape} selected={selected} view={view} editor={editor} />
                {selected && view.tool !== 'draw' && shape.points.map((point, index) => (
                  <circle key={index} className="annotation-handle" cx={point.x} cy={point.y} r={view.handleRadius}
                    onMouseDown={event => {
                      event.stopPropagation()
                      editor.handleShapePointMouseDown(shape.id, index, event.nativeEvent)
                    }} />
                ))}
              </g>
            })}
            {view.draft && <rect className="annotation-draft" x={view.draft.x1} y={view.draft.y1}
              width={view.draft.x2 - view.draft.x1} height={view.draft.y2 - view.draft.y1} strokeWidth={view.strokeWidth} />}
          </svg>
        </div>
      </div>
    </div>
    {view.menu && createPortal(<div className="labelme-editor">
      <div ref={editor.setStageMenu} className="stage-context-menu" style={view.contextStyle}
        onMouseDown={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
        <button type="button" className="stage-context-menu-item" onClick={editor.createRectangleFromContextMenu}>新建矩形</button>
      </div>
    </div>, document.body)}
  </div>
}

function Shape({ shape, selected, view, editor }: Props & { shape: EditableShape; selected: boolean }) {
  const draw = view.tool === 'draw' ? ' is-draw-mode' : ''
  const visible = {
    className: `annotation-shape annotation-shape--${shape.shapeType}${selected ? ' is-selected' : ''}${draw}`,
    strokeWidth: view.strokeWidth,
  }
  const events = {
    onClick(event: MouseEvent<SVGElement>) { event.stopPropagation(); editor.selectShape(shape.id) },
    onMouseDown(event: MouseEvent<SVGElement>) {
      event.stopPropagation()
      editor.handleShapeMouseDown(shape.id, event.nativeEvent)
    },
  }
  const hit = { ...events, className: `annotation-hit-stroke${draw}`, strokeWidth: view.hitStrokeWidth }
  switch (shape.shapeType) {
    case 'rectangle': {
      const rect = editor.getRectangleRect(shape)
      return <rect {...visible} {...events} x={rect.x1} y={rect.y1} width={rect.x2 - rect.x1} height={rect.y2 - rect.y1} />
    }
    case 'polygon':
      return <polygon {...visible} {...events} points={editor.getShapeSvgPoints(shape)} />
    case 'circle':
      return <circle {...visible} {...events} {...editor.getCircleGeometry(shape)} />
    case 'line': {
      const [first, second] = shape.points
      const coords = { x1: first?.x ?? 0, y1: first?.y ?? 0, x2: second?.x ?? 0, y2: second?.y ?? 0 }
      return <><line {...hit} {...coords} /><line {...visible} {...coords} /></>
    }
    case 'linestrip': {
      const points = editor.getShapeSvgPoints(shape)
      return <><polyline {...hit} points={points} /><polyline {...visible} points={points} /></>
    }
  }
}

function Inspector({ view, editor }: Props) {
  return <aside className="annotation-inspector-panel panel-card" aria-busy={view.ocrLoading || undefined}>
    <div className="panel-section-head">
      <div><h3>当前标注</h3></div>
      <div className="annotation-source-switch" role="group" aria-label="标注来源">
        <button type="button" aria-pressed={view.labelme} onClick={() => { void editor.handleAnnotationSourceModeChange('labelme') }}>真实标注</button>
        <button type="button" aria-pressed={view.ocr} onClick={() => { void editor.handleAnnotationSourceModeChange('ocr') }}>OCR</button>
      </div>
    </div>
    {view.ocr && view.ocrStatus === 'loading' && <div className="inspector-note" role="status">正在识别 OCR...</div>}
    {view.ocr && view.ocrStatus === 'error' && <div className="inspector-note">{view.ocrError || 'OCR 识别失败'}</div>}
    {!!view.doc?.unsupportedShapeCount && <div className="inspector-note">
      当前文件里有 {view.doc.unsupportedShapeCount} 个暂不支持的 shape，会保留但不在这里编辑。
    </div>}
    {view.selected ? <ShapeInspector key={view.selected.id} view={{ ...view, selected: view.selected }} editor={editor} />
      : <div className="annotation-inline-empty">先在图里选择一个标注，再在这里改标签和点坐标。</div>}
    <div className="inspector-block inspector-block-grow">
      <div className="inspector-block-title">标注列表</div>
      {view.doc?.editableShapes.length ? <div className="shape-list">
        {view.doc.editableShapes.map((shape, index) => <button key={shape.id} type="button"
          className={`shape-card${shape.id === view.selected?.id ? ' is-active' : ''}`} onClick={() => editor.selectShape(shape.id)}>
          <div className="shape-card-top">
            <span className="shape-card-index">{index + 1}</span>
            <span className="shape-card-label">{shape.labelText || '未命名'}</span>
          </div>
        </button>)}
      </div> : <div className="annotation-inline-empty">当前图片还没有标注。</div>}
    </div>
    {view.ocrLoading && <div className="labelme-loading-mask" aria-hidden="true" />}
  </aside>
}

function ShapeInspector({ view, editor }: { view: EditorView & { selected: EditableShape }; editor: LabelmeEditorController }) {
  const list = useRef<HTMLDivElement>(null)
  const fields = view.selected.labelFields
  useControlledSortable(list, fields.length > 1, '.label-field-item', editor.moveSelectedShapeLabelField)
  return <>
    <div className="inspector-block">
      <div className="inspector-block-title">文本标签</div>
      <input className="labelme-input" value={view.selected.labelText} placeholder="输入标签"
        onChange={event => editor.updateSelectedShapeLabel(event.currentTarget.value)} />
    </div>
    <div className="inspector-block">
      <div className="inspector-block-head">
        <div className="inspector-block-title">自定义属性</div>
        <Button kind="labelme-link labelme-small" label="添加自定义属性" action={editor.addSelectedShapeLabelField}>＋</Button>
      </div>
      {fields.length ? <div ref={list} className="label-fields-list">
        {fields.map((field, index) => <div key={field.localId}
          className={`label-field-item${view.fieldErrors.some(error => error.fieldLocalId === field.localId) ? ' is-invalid' : ''}`}>
          <button type="button" className="sortable-order-handle" title={`拖拽调整顺序（当前第 ${index + 1} 项）`}
            aria-label={`拖拽调整顺序，当前第 ${index + 1} 项`}>{String(index + 1).padStart(fields.length >= 10 ? String(fields.length).length : 1, '0')}</button>
          <input className="labelme-input labelme-small label-field-key" placeholder="属性名" value={field.key}
            onChange={event => editor.updateField(field, 'key', event.currentTarget.value)} />
          <div className="label-field-value-shell">
            <input className="labelme-input labelme-small label-field-value" placeholder="属性值" value={String(field.value ?? '')}
              onChange={event => editor.updateField(field, 'value', event.currentTarget.value)} />
          </div>
          <Button kind="labelme-link labelme-danger labelme-small label-field-delete" label="删除属性"
            action={() => editor.removeSelectedShapeLabelField(index)}>×</Button>
        </div>)}
      </div> : <div className="annotation-inline-empty">当前只保存 `text`，需要时再添加自定义属性。</div>}
      {!!view.fieldErrors.length && <div className="inspector-note label-field-errors">
        {view.fieldErrors.map(error => <div key={`${error.fieldLocalId}:${error.message}`}>{error.message}</div>)}
      </div>}
    </div>
    <div className="inspector-block">
      <div className="inspector-block-head">
        <div className="inspector-block-title">点集坐标</div>
        <div className="shape-points-head-actions">
          <span className="labelme-tag">{view.selectedType}</span>
          {view.canAppendPoint && <Button kind="labelme-link labelme-small" label="添加坐标点" action={editor.appendPointToSelectedShape}>＋</Button>}
        </div>
      </div>
      <div className="shape-points-list">
        <div className="shape-point-columns" aria-hidden="true">
          <span /><span className="shape-point-column-label">X</span><span className="shape-point-column-label">Y</span><span />
        </div>
        {view.points.map(({ point, index }) => <div key={index} className="shape-point-item">
          <div className="shape-point-index">{index + 1}</div>
          <div className="shape-point-axis"><Coordinate label={`点 ${index + 1} X`} value={point.x} max={view.doc?.imageWidth ?? 0}
            commit={value => editor.updateSelectedShapePointCoordinate(index, 'x', value)} /></div>
          <div className="shape-point-axis"><Coordinate label={`点 ${index + 1} Y`} value={point.y} max={view.doc?.imageHeight ?? 0}
            commit={value => editor.updateSelectedShapePointCoordinate(index, 'y', value)} /></div>
          {editor.canRemovePointFromShape(view.selected, index) && <Button kind="labelme-link labelme-danger labelme-small shape-point-delete"
            label="删除坐标点" action={() => editor.removeSelectedShapePoint(index)}>×</Button>}
        </div>)}
      </div>
    </div>
  </>
}

function Coordinate({ label, value, max, commit }: { label: string; value: number; max: number; commit: (value: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  return <input className="labelme-input shape-point-input" type="number" aria-label={label} min={0} max={max}
    value={draft ?? value} onChange={event => setDraft(event.currentTarget.value)}
    onBlur={event => {
      if (draft !== null && Number.isFinite(event.currentTarget.valueAsNumber)) commit(event.currentTarget.valueAsNumber)
      setDraft(null)
    }} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
}

function RenameDialog({ request, close }: { request: NonNullable<EditorView['dialog']>; close: (value: string | null) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const [value, setValue] = useState(request.value ?? '')
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="labelme-rename-dialog" aria-labelledby={title}
    onCancel={event => { event.preventDefault(); close(null) }}
    onClick={event => { if (event.target === event.currentTarget) close(null) }}>
    <form onSubmit={event => { event.preventDefault(); close(value) }}>
      <header><h3 id={title}>{request.title}</h3>
        <Button label="关闭" kind="labelme-link labelme-neutral" action={() => close(null)}>×</Button>
      </header>
      <p>{request.description}</p>
      {request.value !== undefined && <input autoFocus className="labelme-input" aria-label="目标路径"
        placeholder="例如 d/e.jpg" value={value} onChange={event => setValue(event.currentTarget.value)} />}
      <footer><Button action={() => close(null)}>取消</Button><button className="labelme-button labelme-primary" type="submit">{request.confirm}</button></footer>
    </form>
  </dialog>
}
