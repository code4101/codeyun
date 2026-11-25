import React from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ReaderWorkspace } from '../library/ReaderWorkspace'

export default function ReaderWorkspaceRoute(services: ReactRouteServices) {
  return <ReaderWorkspace {...services} />
}
