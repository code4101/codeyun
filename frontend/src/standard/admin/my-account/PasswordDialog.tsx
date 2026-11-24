import React, { useId, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { accountError } from './accountError'

type Assessment = Awaited<ReturnType<AccountSession['assessMyPassword']>>
interface Props { account: AccountSession; username: string; onClose: () => void; onSaved: () => void }

export function PasswordDialog({ account, username, onClose, onSaved }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [shown, setShown] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [saving, setSaving] = useState(false)
  const [assessment, setAssessment] = useState<{ result?: Assessment; failed?: boolean } | null>(null)
  const [message, setMessage] = useState<{ text: string; failed?: boolean } | null>(null)

  useLayoutEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    dialog.showModal()
    dialog.querySelector<HTMLInputElement>('[name="new-password"]')?.focus()
    return () => dialog.close()
  }, [])

  useLayoutEffect(() => {
    if (!next) return
    const current = new AbortController()
    const timer = setTimeout(() => {
      void account.assessMyPassword(next, current.signal).then(result => {
        if (!current.signal.aborted) setAssessment({ result })
      }, () => {
        if (!current.signal.aborted) setAssessment({ failed: true })
      })
    }, 250)
    return () => { clearTimeout(timer); current.abort() }
  }, [account, username, next])

  function changePassword(value: string) {
    if (value !== next) setAssessment(null)
    setNext(value)
  }

  async function generate() {
    if (generating) return
    setGenerating(true)
    setMessage(null)
    try {
      changePassword(await account.generateMyPassword())
      setConfirm('')
      setShown(true)
    } catch (error) {
      setMessage({ text: accountError(error, '生成失败，请稍后重试'), failed: true })
    } finally {
      setGenerating(false)
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(next)
      setMessage({ text: '已复制，请妥善保存' })
    } catch {
      setMessage({ text: '无法自动复制，请显示密码后手动复制' })
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || generating) return
    if (next !== confirm) { setMessage({ text: '两次输入的新密码不一致', failed: true }); return }
    if (!assessment?.result?.accepted) { setMessage({ text: '请先设置符合安全要求的新密码', failed: true }); return }
    if (new TextEncoder().encode(next).length > 72) { setMessage({ text: '密码不能超过 72 字节', failed: true }); return }
    setMessage(null)
    setSaving(true)
    try {
      await account.changeMyPassword(next, confirm)
      onSaved()
    } catch (error) {
      setMessage({ text: accountError(error, '修改失败，请稍后重试'), failed: true })
    } finally {
      setSaving(false)
    }
  }

  const strength = assessment?.result
  return <dialog ref={dialogRef} className="account-password-dialog" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); if (!saving) onClose() }}>
    <header><h2 id={titleId}>修改密码</h2>
      {!saving && <button type="button" className="password-tool" aria-label="关闭" onClick={onClose}>×</button>}
    </header>
    <form onSubmit={save}>
      <fieldset className="profile-fields" disabled={saving || generating}>
        <label>新密码<input name="new-password" type={shown ? 'text' : 'password'} autoComplete="new-password"
          value={next} onChange={event => changePassword(event.target.value)} required minLength={10} maxLength={72} placeholder="至少 10 个字符" /></label>
        <div className="password-tools">
          <button type="button" className="password-tool" onClick={() => void generate()}>{generating ? '生成中…' : '生成随机密码'}</button>
          <button type="button" className="password-tool" aria-pressed={shown} onClick={() => setShown(value => !value)}>{shown ? '隐藏' : '显示'}</button>
          <button type="button" className="password-tool" disabled={!next} onClick={() => void copy()}>复制</button>
          <small>生成后请保存密码，并在下方再次输入确认。</small>
        </div>
        <div className="password-strength" aria-live="polite">
          {next && !assessment ? <span>正在评估安全度…</span>
            : strength ? <><div className="strength-heading"><span>安全度：{strength.label}</span><small>规则评估，仅供参考</small></div>
              <meter min={0} max={4} low={2} high={3} optimum={4} value={strength.score} aria-label="密码安全度" />
              {strength.reasons.length > 0 && <ul>{strength.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}</>
              : <span>{assessment?.failed ? '安全度评估暂不可用，请重新输入后重试' : '组合大小写字母、数字、符号中的三类，或使用较长的多词口令。'}</span>}
        </div>
        <label>确认新密码<input name="confirm-password" type="password" autoComplete="new-password"
          value={confirm} onChange={event => setConfirm(event.target.value)} required minLength={10} maxLength={72} /></label>
        <div className="dialog-actions"><button type="button" className="cancel-button" onClick={onClose}>取消</button>
          <button type="submit" disabled={!strength?.accepted}>{saving ? '保存中…' : '保存'}</button></div>
      </fieldset>
      {message && <p className={message.failed ? 'failed' : ''} role={message.failed ? 'alert' : 'status'}>{message.text}</p>}
    </form>
  </dialog>
}
