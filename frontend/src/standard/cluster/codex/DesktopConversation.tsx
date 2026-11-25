import React from 'react'
import { DesktopMessage } from './DesktopMessage'
import { desktopState, desktopToolLabel, type DesktopDetail, type DesktopTurn } from './desktopWorkbenchModel'

function formatDuration(turn: DesktopTurn) {
  const seconds = Math.round((turn.durationMs || 0) / 1000)
  if (!seconds) return ''
  const minutes = Math.floor(seconds / 60)
  return `${minutes ? `${minutes} 分 ` : ''}${seconds % 60} 秒`
}

export function DesktopConversation({ current, loading, showProcess, older }: {
  current?: DesktopDetail
  loading: boolean
  showProcess: boolean
  older: () => void
}) {
  return <div className="conversation">
    {current?.page?.hasMore && <button type="button" disabled={loading} className="older" onClick={older}>加载更早消息</button>}
    {loading && !current && <p className="muted">读取桌面聊天…</p>}
    {current?.turns.slice().reverse().map(turn => <DesktopTurnView key={turn.id} turn={turn} showProcess={showProcess} />)}
  </div>
}

function DesktopTurnView({ turn, showProcess }: { turn: DesktopTurn; showProcess: boolean }) {
  const activity = turn.items.filter(item => item.type !== 'userMessage' && item.type !== 'reasoning'
    && (item.type !== 'agentMessage' || item.phase === 'commentary'))
  const latest = activity.slice().reverse().find(item => item.type === 'agentMessage')
  const running = turn.status === 'inProgress'
  return <section className="turn">
    {turn.items.map((item, index) => (item.type === 'userMessage' || item.type === 'agentMessage' && item.phase !== 'commentary')
      && <DesktopMessage key={item.id || index} item={item} />)}
    {activity.length > 0 && <details className="turn-activity">
      <summary><span>{running ? '正在处理' : '已处理'} {formatDuration(turn)}</span>
        <span className="activity-count">{activity.filter(item => item.type !== 'agentMessage').length} 项执行记录</span></summary>
      <div className="activity-body">{activity.map((item, index) => item.type === 'agentMessage'
        ? <DesktopMessage key={item.id || index} item={item} />
        : <details className="tool-event" key={item.id || index}>
          <summary>{desktopToolLabel(item.type)} <span>{desktopState(item.status)}</span></summary>
          <pre>{item.command || JSON.stringify(item, null, 2)}</pre>
        </details>)}
      </div>
    </details>}
    {running && <div className="live-progress">
      {showProcess && latest && <DesktopMessage item={latest} />}
      <p className="thinking"><i />正在处理</p>
    </div>}
  </section>
}

export function DesktopExecution({ current, showProcess, setShowProcess }: {
  current?: DesktopDetail
  showProcess: boolean
  setShowProcess: (show: boolean) => void
}) {
  const tools = current?.turns.flatMap(turn => turn.items.filter(item => !['userMessage', 'agentMessage', 'reasoning'].includes(item.type))) ?? []
  return <div className="execution">
    <h4>{current?.thread.title || '选择聊天'}</h4>
    <p className="muted">{current?.thread.cwd}</p>
    <p>{desktopState(current?.thread.status?.type)}</p>
    <label><input checked={showProcess} type="checkbox" onChange={event => setShowProcess(event.target.checked)} /> 在对话中展示过程消息</label>
    {tools.map((item, index) => <details key={item.id || index}>
      <summary>{desktopToolLabel(item.type)} · {desktopState(item.status)}</summary>
      <pre>{JSON.stringify(item, null, 2)}</pre>
    </details>)}
    {!tools.length && <p className="muted">工具调用与执行结果会显示在这里。</p>}
  </div>
}
