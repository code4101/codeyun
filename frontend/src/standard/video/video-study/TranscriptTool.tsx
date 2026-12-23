import React, { Fragment, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { PlateEditor } from '@/components/rich-text/PlateEditor'
import { useScrollTail } from '@/components/useScrollTail'
import LingnetMarkdownContent from '@/components/rich-text/LingnetMarkdownContent'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { createTranscriptController, seekFragments, transcriptStamp as stamp, type TranscriptController, type TranscriptProps } from './transcriptController'
import './transcriptTool.css'

function textOffsetAtPoint(container: HTMLElement, clientX: number, clientY: number) {
  const owner = container.ownerDocument
  const range = (owner as Document & { caretRangeFromPoint?: (x: number, y: number) => Range | null })
    .caretRangeFromPoint?.(clientX, clientY)
  if (!range || !container.contains(range.startContainer)) return undefined
  const prefix = owner.createRange()
  prefix.selectNodeContents(container)
  prefix.setEnd(range.startContainer, range.startOffset)
  return prefix.toString().length
}

function RemoveNoteDialog({ onConfirm }: { onConfirm: (confirmed: boolean) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return createPortal(<dialog ref={dialog} className="transcript-delete-note" aria-label="删除 Markdown" onCancel={event => {
    event.preventDefault()
    onConfirm(false)
  }}>
    <strong>删除 Markdown</strong>
    <p>删除这块 Markdown？</p>
    <div className="note-actions">
      <button type="button" autoFocus onClick={() => onConfirm(false)}>取消</button>
      <button type="button" onClick={() => onConfirm(true)}>确定</button>
    </div>
  </dialog>, document.body)
}

function TranscriptView({ controller, props }: { controller: TranscriptController; props: TranscriptProps }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const scroll = useScrollTail('y')
  const menu = useRef<HTMLDivElement>(null)
  const lastFollowRequest = useRef(view.followRequest)
  const blockSelection = useRef<{ id: string; text: string; start: number; end: number } | null>(null)

  useLayoutEffect(() => {
    const rows = scroll.frame.current
    if (!rows) return
    controller.setRows(rows)
    rows.addEventListener('selectstart', controller.stopFollowing)
    const unregister = registerContextMenuSurface(rows, { selector: '.sentence, .frame-image' })
    return () => {
      unregister()
      rows.removeEventListener('selectstart', controller.stopFollowing)
      controller.setRows(null)
    }
  }, [controller, scroll.frame])

  useLayoutEffect(() => {
    const force = lastFollowRequest.current !== view.followRequest
    lastFollowRequest.current = view.followRequest
    controller.scroll(props.active !== false, force)
  }, [controller, props.active, props.currentSentence, props.currentFragment, view.cells, view.followRequest])

  useLayoutEffect(() => {
    if (!view.focus) return
    blockSelection.current = null
    const input = scroll.frame.current?.querySelector<HTMLTextAreaElement>('.block-editor')
    input?.focus()
    input?.setSelectionRange(view.focus.position, view.focus.position)
  }, [scroll.frame, view.focus])

  useLayoutEffect(() => {
    const saved = blockSelection.current
    if (!saved || saved.id !== view.editingBlock || saved.text !== view.blockDraft) return
    const input = scroll.frame.current?.querySelector<HTMLTextAreaElement>('.block-editor')
    if (!input || input.ownerDocument.activeElement !== input) return
    if (input.selectionStart === saved.start && input.selectionEnd === saved.end) return
    input.setSelectionRange(saved.start, saved.end)
  }, [scroll.frame, view.blockDraft, view.editingBlock])

  useLayoutEffect(() => {
    const node = menu.current
    const frameMenu = view.frameMenu
    if (!node || !frameMenu) return
    const bounds = node.getBoundingClientRect()
    node.style.left = `${Math.max(4, Math.min(frameMenu.x, innerWidth - bounds.width - 4))}px`
    node.style.top = `${Math.max(4, Math.min(frameMenu.y, innerHeight - bounds.height - 4))}px`
    node.querySelector('button')?.focus({ preventScroll: true })
    controller.setMenuRoot(node)
    return () => controller.setMenuRoot(null)
  }, [controller, view.frameMenu])

  function noteGap(before: string | null) {
    return <button type="button" disabled={!!view.noteDraft} className="cell-gap"
      aria-label={before === null ? '在文末插入 Markdown' : '在此插入 Markdown'} onClick={() => controller.editNote(before)}>
      <span>＋ Markdown</span>
    </button>
  }

  const provisional = props.subtitleStage === 'provisional'
  const { currentSentence, currentFragment, editable } = props
  return <section className={`transcript-tool${provisional ? ' transcript-provisional' : ''}${view.editMode ? ' is-editing' : ''}`}>
    <div className="toolbar">
      <input value={view.query} disabled={!!view.noteDraft} type="search" placeholder="搜索字幕…" aria-label="搜索字幕"
        onChange={event => controller.setQuery(event.currentTarget.value)} />
      {props.frameSave && <button type="button" className="frame-save" disabled={props.frameSave.busy}
        onClick={props.frameSave.save}>{props.frameSave.busy ? '保存中…' : props.frameSave.saved ? '已保存' : '保存帧'}</button>}
      {editable && <button type="button" className="edit-toggle" aria-pressed={view.editMode} disabled={!view.loaded}
        onClick={() => void controller.toggleEditMode()}>{view.editMode ? '完成编辑' : '编辑'}</button>}
    </div>
    {view.error && <p role="alert">{view.error} <button type="button" onClick={() => void controller.load()}>重新加载</button></p>}
    {props.frameSave?.error && <p className="frame-error" role="alert">{props.frameSave.error}</p>}
    <div ref={scroll.frame} className="rows" onWheel={controller.stopFollowing} onTouchStart={controller.stopFollowing}
      onPointerDown={event => {
        if (event.target === event.currentTarget || event.target === scroll.body.current) controller.stopFollowing()
      }}>
      <div ref={scroll.body}>
        {view.cells.map(cell => <Fragment key={cell.id}>
          {view.showGaps && cell.kind !== 'draft' && noteGap(cell.id)}
          {cell.kind === 'draft' ? view.noteDraft && <div className="markdown-cell note-editor" onKeyDown={event => {
            if (event.key === 'Escape') { event.stopPropagation(); controller.cancelNote() }
          }}>
            <PlateEditor ref={controller.bindNoteEditor} modelValue={view.noteText} onModelValueChange={controller.setNoteText}
              markdown autoFocus hideToolbar onSave={() => void controller.finishNote()} onCancel={controller.cancelNote} />
            <div className="note-actions">
              <button type="button" disabled={view.noteBusy} onClick={() => void controller.finishNote()}>完成</button>
              <button type="button" disabled={view.noteBusy} onClick={controller.cancelNote}>取消</button>
              {view.noteDraft.id && <button type="button" disabled={view.noteBusy} onClick={controller.requestDelete}>删除</button>}
            </div>
          </div> : cell.kind === 'markdown' ? <div className="markdown-cell" hidden={view.noteDraft?.id === cell.id}
            tabIndex={view.editMode ? 0 : undefined}
            onDoubleClick={view.editMode ? () => controller.editNote(cell.id, cell) : undefined}
            onKeyDown={view.editMode ? event => {
              if (event.key === 'Enter' && event.target === event.currentTarget) {
                event.preventDefault()
                controller.editNote(cell.id, cell)
              }
            } : undefined}>
            <LingnetMarkdownContent text={cell.text} />
          </div> : <div className="subtitle-row" data-index={cell.number - 1}>
            <div className="paragraph-meta">
              <span className="paragraph-number">第 {cell.number} 段</span>
              {!view.editMode && <button type="button" className="time" aria-label={`跳转到 ${stamp(cell.start)}`}
                onClick={() => controller.seek(cell.start)}>{stamp(cell.start)}</button>}
            </div>
            <div className="paragraph-text" onClick={view.editMode ? event => {
              if (view.editingBlock === cell.id || (event.target as HTMLElement).closest('.frame-image')) return
              event.stopPropagation()
              const caret = textOffsetAtPoint(event.currentTarget, event.clientX, event.clientY)
              void controller.startBlockEdit(cell.id, caret)
            } : undefined}>
              {view.editingBlock === cell.id ? <textarea className="block-editor" value={view.blockDraft} rows={1} aria-label="编辑字幕段落"
                onDoubleClick={event => event.stopPropagation()}
                onChange={event => {
                  const input = event.currentTarget
                  blockSelection.current = { id: cell.id, text: input.value, start: input.selectionStart, end: input.selectionEnd }
                  controller.onBlockInput(input.value)
                }} onBlur={() => void controller.finishBlockEdit(cell.id)}
                onKeyDown={event => { if (!event.nativeEvent.isComposing) void controller.blockKeydown(event) }} /> : <>
                {cell.parts.map((part, position) => <Fragment key={part.cueId}>
                  <span className="sentence" data-sentence={part.index}>
                    {seekFragments(part, view.source[part.index]!, cell.chunks[position] ?? []).map(fragment => {
                      const active = currentSentence === part.index && currentFragment >= 0
                        && (part.text !== view.source[part.index]!.text || currentFragment === fragment.from)
                      return <span key={fragment.from} className={view.editMode ? undefined : `seek-fragment${active ? ' fragment-active' : ''}`}
                        data-active-fragment={!view.editMode && active ? 'true' : undefined}
                        role={view.editMode ? undefined : 'button'} tabIndex={view.editMode ? undefined : 0}
                        data-start={view.editMode ? undefined : fragment.start}
                        aria-label={view.editMode ? undefined : `从 ${stamp(fragment.start)} 播放：${fragment.chunks.map(chunk => chunk.text).join('')}`}
                        onClick={view.editMode ? undefined : event => { event.stopPropagation(); controller.clickSentence(fragment.start) }} onKeyDown={view.editMode ? undefined : event => {
                          if (event.key === 'Enter' || event.key === ' ') {
                            if (event.key === ' ') event.preventDefault()
                            event.stopPropagation()
                            controller.clickSentence(fragment.start)
                          }
                        }}>
                        {fragment.chunks.map((chunk, index) => chunk.match
                          ? <mark key={index} className="search-match">{chunk.text}</mark>
                          : <Fragment key={index}>{chunk.text}</Fragment>)}
                      </span>
                    })}
                  </span>
                  {controller.cueSeparator(cell.parts, position)}
                </Fragment>)}
                {cell.frames.map(frame => <figure key={frame.id} className="transcript-frame">
                  <button type="button" className="frame-image" aria-label={`播放 ${stamp(frame.time)} 保存的画面`} onContextMenu={event => {
                    event.preventDefault(); event.stopPropagation(); controller.openFrameMenu(event.nativeEvent, frame)
                  }} onClick={view.editMode ? undefined : () => controller.seek(frame.time)} onKeyDown={event => {
                    if (event.key === 'Delete') { event.preventDefault(); event.stopPropagation(); props.onDeleteFrame(frame) }
                  }}>
                    <img src={frame.image_url} alt={`视频画面 ${stamp(frame.time)}`} loading="lazy" /><span>{stamp(frame.time)}</span>
                  </button>
                </figure>)}
              </>}
            </div>
          </div>}
        </Fragment>)}
        {view.showGaps && noteGap(null)}
        {!view.visibleCount && <p>{props.segments.length ? (view.query.trim() ? '没有匹配的字幕' : '字幕段落为空')
          : props.subtitleStatus === 'failed' ? '字幕暂未获取成功，可继续播放；重新导入此视频可重试' : '字幕后台补齐中，可先播放视频'}</p>}
      </div>
    </div>
    {view.frameMenu && createPortal(<div ref={menu} className="frame-context-menu" role="menu" aria-label="图片菜单"
      style={view.frameMenuTheme as React.CSSProperties} onContextMenu={event => event.preventDefault()} onKeyDown={event => {
        if (['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) event.preventDefault()
      }}><button type="button" role="menuitem" onClick={controller.deleteMenuFrame}>删除图片</button></div>, document.body)}
    {view.confirmDelete && <RemoveNoteDialog onConfirm={controller.deleteNote} />}
  </section>
}

export default function TranscriptTool(props: TranscriptProps) {
  const latest = useRef(props)
  const [controller, setController] = useState<TranscriptController>()
  useLayoutEffect(() => { latest.current = props; controller?.update(props) }, [controller, props])
  useLayoutEffect(() => {
    const next = createTranscriptController(latest.current)
    setController(next)
    next.start()
    return next.dispose
  }, [props.videoId])
  return controller && <TranscriptView controller={controller} props={props} />
}
