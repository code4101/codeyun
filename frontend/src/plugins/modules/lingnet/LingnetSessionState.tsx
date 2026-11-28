import React from 'react'
import type { Session } from '@lingnet/apiClient'
import { shortStamp } from '@lingnet/chat/time'
import { readSpinTokens } from '@lingnet/spinPreference'
import styles from './lingnetSessionState.module.css'

const radius = 4.25

export function LingnetSessionState({ item, spinTokens, offline = false }: {
  item: Session
  spinTokens?: number
  offline?: boolean
}) {
  const running = item.status === 'busy' || item.status === 'shell'
  const rate = item.tokens_per_sec ?? 0
  const segment = (Math.PI * radius / Math.max(1, item.agents ?? 1)).toFixed(2)
  const duration = running && rate > 0 ? Math.min(4, Math.max(.3, (spinTokens ?? readSpinTokens()) / rate)).toFixed(2) : '4.00'

  return <span className={`state ${styles.state}`} data-closed={item.status === 'closed'}>
    {!offline && !!(item.memo_count || item.queue_count) && <span className="counts"
      title={item.memo_count ? `${item.memo_count} 条备忘，${item.queue_count ?? 0} 条排队任务` : `${item.queue_count} 条排队任务`}>
      {!!item.memo_count && <><span className="memo-count">{item.memo_count}</span>/</>}
      <span className="queue-count">{item.queue_count ?? 0}</span>
    </span>}
    {offline ? <span className="offline">未连接</span>
      : running ? <svg className="spin" viewBox="0 0 12 12" aria-label="运行中" style={{ animationDuration: `${duration}s` }}>
        <circle cx="6" cy="6" r={radius} strokeDasharray={`${segment} ${segment}`} />
      </svg>
        : item.status === 'waiting' ? <span className="ask" aria-label="等待审批" />
          : item.unread ? <span className="badge">{item.unread}</span>
            : <>{item.failed ? <span className="failed" aria-label="运行中断" />
              : item.unseen && <span className="unseen" aria-label="有未读回复" />}{shortStamp(item.updated_at)}</>}
  </span>
}
