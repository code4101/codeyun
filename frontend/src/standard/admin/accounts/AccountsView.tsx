import React, { useEffect, useState } from 'react'
import { deleteAdminAccount, fetchAdminAccounts, type AdminAccountSummary } from '@/api/admin'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { StandardPagination } from '@/components/StandardPagination'
import { clampPaginationPage, paginationPageCount } from '@/components/paginationModel'
import type { AccountSession, AccountUser } from '@/features/account/accountSession'
import { formatNoteDateTime } from '@/utils/dateFormat'
import { AccountDialog } from './AccountDialog'

const DEFAULT_PAGE_SIZE = 20

export default function AccountsView({ account, currentUser, openPermissions }: {
  account: AccountSession; currentUser: AccountUser; openPermissions: (id: number) => void
}) {
  const directory = useCatalogResource(fetchAdminAccounts)
  const [editing, setEditing] = useState<AdminAccountSummary | 'new' | null>(null)
  const [notice, setNotice] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE)
  const [revealCreated, setRevealCreated] = useState(false)
  const action = useCatalogAction()
  const rows = directory.data ?? []
  const currentPage = clampPaginationPage(page, paginationPageCount(rows.length, pageSize))
  const visibleRows = rows.slice((currentPage - 1) * pageSize, currentPage * pageSize)

  useEffect(() => {
    if (!revealCreated || !directory.data) return
    setPage(paginationPageCount(directory.data.length, pageSize))
    setRevealCreated(false)
  }, [revealCreated, directory.data, pageSize])

  function saved(row: AdminAccountSummary) {
    if (row.id === currentUser.id) account.updateCurrentUser({
      ...currentUser, nickname: row.nickname, email: row.email, phone: row.phone, is_superuser: row.is_superuser,
    })
    setNotice(editing === 'new' ? `已创建账号 ${row.username}` : `已更新 ${row.username} 的资料`)
    if (editing === 'new') setRevealCreated(true)
    setEditing(null)
    directory.retry()
  }

  function remove(row: AdminAccountSummary) {
    if (action.busy || row.id === currentUser.id || !window.confirm(`确定永久删除账号 ${row.username}？`)) return
    setNotice('')
    void action.run(async signal => {
      const response = await deleteAdminAccount(row.id, signal)
      if (!response.success) throw new Error('删除账号失败')
      if (!signal.aborted) directory.retry()
      return `已删除账号 ${row.username}`
    })
  }

  return <section className="admin-account-panel" aria-label="账号列表">
    <header className="admin-account-actions">
      <h2>全部用户{directory.data ? ` · ${directory.data.length}` : ''}</h2>
      <button type="button" disabled={action.busy} onClick={() => { setNotice(''); setEditing('new') }}>新增账号</button>
    </header>
    {directory.loading && <p role="status">正在加载账号</p>}
    {directory.error && <p role="alert">{directory.error}{' '}<button type="button" onClick={directory.retry}>重试</button></p>}
    {action.error && <p role="alert">{action.error}</p>}
    {(notice || action.notice) && <p role="status">{notice || action.notice}</p>}
    {directory.data?.length === 0 && <p>暂无账号</p>}
    {!!rows.length && <CatalogViewport label="账号表格" className="admin-account-scroll">
      <table className="admin-account-table">
        <thead><tr><th>账号</th><th>昵称</th><th>备注</th><th>权限类型</th><th>创建时间</th><th>操作</th></tr></thead>
        <tbody>{visibleRows.map(row => <tr key={row.id}>
          <td><strong>{row.username}</strong>
            {row.id === currentUser.id && <small>当前账号</small>}
            {!row.is_active && <small>已停用</small>}
          </td>
          <td>{row.nickname || '—'}</td><td>{row.admin_note || '—'}</td>
          <td>{row.is_superuser ? '超级管理员' : '普通账号'}</td><td>{formatNoteDateTime(row.created_at * 1000)}</td>
          <td><div className="admin-account-actions">
            <button type="button" onClick={() => openPermissions(row.id)}>权限</button>
            <button type="button" disabled={action.busy} onClick={() => { setNotice(''); setEditing(row) }}>编辑</button>
            <button type="button" className="admin-account-danger" disabled={action.busy || row.id === currentUser.id}
              onClick={() => remove(row)}>删除</button>
          </div></td>
        </tr>)}</tbody>
      </table>
    </CatalogViewport>}
    {!!rows.length && <StandardPagination page={currentPage} pageSize={pageSize} total={rows.length}
      disabled={directory.loading || action.busy}
      onPageChange={setPage} onPageSizeChange={size => { setPageSize(size); setPage(1) }} />}
    {editing && <AccountDialog row={editing === 'new' ? null : editing} currentUserId={currentUser.id}
      onClose={() => setEditing(null)} onSaved={saved} />}
  </section>
}
