import React, { useEffect, useState } from 'react'
import { getPdfOcrTextStats, type PdfResourceRole } from '@/api/pdfDocuments'
import { formatCharacterCount } from './formatCharacterCount'
import './pdfReaderControls.css'

const roleLabels: Record<PdfResourceRole, string> = {
  manager: '管理者', editor: '可编辑', viewer: '可查看', deny: '已拒绝', none: '无权限',
}

function formatBytes(value: number | null | undefined) {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '--'
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = value / 1024
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit++ }
  return `${size.toFixed(size >= 10 ? 1 : 2)} ${units[unit]}`
}

export interface PdfInfo {
  id: number
  revision: string
  role: PdfResourceRole
  total: number
  page: number
  zoom: string
  mimeType?: string | null
  sizeBytes?: number | null
}

type Stats = Awaited<ReturnType<typeof getPdfOcrTextStats>>

export function PdfInfoPanel({ info, active }: { info: PdfInfo; active: boolean }) {
  const { id, revision, role, total, page, zoom, mimeType, sizeBytes } = info
  const [stats, setStats] = useState<Stats | 'unavailable' | null>(null)
  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    setStats(null)
    void getPdfOcrTextStats(id, controller.signal).then(result => {
      if (!controller.signal.aborted) setStats(result)
    }).catch(() => {
      if (!controller.signal.aborted) setStats('unavailable')
    })
    return () => controller.abort()
  }, [active, id, revision])

  const characters = stats === 'unavailable' ? '暂不可用' : stats
    ? `${formatCharacterCount(stats.characters)} 字${stats.recognized_pages < total ? '（已识别部分）' : ''}` : '统计中…'
  const zoomLabel = zoom === 'page-width' ? '适合宽度' : zoom === 'page-fit' ? '适合页面' : `${zoom}%`
  const rows = [
    { label: '权限', value: roleLabels[role] },
    { label: '页数', value: total || '--' },
    { label: '估算字数', value: characters, hint: '按 OCR 汉字、字母、数字统计，含页眉及注释，不含空白和标点' },
    { label: '当前页', value: page },
    { label: '缩放', value: zoomLabel },
    { label: '格式', value: mimeType || 'application/pdf' },
    { label: '大小', value: formatBytes(sizeBytes) },
  ]

  return <dl className="pdf-info-panel">
    {rows.map(({ label, value, hint }) => <div className="pdf-info-row" key={label} title={hint}>
      <dt>{label}</dt><dd>{value}</dd>
    </div>)}
  </dl>
}
