import React from 'react'
import './lingnetTranscriptChrome.css'

export function LingnetHistoryEarlier({ busy, remaining, load }: {
  busy: boolean; remaining: number | null; load(): void
}) {
  return <button type="button" className="lingnet-history-earlier" disabled={busy} aria-busy={busy} onClick={load}>
    {busy && <span className="lingnet-history-busy" aria-hidden="true" />}
    加载更早的对话{remaining !== null && <>（还有 {remaining} 轮提问）</>}
  </button>
}

export function LingnetHistoryLoading() {
  return <div className="lingnet-history-loading" role="status" aria-label="正在加载会话记录">
    <svg viewBox="0 0 50 50" aria-hidden="true"><circle cx="25" cy="25" r="20" /></svg>
  </div>
}

export function LingnetMessageFailure({ text }: { text: string }) {
  return <div className="lingnet-message-failure" role="alert">
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="8" cy="8" r="7" fill="currentColor" />
      <path d="m5.6 5.6 4.8 4.8m0-4.8-4.8 4.8" fill="none" stroke="white" strokeWidth="1.25" strokeLinecap="round" />
    </svg>
    <span>{text}</span>
  </div>
}
