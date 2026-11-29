import React, { useEffect, useRef } from 'react'
import { createApp } from 'vue'
import { ElTooltip } from 'element-plus'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/tooltip/style/css'
import LegacyQuotaPage from './LegacyQuotaPage.vue'

export default function LegacyQuotaView() {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!host.current) return
    const app = createApp(LegacyQuotaPage)
    app.component('el-tooltip', ElTooltip)
    app.mount(host.current)
    return () => app.unmount()
  }, [])
  return <div ref={host} />
}
