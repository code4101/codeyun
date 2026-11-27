import React from 'react'
import type { ComposerDraftAttachment, ComposerDraftQuote } from '@lingnet/chat/composerDraftDetails'
import LingnetDraftImagePreview from './LingnetDraftImagePreview'
import './lingnetComposerDraft.css'

interface ComposerDraftProps {
  quotes: ComposerDraftQuote[]
  attachments: ComposerDraftAttachment[]
  suggestion?: string
  active: boolean
  readonly: boolean
  signal: AbortSignal
  fillSuggestion(): void
  removeQuote(key: string): void
  removeAttachment(key: string): void
  retryAttachment(key: string): void
}

export default function LingnetComposerDraft({
  quotes, attachments, suggestion, active, readonly, signal,
  fillSuggestion, removeQuote, removeAttachment, retryAttachment,
}: ComposerDraftProps) {
  const images = attachments.flatMap(item => item.preview ? [item.preview] : [])
  return <>
    {suggestion && <button type="button" className="suggestion" onClick={fillSuggestion}>{suggestion}</button>}
    {quotes.length > 0 && <div className="quotes">
      {quotes.map(quote => <div key={quote.key} className="quote-item" title={quote.text}>
        <span className="quote-text">{quote.text}</span>
        {quote.source && <span className="quote-src">{quote.source}</span>}
        <button type="button" className="remove" title="移除这条引用" aria-label="移除这条引用"
          onClick={() => removeQuote(quote.key)}>✕</button>
      </div>)}
    </div>}
    {attachments.length > 0 && <div className="pending-files">
      {attachments.map(item => <div key={item.key} className={item.failed ? 'pending-item failed' : 'pending-item'}
        title={item.title} onClick={item.failed && !readonly ? () => retryAttachment(item.key) : undefined}>
        {item.preview ? <div className="lingnet-draft-image-host">
          <LingnetDraftImagePreview src={item.preview} alt={item.name} active={active} images={images} signal={signal} />
        </div>
          : <span className="file-name">📎 {item.name}</span>}
        <span className="tag">{item.status}</span>
        <button type="button" className="remove" title="移除" aria-label={`移除附件 ${item.name}`}
          onClick={event => { event.stopPropagation(); removeAttachment(item.key) }}>✕</button>
      </div>)}
    </div>}
  </>
}
