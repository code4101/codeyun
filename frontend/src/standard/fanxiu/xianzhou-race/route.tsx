import React, { useEffect, useRef, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuNotePane } from '../components/FanxiuNotePane'
import { characterNotePayload, partnerStageLabel } from './partners'
import { useXianzhouWorkspace } from './useXianzhouWorkspace'
import './xianzhouRace.css'

type Account = ReactRouteServices['account']

export default function XianzhouRaceRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  const canCreate = Boolean(user && (user.username === '凡修手游' || user.is_superuser))
  return <XianzhouRace key={generation} account={account} generation={generation} canCreate={canCreate} />
}

function StrategyHelp() {
  return <details className="xianzhou-strategy" onKeyDown={event => {
    if (event.key !== 'Escape') return
    event.currentTarget.open = false
    event.currentTarget.querySelector('summary')?.focus()
  }}>
    <summary aria-label="查看攻略" title="查看攻略">?</summary>
    <div className="xianzhou-strategy-body">
      <p>数量表示该伙伴当前累计拥有的同名张数。</p>
      <ul>
        <li>第 1 张获得角色，对应绝品 0 星。第 2 至 6 张每张升 1 星。</li>
        <li>第 7 张进入仙品 0 星，仙品阶段同样有 1 至 5 星。</li>
        <li>每位角色初始速度为 240 里/秒，每升 1 级提升 24 里/秒，仙品阶段的速度规律待确认。</li>
        <li>队伍由 5 位伙伴组成，可结合已拥有数量、星级和角色强度选择。</li>
      </ul>
    </div>
  </details>
}

function XianzhouRace({ account, generation, canCreate }: {
  account: Account
  generation: number
  canCreate: boolean
}) {
  const view = useXianzhouWorkspace(account, generation, canCreate)
  const editor = useRef<HTMLElement>(null)
  const { selection, selectedNote: note } = view
  const noteId = note?.id
  const selectedRow = view.rows.find(row => row.name === selection)

  useEffect(() => {
    if (!selection || !noteId) return
    const frame = requestAnimationFrame(() => editor.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
    return () => cancelAnimationFrame(frame)
  }, [selection, noteId])

  return <div className="xianzhou-race">
    <section className="xianzhou-main" aria-labelledby="xianzhou-title">
      <header className="xianzhou-header">
        <div>
          <h2 id="xianzhou-title">活动列表 · 仙舟马拉松</h2>
          <p className="xianzhou-tip">数量保存在此浏览器。点击伙伴查看人物文档。</p>
        </div>
        <button className="xianzhou-refresh" type="button" disabled={view.loading}
          onClick={() => { void view.refresh() }}>{view.loading ? '刷新中…' : '刷新数据'}</button>
      </header>
      {view.refreshError && <p role="alert" className="xianzhou-feedback">{view.refreshError}</p>}
      {view.storageError && <p role="alert" className="xianzhou-feedback">{view.storageError}</p>}
      <section className="xianzhou-partners" aria-labelledby="xianzhou-partners-title">
        <header className="xianzhou-card-header">
          <h3 id="xianzhou-partners-title">伙伴概率</h3>
          <StrategyHelp />
        </header>
        <div className="xianzhou-table-scroll" role="region" aria-label="伙伴表格" tabIndex={0} aria-busy={view.loading}>
          <table className="xianzhou-table" aria-label="伙伴概率">
            <colgroup><col className="index" /><col className="tier" /><col className="probability" /><col className="partner" />
              <col className="skill" /><col className="function" /><col className="count" /></colgroup>
            <thead><tr>
              <th scope="col">编号</th><th scope="col">梯队</th><th scope="col">中奖概率</th><th scope="col">伙伴</th>
              <th scope="col">技能</th><th scope="col">功能</th><th scope="col">数量</th>
            </tr></thead>
            <tbody>{view.rows.map((row, index) => {
              const canEdit = view.canAdjust(row.name)
              const current = selection === row.name
              return <tr key={row.name} data-current={current || undefined} onClick={() => { void view.select(row) }}>
                <td>{index + 1}</td><td>第{row.tier}梯队</td><td>{row.tier}%</td>
                <th scope="row"><button className="xianzhou-partner-name" type="button" aria-pressed={current} onClick={event => {
                  event.stopPropagation()
                  void view.select(row)
                }}>{row.name}</button></th>
                <td>{row.skillName}</td><td className="xianzhou-function">{row.currentSkillText}</td>
                <td className="xianzhou-count">
                  <div className="xianzhou-stepper" onClick={event => event.stopPropagation()}>
                    <output aria-label={`${row.name}数量`} title={`累计 ${row.count} 张`}>{partnerStageLabel(row.count)}</output>
                    <div className="xianzhou-stepper-controls">
                      <button type="button" aria-label={`增加${row.name}数量`} disabled={!canEdit}
                        onClick={() => view.adjust(row, 1)}>▴</button>
                      <button type="button" aria-label={`减少${row.name}数量`} disabled={!canEdit || !row.count}
                        onClick={() => view.adjust(row, -1)}>▾</button>
                    </div>
                  </div>
                </td>
              </tr>
            })}</tbody>
          </table>
        </div>
      </section>
    </section>
    <section className="xianzhou-editor" ref={editor} aria-label="人物文档" aria-busy={view.selectedPending}>
      {selection && note ? <FanxiuNotePane key={selection} className="xianzhou-note" note={note} readonly={!view.canSave(selection)}
        keepalivePath={noteId ? `/api/notes/${encodeURIComponent(String(noteId))}` : `/api/fanxiu/chars/${encodeURIComponent(selection)}`}
        keepalivePayload={patch => characterNotePayload(selection, patch)}
        canSave={() => view.canSave(selection)}
        save={(document, patch) => view.save(selection, document, patch)}
        onChange={document => view.onNoteChange(selection, document)} />
        : view.selectedError ? <div className="xianzhou-editor-status">
          <p role="alert">{view.selectedError}</p>
          {canCreate && selectedRow && <button type="button" onClick={() => { void view.select(selectedRow) }}>重试</button>}
        </div>
          : <p className="xianzhou-editor-status" role="status">{view.selectedPending ? '人物文档加载中…' : selection ? '暂无人物文档' : '点击上方伙伴查看人物文档'}</p>}
    </section>
  </div>
}
