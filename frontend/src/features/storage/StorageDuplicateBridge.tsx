import React, { useEffect, useRef } from 'react'
import { createApp } from 'vue'
import type { DeviceFileSelector } from '@/api/deviceFiles'
import StorageDuplicatePane from './StorageDuplicatePane.vue'

export default function StorageDuplicateBridge({ entryId, request }: { entryId: string; request: DeviceFileSelector }) {
  const host = useRef<HTMLDivElement>(null)
  const { root, path, absolute_path } = request
  useEffect(() => {
    if (!host.current) return
    const selector = absolute_path ? { absolute_path } : { root, path }
    const app = createApp(StorageDuplicatePane, { entryId, request: selector, canBrowse: true })
    app.mount(host.current)
    return () => app.unmount()
  }, [entryId, root, path, absolute_path])
  return <div className="storage-duplicate-bridge" ref={host} />
}
