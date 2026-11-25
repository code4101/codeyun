import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { PermissionPanelView, type AccessCandidate, type PermissionFunctionRow } from '@/features/access/components/PermissionPanelView'
import type { GraphAccess, GraphAccessGrant, GraphAccessRole, GraphAccessUpdate, createGraphLibrary } from './storage'

type GraphSharing = Pick<ReturnType<typeof createGraphLibrary>, 'getAccess' | 'setAccess'>
export interface GraphShareDialogProps {
  documentId: string
  title: string
  library: GraphSharing
  onClose: () => void
}

const SIGNED_IN: AccessCandidate = { key: 'authenticated', label: '注册用户' }
const keyOf = (grant: GraphAccessGrant) => grant.subject === 'authenticated' ? SIGNED_IN.key : `user:${grant.userId}`
const labelOf = (grant: GraphAccessGrant) => grant.subject === 'authenticated' ? SIGNED_IN.label
  : grant.nickname ? `${grant.nickname}（${grant.username}）` : grant.username
const messageOf = (reason: unknown) => reason instanceof Error ? reason.message : String(reason)

export function GraphShareDialog({ documentId, title, library, onClose }: GraphShareDialogProps) {
  const pending = useRef(true)
  const live = useRef(false)
  const [access, setAccess] = useState<GraphAccess>()
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)

  useLayoutEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])

  useEffect(() => {
    let current = true
    void library.getAccess(documentId).then(value => { if (current) setAccess(value) })
      .catch(reason => { if (current) setError(messageOf(reason)) })
      .finally(() => {
        if (!current) return
        pending.current = false
        setBusy(false)
      })
    return () => { current = false }
  }, [documentId, library])

  async function run(action: () => Promise<void>) {
    if (pending.current || !live.current) return
    pending.current = true
    setBusy(true)
    setError('')
    try { await action() } catch (reason) { if (live.current) setError(messageOf(reason)) }
    finally {
      pending.current = false
      if (live.current) setBusy(false)
    }
  }

  const granted = (roles: GraphAccessRole[]) => (access?.grants ?? []).filter(grant => roles.includes(grant.role))
    .map(grant => ({ key: keyOf(grant), label: labelOf(grant) }))
  const rows: PermissionFunctionRow[] = [
    { id: 'view', label: '查看', description: '可以打开图和其中的节点文档', shared: [SIGNED_IN], members: granted(['viewer', 'editor']) },
    { id: 'edit', label: '编辑', description: '可以修改图和节点文档（含查看）', shared: [SIGNED_IN], members: granted(['editor']) },
  ]

  function update(key: string, role: GraphAccessUpdate['role'], userId?: number) {
    if (!access) return
    const subject = key === SIGNED_IN.key ? { subject: 'authenticated' as const }
      : { subject: 'user' as const, userId: userId ?? Number(key.slice(5)) }
    void run(async () => {
      const updated = await library.setAccess(documentId, { ...subject, role })
      if (live.current) setAccess(updated)
    })
  }

  function add(row: string, candidate: AccessCandidate) {
    const role = access?.grants.find(grant => keyOf(grant) === candidate.key)?.role
    if (row === 'edit') update(candidate.key, 'editor', candidate.userId)
    else if (role !== 'editor') update(candidate.key, 'viewer', candidate.userId)
  }

  function copyLink() {
    void run(async () => {
      const url = new URL(window.location.href)
      url.searchParams.set('doc', documentId)
      await navigator.clipboard.writeText(url.href)
      if (live.current) setCopied(true)
    })
  }

  return <AccessDialog title={`分享：${title}`} onClose={onClose} actions={<>
    <button type="button" disabled={busy} onClick={copyLink}>{copied ? '链接已复制' : '复制文件链接'}</button>
    <button type="button" autoFocus onClick={onClose}>关闭</button>
  </>}>
    {access && <p className="access-dialog-note">所有者：{access.owner.nickname || access.owner.username}。图中节点引用的文档默认继承这里的权限。</p>}
    {busy && !access && <p role="status">正在读取权限…</p>}
    <PermissionPanelView rows={rows} disabled={busy || !access} onAdd={add}
      onRemove={(row, key) => update(key, row === 'edit' ? 'viewer' : 'none')} />
    {error && <p role="alert" className="access-dialog-error">{error}</p>}
  </AccessDialog>
}
