import React, { memo } from 'react'
import type { FanxiuKernelSchedulerLogEntry } from '@/api/fanxiu/scheduler'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import './schedulerLogList.css'

export const SchedulerLogList = memo(function SchedulerLogList({ rows, label, className = '' }: {
  rows: FanxiuKernelSchedulerLogEntry[]
  label: string
  className?: string
}) {
  return <CatalogViewport className={`scheduler-log-list ${className}`} label={label}>
    <ul>{rows.map((entry, index) => {
      const file = entry.source_file?.trim()
      const expression = entry.source_expr?.trim()
      const line = entry.source_line ? `:${entry.source_line}` : ''
      return <li key={entry.id || `${entry.time}-${entry.kind}-${index}`} className="scheduler-log-row" data-kind={entry.kind}>
        <span>{entry.time}</span><span>{entry.kind}</span><p>
          {file && expression && <code>{file}{line}  {expression}</code>}
          <span>{entry.message}</span>
        </p>
      </li>
    })}</ul>
  </CatalogViewport>
})
