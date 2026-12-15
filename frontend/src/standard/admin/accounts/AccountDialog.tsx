import React, { useCallback, useId, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { createAdminAccount, revealAdminAccountPassword, updateAdminAccountProfile, type AdminAccountSummary } from '@/api/admin'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'

const passwordAlphabet = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789!@#$%'
function randomPassword() {
  return Array.from(crypto.getRandomValues(new Uint32Array(16)), value => passwordAlphabet[value % passwordAlphabet.length]).join('')
}

function PasswordDisclosure({ userId, hide }: { userId: number; hide: () => void }) {
  const read = useCallback((signal: AbortSignal) => revealAdminAccountPassword(userId, signal), [userId])
  const result = useCatalogResource(read)
  return <div className="admin-account-input-row">
    {result.loading && <span role="status">正在读取密码</span>}
    {result.error && <span role="alert">{result.error}{' '}<button type="button" onClick={result.retry}>重试</button></span>}
    {result.data !== null && <input readOnly aria-label="当前密码" autoComplete="off" value={result.data || '未知'} />}
    <button type="button" onClick={hide}>隐藏密码</button>
  </div>
}

export function AccountDialog({ row, currentUserId, onClose, onSaved }: {
  row: AdminAccountSummary | null; currentUserId: number
  onClose: () => void; onSaved: (row: AdminAccountSummary) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const passwordId = useId()
  const action = useCatalogAction()
  const [disclosed, setDisclosed] = useState(false)
  const [form, setForm] = useState({
    username: row?.username ?? '', nickname: row?.nickname ?? '', adminNote: row?.admin_note ?? '',
    email: row?.email ?? '', phone: row?.phone ?? '', isSuperuser: row?.is_superuser ?? false,
    isActive: row?.is_active ?? true, password: '',
  })
  useLayoutEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => { if (node?.open) node.close() }
  }, [])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void action.run(async signal => {
      const updated = row
        ? await updateAdminAccountProfile(
          row.id, form.nickname, form.adminNote, form.isSuperuser, form.isActive, form.password, form.email, form.phone, signal,
        )
        : await createAdminAccount(form, signal)
      if (!signal.aborted) onSaved(updated)
    })
  }

  const self = row?.id === currentUserId
  return <dialog ref={dialog} className="admin-account-dialog" aria-labelledby={title}
    onCancel={event => { if (action.busy) event.preventDefault() }}
    onClose={event => { if (!event.currentTarget.open) onClose() }}>
    <h2 id={title}>{row ? '编辑资料' : '新增账号'}</h2>
    <form onSubmit={submit}>
      <fieldset disabled={action.busy}>
        <label className="admin-account-field"><span className="admin-account-label">账号</span>
          <input autoComplete="off" required readOnly={!!row} value={form.username}
            onChange={event => setForm({ ...form, username: event.currentTarget.value })} /></label>
        <label className="admin-account-field"><span className="admin-account-label">昵称</span>
          <input value={form.nickname} onChange={event => setForm({ ...form, nickname: event.currentTarget.value })} /></label>
        <label className="admin-account-field"><span className="admin-account-label">备注</span>
          <input value={form.adminNote} onChange={event => setForm({ ...form, adminNote: event.currentTarget.value })} /></label>
        <label className="admin-account-field"><span className="admin-account-label">权限类型</span>
          <select disabled={self} value={form.isSuperuser ? 'admin' : 'user'}
            onChange={event => setForm({ ...form, isSuperuser: event.currentTarget.value === 'admin' })}>
            <option value="user">普通账号</option><option value="admin">超级管理员</option>
          </select></label>
        <label className="admin-account-field"><span className="admin-account-label">激活状态</span>
          <input type="checkbox" disabled={self} checked={form.isActive}
            onChange={event => setForm({ ...form, isActive: event.currentTarget.checked })} /></label>
        <label className="admin-account-field"><span className="admin-account-label">邮箱</span>
          <input type="email" value={form.email} onChange={event => setForm({ ...form, email: event.currentTarget.value })} /></label>
        <label className="admin-account-field"><span className="admin-account-label">手机号</span>
          <input type="tel" value={form.phone} onChange={event => setForm({ ...form, phone: event.currentTarget.value })} /></label>
        {row && <div className="admin-account-field"><span className="admin-account-label">当前密码</span>
          {disclosed ? <PasswordDisclosure userId={row.id} hide={() => setDisclosed(false)} />
            : <div className="admin-account-input-row">
              <button type="button" onClick={() => setDisclosed(true)}>显示密码</button>
            </div>}
        </div>}
        <div className="admin-account-field"><label className="admin-account-label" htmlFor={passwordId}>{row ? '新密码' : '初始密码'}</label>
          <div className="admin-account-input-row">
            <input id={passwordId} type="text" autoComplete="new-password" required={!row}
              value={form.password} onChange={event => setForm({ ...form, password: event.currentTarget.value })} />
            <button type="button" onClick={() => setForm({ ...form, password: randomPassword() })}>生成随机密码</button>
          </div>
        </div>
      </fieldset>
      {action.error && <p role="alert">{action.error}</p>}
      <div className="admin-account-actions">
        <button type="button" disabled={action.busy} onClick={() => dialog.current?.close()}>取消</button>
        <button type="submit" disabled={action.busy}>{action.busy ? '正在保存' : row ? '保存资料' : '创建账号'}</button>
      </div>
    </form>
  </dialog>
}
