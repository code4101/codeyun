import React from 'react'
import type { RootReactRouteServices } from '@/router/reactRoute'

export default function NotFoundPage({ goBack, navigate }: RootReactRouteServices) {
  return <main className="app-route-loading app-route-loading--error">
    <div>
      <h1 className="app-route-loading__title">页面不存在</h1>
      <button type="button" className="app-route-loading__retry" onClick={goBack}>返回上一页</button>{' '}
      <button type="button" className="app-route-loading__retry" onClick={() => navigate('/')}>返回首页</button>
    </div>
  </main>
}
