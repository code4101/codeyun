import React, { lazy, Suspense, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import './accounts.css'

const Accounts = lazy(() => import('./AccountsView'))
const Permissions = lazy(() => import('./PermissionsView'))
const views = [
  { path: '/system/accounts', title: '用户管理' }, { path: '/system/permissions', title: '权限管理' },
]

export default function AdminAccounts(services: ReactRouteServices) {
  const { account, route, navigation } = services
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token || !session.user?.is_superuser) return null
  const permissionPage = route.path === '/system/permissions'
  const ui = new URLSearchParams(new URL(route.fullPath, window.location.origin).search).get('ui')
  const href = (path: string) => ui ? path + (path.includes('?') ? '&' : '?') + new URLSearchParams({ ui }) : path

  return <main className="admin-account-console" key={account.getGeneration()}>
    <h1>{permissionPage ? '权限管理' : '用户管理'}</h1>
    <nav className="admin-account-links" aria-label="账号与权限管理">
      {views.map(view => <a key={view.path} href={navigation.resolve(href(view.path))}
        aria-current={route.path === view.path ? 'page' : undefined}
        onClick={event => {
          if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
          event.preventDefault()
          navigation.push(href(view.path))
        }}>{view.title}</a>)}
    </nav>
    <Suspense fallback={<p role="status">正在加载管理页面</p>}>
      {permissionPage ? <Permissions {...services} currentUserId={session.user.id} />
        : <Accounts account={account} currentUser={session.user}
          openPermissions={id => navigation.push(href(`/system/permissions?user=${id}`))} />}
    </Suspense>
  </main>
}
