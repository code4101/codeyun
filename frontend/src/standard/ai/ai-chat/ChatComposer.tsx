import React, { useRef } from 'react'
import { formatChatFileSize, type ChatComposerState, type ChatWorkspaceActions } from './workspaceContract'

export function ChatComposer({ state, actions }: { state: ChatComposerState; actions: ChatWorkspaceActions }) {
  const picker = useRef<HTMLInputElement>(null)
  return <form className="composer-panel" onSubmit={event => { event.preventDefault(); if (state.canSend) actions.send() }}>
    {state.images.length > 0 && <div className="attachment-strip">
      {state.images.map(image => <div className="attachment-card" key={image.id}>
        <img src={image.preview_url} alt={image.name || '待发送图片'} />
        <div className="attachment-meta">
          <span className="attachment-name">{image.name}</span>
          <span className="attachment-size">{formatChatFileSize(image.size)}</span>
        </div>
        <button type="button" className="attachment-remove" aria-label={`移除图片 ${image.name}`}
          onClick={() => actions.removeAttachment(image.id)}>×</button>
      </div>)}
    </div>}
    <div className="composer-toolbar">
      <button className="composer-button" type="button" disabled={!state.canAttach} onClick={() => picker.current?.click()}>添加图片</button>
      <span className="toolbar-counter">{state.draft.trim().length} 字</span>
    </div>
    <textarea className="composer-input" aria-label="输入问题" placeholder="输入问题；Enter 发送，Shift+Enter 换行"
      value={state.draft} disabled={!state.ready} onChange={event => actions.setDraft(event.currentTarget.value)}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
        event.preventDefault()
        if (state.canSend) actions.send()
      }} onPaste={event => {
        if (!state.canAttach) return
        const fromItems = Array.from(event.clipboardData.items)
          .map(item => item.kind === 'file' ? item.getAsFile() : null).filter((file): file is File => Boolean(file))
        const files = (fromItems.length ? fromItems : Array.from(event.clipboardData.files)).filter(file => file.type.startsWith('image/'))
        if (files.length) actions.appendImages(files)
      }} />
    <div className="composer-actions">
      <div className="composer-note-block">
        <div className="composer-note">{state.note}</div>
        {state.capability && <div className="composer-capability-note">{state.capability}</div>}
      </div>
      <button type="submit" className="composer-button composer-send" disabled={!state.canSend} aria-busy={state.sending}>
        {state.sending ? '发送中…' : '发送'}
      </button>
    </div>
    <input ref={picker} type="file" accept="image/*" multiple hidden onChange={event => {
      const files = Array.from(event.currentTarget.files ?? [])
      event.currentTarget.value = ''
      if (state.canAttach && files.length) actions.appendImages(files)
    }} />
  </form>
}
