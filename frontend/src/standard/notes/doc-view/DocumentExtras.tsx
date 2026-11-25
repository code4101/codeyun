import React, { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { NoteNode } from '@/api/noteModel'
import type { AccountSession } from '@/features/account/accountSession'
import { NoteDialog } from '@/features/notes/components/NoteDialog'
import type { NoteCopyDialog } from '@/features/notes/components/NoteCopyDialog'
import type { AgentTaskQueue } from '@/features/agent-tasks/AgentTaskQueue'

interface ExtrasProps {
  kind: 'copy' | 'queue' | 'markdown'
  account: AccountSession
  note: NoteNode
  noteRef: string
  onClose: () => void
  onCopied: (note: NoteNode) => void
}

export function DocumentExtras(props: ExtrasProps) {
  if (props.kind === 'markdown') return <MarkdownPreview html={props.note.content || ''} onClose={props.onClose} />
  if (props.kind === 'queue') return <DocumentQueue account={props.account} noteRef={props.noteRef} onClose={props.onClose} />
  return <DocumentCopy {...props} />
}

function DocumentQueue({ account, noteRef, onClose }: Pick<ExtrasProps, 'account' | 'noteRef' | 'onClose'>) {
  const [Queue, setQueue] = useState<typeof AgentTaskQueue>()
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    void import('@/features/agent-tasks/AgentTaskQueue').then(({ AgentTaskQueue }) => {
      if (active) setQueue(() => AgentTaskQueue)
    }).catch(reason => { if (active) setError(errorMessage(reason)) })
    return () => { active = false }
  }, [])
  return <NoteDialog title="AI 任务队列" className="doc-queue-dialog" onClose={onClose}>
    {error ? <p role="alert">{error}</p> : Queue ? <Queue account={account} documentId={noteRef} />
      : <p role="status">正在加载任务队列…</p>}
  </NoteDialog>
}

function DocumentCopy({ account, note, onClose, onCopied }: ExtrasProps) {
  const [Copy, setCopy] = useState<typeof NoteCopyDialog>()
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    void import('@/features/notes/components/NoteCopyDialog').then(({ NoteCopyDialog }) => {
      if (active) setCopy(() => NoteCopyDialog)
    }).catch(reason => { if (active) setError(errorMessage(reason)) })
    return () => { active = false }
  }, [])
  return Copy ? <Copy source={note} account={account} onClose={onClose} onCopied={onCopied} />
    : <NoteDialog title="复制节点" onClose={onClose}>
      {error ? <p role="alert">{error}</p> : <p role="status">正在加载复制工具…</p>}
    </NoteDialog>
}

function MarkdownPreview({ html, onClose }: { html: string; onClose: () => void }) {
  const [preview, setPreview] = useState<string>()
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    void import('turndown').then(({ default: TurndownService }) => {
      if (!active) return
      const converter = new TurndownService({ headingStyle: 'atx', codeBlockStyle: 'fenced' })
      converter.addRule('emptyParagraphs', {
        filter: node => node.nodeName === 'P' && ['', '<br>'].includes(node.innerHTML.trim()),
        replacement: () => '\n\n<br>\n\n',
      })
      converter.addRule('preserveBr', { filter: ['br'], replacement: () => '<br>\n' })
      setPreview(converter.turndown(html))
    }).catch(reason => { if (active) setError(errorMessage(reason)) })
    return () => { active = false }
  }, [html])
  return <NoteDialog title="Markdown 转换预览" onClose={onClose}>
    <p>预览内容仅在这个窗口内编辑，原文档保持 HTML 格式。</p>
    {error ? <p role="alert">{error}</p> : preview === undefined ? <p role="status">正在转换…</p>
      : <textarea aria-label="Markdown 预览" value={preview} onChange={event => setPreview(event.currentTarget.value)} />}
  </NoteDialog>
}
