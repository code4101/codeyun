import React, { useEffect, useState } from 'react'
import type { FolderPermission, FolderPermissions, FolderUser } from '@lingnet/apiClient'
import { filterPermissionUsers, folderPermissionRows, movePermissionMember, removePermissionMember } from '@lingnet/permissionUsers'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { PermissionPanelView } from '@/features/access/components/PermissionPanelView'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'

export default function LingnetFolderPermissions({ api, signal, folderId, label, users, close, save }: {
  api: LingnetHostApi; signal: AbortSignal; folderId: string; label: string; users: FolderUser[]
  close: () => void; save: (permissions: FolderPermissions) => void
}) {
  const [draft, setDraft] = useState<FolderPermissions>()
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const names = new Map(users.map(user => [user.id, user.name]))

  useEffect(() => {
    let live = true
    void api.webFolderPermissions(folderId).then(result => {
      if (live && !signal.aborted) setDraft(result.permissions)
    }).catch(reason => { if (live && !signal.aborted) setError(errorMessage(reason)) })
    return () => { live = false }
  }, [api, attempt, folderId, signal])

  return <AccessDialog title={`分享「${label}」`} onClose={close} actions={<>
    <button type="button" className="access-dialog-secondary" onClick={close}>取消</button>
    <button type="button" className="access-dialog-primary" disabled={!draft || signal.aborted}
      onClick={() => { if (draft && !signal.aborted) save(draft) }}>保存</button>
  </>}>
    {error ? <p className="access-dialog-error" role="alert">{error}{' '}
      <button type="button" onClick={() => { setError(''); retry(value => value + 1) }}>重试</button>
    </p> : !draft && <p role="status">正在读取分享权限…</p>}
    {draft && <PermissionPanelView rows={folderPermissionRows.map(({ key, label, note }) => ({
      id: key, label, description: note, candidatesOnly: true,
      members: draft[key].map(id => ({ key: id, label: names.get(id) ?? id })),
      shared: filterPermissionUsers(users, draft, key, '').map(user => ({ key: user.id, label: user.name, username: user.id })),
    }))} onAdd={(level, user) => setDraft(previous => previous && movePermissionMember(previous, level as FolderPermission, user.key))}
      onRemove={(level, id) => setDraft(previous => previous && removePermissionMember(previous, level as FolderPermission, id))} />}
  </AccessDialog>
}
