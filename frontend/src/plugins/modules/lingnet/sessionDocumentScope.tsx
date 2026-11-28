import React, { lazy, Suspense, useLayoutEffect, useRef, useState } from 'react'
import type { LingnetHostApi } from './lingnetHostApi'
import type { SessionDocumentContext } from './LingnetSessionDocument'

const Memory = lazy(() => import('./LingnetMemory'))
const Skills = lazy(() => import('./LingnetSkills'))

interface Props {
  kind: 'memory' | 'skills'
  api: LingnetHostApi
  signal: AbortSignal
  context: Omit<SessionDocumentContext, 'leave'>
}

/** A rejected leave keeps the previous document and draft mounted until the user retries. */
export function SessionDocumentScope({ kind, api, signal, context }: Props) {
  const { agent, cwd, mode } = context
  const [current, setCurrent] = useState({ agent, cwd, mode })
  const [stale, setStale] = useState(false)
  const leave = useRef<(() => boolean) | null>(null)
  function updateScope() {
    if (current.agent === agent && current.cwd === cwd && current.mode === mode) { setStale(false); return }
    if (leave.current && !leave.current()) { setStale(true); return }
    setCurrent({ agent, cwd, mode })
    setStale(false)
  }
  useLayoutEffect(updateScope, [agent, cwd, mode])
  const Panel = kind === 'skills' ? Skills : Memory
  return <div className="lingnet-session-document-shell">
    {stale && <p className="lingnet-session-document-stale" role="status">
      仍在查看上一会话的文档。 <button type="button" onClick={updateScope}>切换到当前会话</button>
    </p>}
    <div className="lingnet-session-document-host">
      <Suspense fallback={<p role="status">正在加载文档列表…</p>}>
        <Panel key={JSON.stringify([current.agent, current.cwd, current.mode])} api={api} signal={signal}
          context={{ ...context, ...current, leave }} />
      </Suspense>
    </div>
  </div>
}
