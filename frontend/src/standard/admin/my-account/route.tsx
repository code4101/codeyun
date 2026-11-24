import React, { useSyncExternalStore } from 'react'
import type { NavigationPreferences } from '@/features/account/navigationPreferences'
import type { ReactRouteServices } from '@/router/reactRoute'
import { AccountProfile } from './AccountProfile'
import { AccountUsage } from './AccountUsage'
import './myAccount.css'

function MenuPreferences({ preferences }: { preferences: NavigationPreferences }) {
  const { hidden, busy, loaded, error } = useSyncExternalStore(preferences.subscribe, preferences.getSnapshot)
  const entries = Object.entries(hidden)
  return <section className="personal-menu-settings" aria-labelledby="personal-menu-heading">
    <h2 id="personal-menu-heading" className="section-title">菜单配置</h2>
    <p>在导航项上右键可隐藏该项。此设置仅影响你的导航显示，不改变访问权限。</p>
    {error ? <p role="alert">{error}{!loaded && <button type="button" disabled={busy} onClick={() => void preferences.request()}>重试</button>}</p>
      : !loaded ? <p role="status">正在加载菜单配置…</p>
        : entries.length === 0 && <p>没有隐藏的菜单项。</p>}
    {entries.length > 0 && <ul>{entries.map(([key, title]) => <li key={key}>
      <span>{title}</span>
      <button type="button" disabled={busy} aria-label={`恢复显示${title}`}
        onClick={() => void preferences.request({ key, title, hidden: false })}>恢复显示</button>
    </li>)}</ul>}
  </section>
}

export default function MyAccountPage({ account, navigationPreferences }: ReactRouteServices) {
  const { user, token, profileFailed, loading } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  return <div className="my-account-page">
    <header className="page-heading"><h1>我的账号</h1></header>
    {!user && (profileFailed ? <p role="alert">个人资料加载失败。 <button type="button" disabled={loading}
      onClick={() => void account.fetchUserProfile()}>重试</button></p> : <p role="status">正在加载个人资料…</p>)}
    {user && <AccountProfile key={`profile:${generation}:${user.id}`} account={account} user={user} />}
    <MenuPreferences preferences={navigationPreferences} />
    {token && <AccountUsage key={`usage:${generation}`} />}
  </div>
}
