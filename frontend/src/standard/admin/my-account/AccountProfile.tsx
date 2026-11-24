import React, { useRef, useState, type DragEvent, type FormEvent } from 'react'
import { AccountAvatar } from '@/features/account/AccountAvatar'
import type { AccountSession, AccountUser } from '@/features/account/accountSession'
import { accountError } from './accountError'
import { PasswordDialog } from './PasswordDialog'
import './accountProfile.css'

export function AccountProfile({ account, user }: { account: AccountSession; user: AccountUser }) {
  const avatarInput = useRef<HTMLInputElement>(null)
  const [savingAvatar, setSavingAvatar] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [savingProfile, setSavingProfile] = useState(false)
  const [passwordOpen, setPasswordOpen] = useState(false)
  const [feedback, setFeedback] = useState<{ text: string; failed?: boolean } | null>(null)
  const fieldsKey = JSON.stringify([user.username, user.nickname, user.phone, user.email])

  async function saveAvatar(file: File) {
    if (savingAvatar || savingProfile) return
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) && (file.type || !/\.(jpe?g|png|webp)$/i.test(file.name))) {
      setFeedback({ text: '请选择 JPG、PNG 或 WebP 图片', failed: true })
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      setFeedback({ text: '头像不能超过 5 MB', failed: true })
      return
    }
    setFeedback(null)
    setSavingAvatar(true)
    try {
      await account.updateMyAvatar(file)
      setFeedback({ text: '头像已更新' })
    } catch (error) {
      setFeedback({ text: accountError(error, '头像更新失败，请稍后重试'), failed: true })
    } finally {
      setSavingAvatar(false)
    }
  }

  function dragAvatar(event: DragEvent<HTMLButtonElement>) {
    event.preventDefault()
    const allowed = !savingAvatar && !savingProfile && event.dataTransfer.types.includes('Files')
    event.dataTransfer.dropEffect = allowed ? 'copy' : 'none'
    setDragging(allowed)
  }

  function dropAvatar(event: DragEvent<HTMLButtonElement>) {
    event.preventDefault()
    event.stopPropagation()
    setDragging(false)
    const files = event.dataTransfer.files
    if (files.length === 1) void saveAvatar(files[0])
    else if (files.length) setFeedback({ text: '每次请选择一张头像图片', failed: true })
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (savingProfile || savingAvatar) return
    const fields = new FormData(event.currentTarget)
    const value = (name: string) => String(fields.get(name) ?? '')
    setFeedback(null)
    setSavingProfile(true)
    try {
      await account.updateMyProfile({ username: value('username'), nickname: value('nickname'), phone: value('phone'), email: value('email') })
      setFeedback({ text: '个人资料已保存' })
    } catch (error) {
      setFeedback({ text: accountError(error, '保存失败，请稍后重试'), failed: true })
    } finally {
      setSavingProfile(false)
    }
  }

  return <section className="account-profile" aria-label="账号设置">
    <form onSubmit={saveProfile}>
      <h2>个人资料</h2>
      {user.password_needs_reset && <div className="password-warning" role="alert">
        <span>当前密码过于简单，建议尽快重置密码。</span>
        <button type="button" className="password-tool" onClick={() => setPasswordOpen(true)}>重置密码</button>
      </div>}
      <fieldset className="profile-fields" disabled={savingProfile}>
        <div className="avatar-row"><span>头像</span>
          <div className="avatar-controls">
            <button type="button" className={`avatar-dropzone${dragging ? ' dragging' : ''}`} disabled={savingAvatar}
              aria-label="点击或拖拽图片更新头像" aria-busy={savingAvatar} onClick={() => avatarInput.current?.click()}
              onDragEnter={dragAvatar} onDragOver={dragAvatar} onDragLeave={() => setDragging(false)} onDrop={dropAvatar}>
              <AccountAvatar user={user} size={80} />
              {(savingAvatar || dragging) && <span className="avatar-overlay">{savingAvatar ? '上传中…' : '松开上传'}</span>}
            </button>
            <div><div className="avatar-actions"><button type="button" className="password-tool avatar-upload" disabled={savingAvatar}
              onClick={() => avatarInput.current?.click()}>{savingAvatar ? '更新中…' : '更新头像'}</button></div>
              <small>可以拖动图片到左边头像区域完成上传</small></div>
            <input ref={avatarInput} type="file" accept="image/jpeg,image/png,image/webp" hidden aria-label="选择头像图片"
              disabled={savingAvatar} onChange={event => {
                const file = event.currentTarget.files?.[0]
                event.currentTarget.value = ''
                if (file) void saveAvatar(file)
              }} />
          </div>
        </div>
        <React.Fragment key={fieldsKey}>
          <label>账号<input name="username" autoComplete="username" required maxLength={80} pattern={'\\S+'} defaultValue={user.username} /></label>
          <label>昵称<input name="nickname" autoComplete="nickname" maxLength={80} placeholder="填写昵称" defaultValue={user.nickname} /></label>
          <label>手机<input name="phone" type="tel" autoComplete="tel" maxLength={40} placeholder="填写手机号" defaultValue={user.phone ?? ''} /></label>
          <label>邮箱<input name="email" type="email" autoComplete="email" maxLength={254} placeholder="填写邮箱" defaultValue={user.email ?? ''} /></label>
        </React.Fragment>
        <div className="account-form-actions">
          <button type="submit" disabled={savingAvatar}>{savingProfile ? '更新中…' : '更新信息'}</button>
          <button type="button" className="password-tool" onClick={() => setPasswordOpen(true)}>修改密码</button>
        </div>
      </fieldset>
      {feedback && <p className={feedback.failed ? 'failed' : ''} role={feedback.failed ? 'alert' : 'status'}>{feedback.text}</p>}
    </form>
    {passwordOpen && <PasswordDialog key={user.username} account={account} username={user.username} onClose={() => setPasswordOpen(false)}
      onSaved={() => { setPasswordOpen(false); setFeedback({ text: '密码已修改，下次登录请使用新密码' }) }} />}
  </section>
}
