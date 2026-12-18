import React, { useRef, useState, type FormEvent, type MouseEvent } from 'react'
import styles from './authScreen.module.css'

export type AuthMode = 'login' | 'register'
export interface AuthValues { username: string; password: string; nickname: string; phone: string; email: string }
interface Props {
  mode: AuthMode
  authenticate: (values: AuthValues) => Promise<string | null>
  navigate: (path: string) => void
}

function validationMessage(input: HTMLInputElement, form: HTMLFormElement): string {
  if (input.validity.valueMissing) return input.name === 'confirmPassword' ? '请再次输入密码' : `请输入${input.placeholder}`
  if (input.validity.typeMismatch && input.type === 'email') return '请输入正确的邮箱地址'
  if (input.name === 'confirmPassword' && input.value !== new FormData(form).get('password')) return '两次输入密码不一致'
  return ''
}

export default function AuthScreen({ mode, authenticate, navigate }: Props) {
  const signingIn = mode === 'login'
  const heading = signingIn ? '登录 CodeYun' : '注册 CodeYun 账号'
  const action = signingIn ? '登录' : '注册'
  const alternate = signingIn ? '/register' : '/login'
  const passwordAutocomplete = signingIn ? 'current-password' : 'new-password'
  const fields = [
    { name: 'username', label: '用户名', type: 'text', autoComplete: 'username', required: true },
    ...(!signingIn ? [{ name: 'nickname', label: '昵称（可选）', type: 'text', autoComplete: 'nickname', required: false }] : []),
    { name: 'password', label: '密码', type: 'password', autoComplete: passwordAutocomplete, required: true },
    ...(!signingIn ? [
      { name: 'confirmPassword', label: '确认密码', type: 'password', autoComplete: passwordAutocomplete, required: true },
      { name: 'phone', label: '手机号（可选）', type: 'tel', autoComplete: 'tel', required: false },
      { name: 'email', label: '邮箱（可选）', type: 'email', autoComplete: 'email', required: false },
    ] : []),
  ]
  const pending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [issues, setIssues] = useState<Record<string, string>>({})
  const [shown, setShown] = useState<Record<string, boolean>>({})

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current) return
    const form = event.currentTarget
    const next: Record<string, string> = {}
    let firstInvalid: HTMLInputElement | undefined
    for (const input of form.querySelectorAll('input')) {
      const result = validationMessage(input, form)
      if (!result) continue
      next[input.name] = result
      firstInvalid ??= input
    }
    setIssues(next)
    setError('')
    if (firstInvalid) { firstInvalid.focus(); return }

    const data = new FormData(form)
    const value = (name: string) => String(data.get(name) ?? '')
    pending.current = true
    setBusy(true)
    try {
      setError(await authenticate({
        username: value('username'), password: value('password'), nickname: value('nickname'),
        phone: value('phone'), email: value('email'),
      }) ?? '')
    } catch {
      setError(`${action}失败`)
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  function changeMode(event: MouseEvent<HTMLAnchorElement>) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    navigate(alternate)
  }

  return (
    <main className={styles.page}>
      <section className={styles.card} aria-labelledby="auth-title">
        <h1 id="auth-title">{heading}</h1>
        <form noValidate onSubmit={submit}>
          {fields.map(field => {
            const { name, label, type, autoComplete, required } = field
            return (
              <div className={styles.field} key={name}>
                <div className={type === 'password' ? `${styles.control} ${styles.secret}` : styles.control}>
                  <input name={name} type={shown[name] ? 'text' : type} autoComplete={autoComplete}
                    required={required} aria-label={label} placeholder={label}
                    aria-invalid={Boolean(issues[name])} aria-describedby={issues[name] ? `${name}-issue` : undefined}
                    onChange={() => setIssues(previous => ({ ...previous, [name]: '' }))}
                    onBlur={event => {
                      const input = event.currentTarget
                      const message = input.form ? validationMessage(input, input.form) : ''
                      setIssues(previous => ({ ...previous, [name]: message }))
                    }} />
                  {type === 'password' && (
                    <button type="button" onClick={() => setShown(previous => ({ ...previous, [name]: !previous[name] }))}
                      aria-label={`${shown[name] ? '隐藏' : '显示'}${label}`}
                      aria-pressed={Boolean(shown[name])}
                      title={`${shown[name] ? '隐藏' : '显示'}${label}`}>
                      <span className={`${styles.eye}${shown[name] ? '' : ` ${styles.eyeHidden}`}`} aria-hidden="true" />
                    </button>
                  )}
                </div>
                {issues[name] && <div id={`${name}-issue`} className={styles.issue}>{issues[name]}</div>}
              </div>
            )
          })}
          {error && <p className={styles.alert} role="alert">{error}</p>}
          <button type="submit" className={styles.submit} disabled={busy}>{busy ? `正在${action}…` : action}</button>
        </form>
        <div className={styles.links}>
          <a href={alternate} onClick={changeMode}>{signingIn ? '没有账号？去注册' : '已有账号？去登录'}</a>
        </div>
        <p className={styles.hint}>友情提示：本项目仅为个人实验性质，不对个人数据隐私及数据备份安全负责。请勿存储敏感信息，并定期自行备份重要数据。</p>
      </section>
    </main>
  )
}
