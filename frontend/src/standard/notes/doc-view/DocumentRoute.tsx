import React, { useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DocumentPage } from './DocumentPage'

export default function DocumentRoute(services: ReactRouteServices) {
  const generation = useSyncExternalStore(services.account.subscribe, services.account.getGeneration)
  return <DocumentPage key={generation} {...services} />
}
