import React from 'react'
import type { SessionContext } from '@lingnet/chat/contextEvidence'
import { agentActive, type AgentRow, type AgentStatus } from '@lingnet/chat/subagents'
import './lingnetSessionInfo.css'

const evidenceStates = { observed: '有成功记录', pending: '等待结果', failed: '调用失败' }
const agentStates: Record<AgentStatus, string> = {
  pending: '启动中', running: '运行中', completed: '已完成', failed: '失败', stopped: '已停止', unknown: '状态未确认',
}

export function LingnetSessionContext({ context, cwd, ai, sessionId }: {
  context: SessionContext | null
  cwd: string
  ai: string
  sessionId: string
}) {
  const current = context?.ai === ai && context.id === sessionId ? context : null
  return <div className="lingnet-session-info lingnet-session-context">
    {!sessionId ? <p>选择一个会话查看上下文。</p> : <>
      <dl>
        <dt>Harness</dt><dd>{ai}</dd>
        <dt>会话</dt><dd>{sessionId}</dd>
        <dt>工作目录</dt><dd>{current?.cwd || cwd || '尚未提供'}</dd>
      </dl>
      {(['skill', 'instruction'] as const).map(kind => {
        const rows = current?.evidence.filter(entry => entry.kind === kind) ?? []
        return <section key={kind}>
          <h4>{kind === 'skill' ? '技能调用与读取' : '指令文件读取'}</h4>
          {rows.map(entry => <div key={entry.label} className="lingnet-context-evidence">
            <div>{entry.label}</div><small>{entry.tool} · {evidenceStates[entry.status]}</small>
          </div>)}
          {!rows.length && <p>{current ? '当前记录中没有显式调用或读取证据' : '等待会话记录加载'}</p>}
        </section>
      })}
      <p>{current?.partial ? '仅包含已加载的消息片段。' : '依据当前已加载的会话记录。'}读取过不等于仍处于模型上下文中。</p>
      <section><h4>隐式加载清单</h4><p>当前 Harness 接口未提供完整清单。工程可用的技能和目录指令可在左侧查看。</p></section>
    </>}
  </div>
}

export function LingnetSessionAgents({ rows, sessionId, unavailable }: {
  rows: AgentRow[] | null
  sessionId: string
  unavailable?: boolean
}) {
  return <div className="lingnet-session-info lingnet-session-agents">
    {!sessionId ? <p>选择会话查看子代理</p>
      : unavailable ? <p>此会话未提供子代理状态</p>
        : rows === null ? <p role="status">正在读取会话</p>
          : !rows.length ? <p>已加载的记录中没有子代理</p>
            : rows.map(row => <details key={row.id}>
              <summary>
                <span>{row.label || row.task?.split('\n')[0] || '子代理'}</span>
                <span className="lingnet-session-agent-status" data-state={agentActive(row.status) ? 'active' : row.status}>
                  {agentStates[row.status]}
                </span>
              </summary>
              <div className="lingnet-session-agent-detail">
                <small>{row.model ? `${row.model} · ` : ''}{row.id}</small>
                {row.task && row.task !== row.label && <div>{row.task}</div>}
                {row.summary && <div>{row.summary}</div>}
              </div>
            </details>)}
  </div>
}
