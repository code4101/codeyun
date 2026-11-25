import React from 'react'
import { getNodeTypeConfig, normalizeNoteTypeAssignments } from '@/features/notes/nodeConfig'
import { formatNoteDateTimeDetailed } from '@/utils/dateFormat'
import styles from './noteHistory.module.css'

export interface NoteHistoryEntry { ts: number; f: string; v: unknown }

const fields: Record<string, { label: string; tone?: string }> = {
  n: { label: '主分类', tone: 'primary' }, nt: { label: '分类组', tone: 'primary' },
  s: { label: '阶段', tone: 'warning' }, t: { label: '标题' },
  w: { label: '权重', tone: 'success' }, cl: { label: '颜色', tone: 'success' },
  p: { label: '私密', tone: 'danger' }, c: { label: '内容', tone: 'info' },
}
const stages: Record<string, string> = { idea: '笔记', todo: '想法', doing: '待办', done: '完成', predone: '完成', delete: '废弃' }

function formatValue(field: string, value: unknown) {
  const text = value == null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value)
  switch (field) {
    case 'n': return getNodeTypeConfig(text).label
    case 'nt': return normalizeNoteTypeAssignments(value).map(({ key, weight }) => {
      const label = getNodeTypeConfig(key).label
      return weight >= 100 ? label : `${label}(${weight})`
    }).join('，')
    case 's': return Object.prototype.hasOwnProperty.call(stages, text) ? stages[text] : text
    case 'cl': return value ? text.toUpperCase() : '跟随类型'
    case 'p': return `值 ${Math.max(0, Math.trunc(Number(value) || 0))}`
    case 'c': return `${text} 字`
    default: return text
  }
}

export function NoteHistory({ entries, docked }: { entries: readonly NoteHistoryEntry[]; docked: boolean }) {
  const sorted = [...entries].sort((left, right) => right.ts - left.ts)
  return <section className={styles.history} data-docked={docked} aria-label="操作日志">
    {docked && <h3>操作日志</h3>}
    {!sorted.length ? <p className={styles.empty}>暂无操作记录</p> : <ul>
      {sorted.map(({ ts, f, v }, index) => {
        const field = Object.prototype.hasOwnProperty.call(fields, f) ? fields[f] : undefined
        return <li key={`${ts}:${f}:${index}`}>
          <time>{formatNoteDateTimeDetailed(ts * 1000)}</time>
          <span className={styles.value}><span className={styles.tag} data-tone={field?.tone}>{field?.label ?? f}</span>{formatValue(f, v)}</span>
        </li>
      })}
    </ul>}
  </section>
}
