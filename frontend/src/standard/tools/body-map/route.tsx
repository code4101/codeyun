import React, { lazy, Suspense } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

const LegacyBodyMap = lazy(() => import('./LegacyBodyMap'))
const HumanModel = lazy(() => import('./HumanModel'))

export default function BodyMap({ route }: ReactRouteServices) {
  const legacy = route.query.mode === 'legacy'
  return <Suspense fallback={<p role="status">正在加载人体查看器…</p>}>
    {legacy ? <LegacyBodyMap /> : <HumanModel />}
  </Suspense>
}
