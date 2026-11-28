import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { LingnetApi, OutboxItem } from '@lingnet/apiClient'
import { keepsNativeQueueMenu } from '@lingnet/chat/queueContextMenu'
import type { QueueMenuTarget, QueueRowCommand } from '@lingnet/chat/queuePlanOptions'
import type { QueueControlRequest, SessionQueueProps } from '@lingnet/chat/sessionQueueProps'
import { queuedTip } from '@lingnet/chat/time'
import { useLongPress } from '@lingnet/longPress'
import { LingnetQueueControl, LingnetQueueModelEditor, type QueueModelApi } from './LingnetQueueControls'
import LingnetQueuePlanning from './LingnetQueuePlanning'
import LingnetQueuedComments, { type QueuedCommentsApi } from './LingnetQueuedComments'
import LingnetQueuedMessage from './LingnetQueuedMessage'
import { useSessionQueue, type SessionQueueActions } from './useSessionQueue'
import './lingnetSessionQueue.css'

export type SessionQueueApi = Pick<LingnetApi, 'chatLocalBlob' | 'uploadFiles'> & SessionQueueActions & QueueModelApi & QueuedCommentsApi

export default function LingnetSessionQueue(props: SessionQueueProps & {
  api: SessionQueueApi; signal: AbortSignal
  replace(items: OutboxItem[]): void; changed(result?: unknown): void
  startPlan(): void; dismissPlan(): void; setAuto(on: boolean): void; addControl(request: QueueControlRequest): void
  errorMessage(error: unknown): string
}) {
  const { api, signal, modelLabels, resourceLabels, plan, errorMessage } = props
  const queue = useSessionQueue(props)
  const [menu, setMenu] = useState<QueueMenuTarget | null>(null)
  const [comment, setComment] = useState<{ id: string; request: number }>()
  const longPress = useMemo(() => useLongPress(), [])
  const closeMenu = useCallback(() => setMenu(null), [])
  useEffect(() => {
    if (!queue.writable) {
      closeMenu()
      longPress.onTouchend()
    }
    return () => longPress.onTouchend()
  }, [queue.writable, closeMenu, longPress])

  function openMenu(event: React.MouseEvent, item?: OutboxItem) {
    longPress.onContextmenu(event.nativeEvent)
    if (!queue.permitted() || event.defaultPrevented || event.button !== 2 || (item && !queue.movable(item))) return
    event.preventDefault()
    event.stopPropagation()
    setMenu({ x: event.clientX, y: event.clientY,
      origin: document.activeElement instanceof HTMLElement ? document.activeElement : null,
      row: item ? { id: item.id, kind: item.kind === 'message' ? 'message' : 'control' } : undefined })
  }
  function rowAction(command: QueueRowCommand, id: string) {
    const row = queue.rows.find(item => item.id === id)
    if (!row || !queue.permitted() || !queue.movable(row)) return
    if (command === 'comment') setComment(previous => ({ id, request: (previous?.request ?? 0) + 1 }))
    else if (command === 'remove-control') void queue.remove(row)
    else props.addControl({ kind: command === 'model-after' ? 'model' : 'pause', anchorId: id,
      placement: command === 'pause-before' ? 'before' : 'after', channel: row.channel })
  }
  function rowEvents(item: OutboxItem) {
    return {
      onContextMenu: (event: React.MouseEvent) => openMenu(event, item),
      onTouchStart: (event: React.TouchEvent) => { if (queue.permitted()) longPress.onTouchstart(event.nativeEvent) },
      onTouchMove: (event: React.TouchEvent) => longPress.onTouchmove(event.nativeEvent),
      onTouchEnd: longPress.onTouchend,
      onTouchCancel: longPress.onTouchend,
      onClickCapture: (event: React.MouseEvent) => {
        longPress.onClickCapture(event.nativeEvent)
        if (event.nativeEvent.defaultPrevented) { event.preventDefault(); event.stopPropagation() }
      },
      onDragOver: (event: React.DragEvent) => queue.enterDrag(event, item),
      onDrop: (event: React.DragEvent) => queue.drop(event, item),
      onDragEnd: queue.endDrag,
    }
  }

  if (!queue.rows.length && !props.failedTurn && !queue.notice) return null
  return <div className="session-queue lingnet-session-queue">
    {queue.writable && queue.modelEditor && <LingnetQueueModelEditor item={queue.modelEditor} api={api} signal={signal}
      modelLabels={modelLabels} close={queue.closeModel} changed={queue.changed} errorMessage={errorMessage} />}
    {queue.writable && queue.retryItem && <RetryConfirmation cancel={queue.closeRetry}
      confirm={() => { if (queue.retryItem) void queue.retry(queue.retryItem, true) }} />}
    <div className="lingnet-queue-planning-host">
      <LingnetQueuePlanning plan={plan} auto={!!props.auto} readonly={!queue.writable}
        movable={queue.rows.filter(row => row.kind === 'message' && queue.movable(row)).length}
        menu={queue.writable ? menu : null} closeMenu={closeMenu} rowAction={rowAction}
        start={() => { if (queue.permitted()) props.startPlan() }}
        dismiss={() => { if (queue.permitted()) props.dismissPlan() }}
        setAuto={on => { if (queue.permitted()) props.setAuto(on) }}
        recoveryText={props.paused ? queue.recoveryText : undefined} recoveryAction={queue.recoveryAction}
        resume={() => {
          const first = queue.rows[0]
          if (first) void queue.action(() => api.pauseOutbox(first.ai, first.session_id, false))
        }} />
    </div>
    <div className="plan-menu lingnet-queue-planning-slot"
      onContextMenuCapture={event => {
        if (!keepsNativeQueueMenu(event.nativeEvent)) return
        closeMenu()
        event.stopPropagation()
      }}
      onContextMenu={event => openMenu(event)}>
      <div className="queue-rows">
        {queue.rows.map(item => {
          const { id } = item
          const editable = queue.movable(item)
          const draggable = editable && queue.rows.length > 1
          const lifted = queue.dragging === id
          const dropSide = queue.dropSide(item)
          if (item.kind !== 'message') return <div key={id} className="lingnet-queue-control-host" {...rowEvents(item)}
            onDragStart={event => queue.startDrag(event.nativeEvent, item)}>
            <LingnetQueueControl api={api} signal={signal} item={item} blocked={id === props.barrierId}
              draggable={draggable} lifted={lifted} readonly={!queue.writable} dropSide={dropSide}
              modelLabels={modelLabels} resourceLabels={resourceLabels}
              update={control => void queue.action(() => api.editOutboxControl(item.ai, item.session_id, id, control))}
              edit={() => void queue.editModel(item)} remove={() => void queue.remove(item)} />
          </div>
          const editing = queue.writable && queue.editing === id
          const reason = plan?.reasons?.[id]
          const className = ['queued lingnet-queued-row', item.state, editing && 'editing', draggable && 'movable',
            lifted && 'lifted', dropSide && `drop-${dropSide}`].filter(Boolean).join(' ')
          return <div key={id} className={className} {...rowEvents(item)}>
            <LingnetQueuedMessage item={item} api={api} signal={signal} status={queue.status(item)}
              statusTip={queue.edits.get(item)?.blocked || item.error || queuedTip(item)}
              textTip={[item.text, reason && `AI 排程：${reason}`, editable && '双击编辑'].filter(Boolean).join('\n')}
              editable={editable} editing={editing} draft={queue.draft} files={queue.files} draggable={draggable}
              canGuide={props.canGuide && item.state === 'pending' && !item.steer}
              canRetry={item.state === 'failed' || item.state === 'uncertain'}
              edit={() => void queue.edit(item)} save={() => void queue.save(item)} keydown={event => queue.keydown(event, item)}
              change={queue.setDraft} setFiles={queue.setFiles} filesBusy={queue.filesBusy}
              remove={() => void queue.remove(item)} guide={() => void queue.guide(item)} retry={() => void queue.retry(item)}
              startDrag={event => queue.startDrag(event, item)}>
              <div className="lingnet-queued-comments-host">
                <LingnetQueuedComments item={item} api={api} signal={signal} active={props.active !== false}
                  readonly={!!props.readonly} openRequest={comment?.id === id ? comment.request : 0}
                  changed={queue.changed} errorMessage={errorMessage} />
              </div>
            </LingnetQueuedMessage>
          </div>
        })}
      </div>
    </div>
    {queue.notice && <p className="lingnet-queued-notice" role="alert">{queue.notice}</p>}
  </div>
}

function RetryConfirmation({ cancel, confirm }: { cancel(): void; confirm(): void }) {
  const modal = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const element = modal.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return createPortal(<dialog ref={modal} aria-label="可能已经发过" className="lingnet-queue-model-dialog lingnet-queue-retry"
    onCancel={event => { event.preventDefault(); cancel() }}>
    <header><h2>可能已经发过</h2></header>
    <p>这条消息的发送结果不确定，请确认未送达后再重试。</p>
    <footer>
      <button type="button" autoFocus onClick={cancel}>取消</button>
      <button type="button" className="primary" onClick={confirm}>重试</button>
    </footer>
  </dialog>, document.body)
}
