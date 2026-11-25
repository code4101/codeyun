import React from 'react'
import { StorageRoute } from '@/features/storage/StorageWorkspace'
import type { ReactRouteServices } from '@/router/reactRoute'

export default function ClusterStorageRoute({ account }: ReactRouteServices) {
  return <StorageRoute source="cluster" account={account} />
}
