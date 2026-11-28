import React from 'react'
import type { LingnetApi, OutboxAttachment } from '@lingnet/apiClient'
import type { QueuedMessageProps } from '@lingnet/chat/queuedMessageProps'
import { LingnetQueuedAttachment } from './LingnetQueuedAttachment'
import { LingnetQueuedEditor } from './LingnetQueuedEditor'
import './lingnetQueuedMessage.css'

interface Props extends QueuedMessageProps {
  api: Pick<LingnetApi, 'chatLocalBlob' | 'uploadFiles'>; signal: AbortSignal; comments?: (node: HTMLElement | null) => void
  children?: React.ReactNode
  edit: () => void; save: () => void; keydown: (event: KeyboardEvent) => void; change: (text: string) => void
  remove: () => void; guide: () => void; retry: () => void; setFiles: (files: OutboxAttachment[]) => void
  filesBusy: (busy: boolean) => void; startDrag: (event: DragEvent) => void
}

export default function LingnetQueuedMessage(props: Props) {
  const { item, api, signal, status, statusTip, textTip, held, editable, editing, draggable, canGuide, canRetry } = props
  const canEdit = editable && props.canEdit !== false
  const untagged = item.attachments.filter(file => !file.tag || !item.text.includes(file.tag))
  const tags = new Map(item.attachments.filter(file => file.tag && file.path).map(file => [file.tag, file]))
  const text = item.text || (item.attachments.length ? '' : '（空）')
  const pieces = text.split(/(\[Image #\d+\])/)

  return <>
    <span className={`queued-state${held ? ' held' : ''}`} draggable={draggable && !editing}
      title={draggable ? `${statusTip || ''}\n拖动排序` : statusTip}
      onDragStart={event => { if (draggable && !editing) props.startDrag(event.nativeEvent) }}>
      {status}
    </span>
    {editing ? <LingnetQueuedEditor api={api} signal={signal} terminal={item.channel === 'terminal'}
      draft={props.draft ?? ''} files={props.files ?? []} change={props.change} setFiles={props.setFiles}
      filesBusy={props.filesBusy} save={props.save} keydown={props.keydown} />
      : <span className={`queued-text${canEdit ? ' editable' : ''}`} title={textTip}
        onMouseDown={event => { if (event.button === 0 && event.detail === 2 && canEdit) event.preventDefault() }}
        onTouchStart={event => event.stopPropagation()} onDoubleClick={event => {
          if (!canEdit) return
          event.preventDefault(); event.stopPropagation()
          const selection = window.getSelection(), text = event.currentTarget
          if (selection && (text.contains(selection.anchorNode) || text.contains(selection.focusNode))) selection.removeAllRanges()
          props.edit()
        }}>
        {pieces.map((piece, index) => {
          const file = tags.get(piece)
          return file ? <LingnetQueuedAttachment key={`${index}-${file.path}`} inline label={piece} item={file} api={api} signal={signal} /> : piece
        })}
      </span>}
    {!editing && untagged.length > 0 && <span className="queued-files">
      {untagged.map(file => <LingnetQueuedAttachment key={file.path} item={file} api={api} signal={signal} />)}
    </span>}
    {editable && <span className="queued-tools">
      {props.children ?? <span ref={props.comments} className="lingnet-queued-comments-slot" />}
      {canGuide && <button type="button" title="不等这一轮结束，立刻引导" onClick={props.guide}>引导</button>}
      {canRetry && <button type="button" title="重新发送" onClick={props.retry}>重试</button>}
      <button type="button" aria-label="删除排队提问" title="删除" onClick={props.remove}>✕</button>
    </span>}
  </>
}
