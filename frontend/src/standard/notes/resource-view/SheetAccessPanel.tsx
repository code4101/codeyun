import React, { useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

export function SheetAccessPanel({ services, retry, resource = '工作表' }: {
  services: ReactRouteServices; retry: () => void; resource?: '工作表' | '工作簿'
}) {
  const { account, navigation, route } = services
  const { token, user, loading, error } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [reveal, setReveal] = useState(false)
  const accountLabel = user?.nickname && user.nickname !== user.username
    ? `${user.nickname}（${user.username}）` : user?.username
  const loginHref = '/login?' + new URLSearchParams({ redirect: route.fullPath })
  const heading = '没有权限访问该' + resource
  return <section className="sheet-resource-access" aria-label={heading}>
    <h2>{heading}</h2>
    {token ? <>
      {accountLabel && <p>当前账号：{accountLabel}</p>}
      <div className="sheet-resource-actions">
        <button type="button" onClick={retry}>重试</button>
        <button type="button" onClick={() => account.logout()}>换账号登录</button>
      </div>
    </> : <>
      <p>登录有权限的账号后，会自动重新打开当前链接。</p>
      <form onSubmit={event => {
        event.preventDefault()
        if (!loading && username.trim() && password) void account.login(username.trim(), password)
      }}>
        <label>用户名<input autoComplete="username" required value={username} onChange={event => setUsername(event.currentTarget.value)} /></label>
        <label>密码<input autoComplete="current-password" type={reveal ? 'text' : 'password'} required value={password}
          onChange={event => setPassword(event.currentTarget.value)} /></label>
        <label className="sheet-resource-reveal"><input type="checkbox" checked={reveal}
          onChange={event => setReveal(event.currentTarget.checked)} />显示密码</label>
        {error && <p role="alert">{error}</p>}
        <div className="sheet-resource-actions">
          <button type="submit" disabled={loading}>登录后重试</button>
          <a href={navigation.resolve(loginHref)}>去登录页</a>
        </div>
      </form>
    </>}
  </section>
}
