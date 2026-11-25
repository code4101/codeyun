import React from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ReaderWorkspace } from './ReaderWorkspace'

export default function LibraryRoute(services: ReactRouteServices) {
  return <ReaderWorkspace {...services} library />
}
