import React from 'react'
import { StorageRoute } from '@/features/storage/StorageWorkspace'
import type { ReactRouteServices } from '@/router/reactRoute'

export default function WechatStorageRoute({ account }: ReactRouteServices) {
  return <StorageRoute source="wechat" account={account} />
}
