import React, { useId, useRef, useState, type ReactNode } from 'react'
import type { FreebillDataset, FreebillImportSource } from '@/api/freebill'
import { useHoverIntent } from '@/components/overlay/useHoverIntent'
import { FreebillGuideDialog, type FreebillGuide } from './FreebillGuide'
import FreebillInterpretRules from './FreebillInterpretRules'
import type { FreebillInterpretRuleOperations } from './interpretRuleDraft'
import { FreebillIcon, type FreebillIconName } from './FreebillIcon'
import './freebillToolbar.css'

const EXCEL_FILES = '.xlsx,.xlsm,.xls,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

export const FREEBILL_IMPORT_SOURCES: Record<FreebillImportSource, { label: string; accept: string }> = {
  alipay: { label: '支付宝 CSV', accept: '.csv,text/csv' },
  wechat: { label: '微信 Excel', accept: EXCEL_FILES },
  ccb: { label: '建行 Excel', accept: EXCEL_FILES },
}

export interface FreebillToolbarView {
  dataset: FreebillDataset
  loading: boolean
  resetting: boolean
  refreshingWorkbook: boolean
  canOpenWorkbook: boolean
  rules: FreebillInterpretRuleOperations
  resetDemo: () => void
  importFiles: (source: FreebillImportSource, files: File[]) => Promise<void>
  syncWechat: () => Promise<void>
  openWorkbook: () => void
  refreshWorkbook: () => void
  refresh: () => void
}

function ToolbarButton({ children, onClick, icon, variant, busy, disabled, title }: {
  children: ReactNode
  onClick: () => void
  icon?: FreebillIconName
  variant?: 'plain' | 'text'
  busy?: boolean
  disabled?: boolean
  title?: string
}) {
  return <button type="button" className={`freebill-toolbar-button ${variant ?? ''}`} title={title}
    onClick={onClick} disabled={busy || disabled} aria-busy={busy || undefined}>
    {busy ? <span className="freebill-toolbar-spinner" aria-hidden="true" /> : icon && <FreebillIcon icon={icon} />}
    {children}
  </button>
}

function ImportButton({ source, upload }: { source: FreebillImportSource; upload: FreebillToolbarView['importFiles'] }) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const { accept, label } = FREEBILL_IMPORT_SOURCES[source]

  async function change(event: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? [])
    event.currentTarget.value = ''
    if (!files.length || busy) return
    setBusy(true)
    try { await upload(source, files) } finally { setBusy(false) }
  }

  return <>
    <input ref={input} type="file" hidden accept={accept} multiple onChange={change} />
    <ToolbarButton icon="Upload" variant="plain" busy={busy} onClick={() => input.current?.click()}>{label}</ToolbarButton>
  </>
}

export function FreebillToolbar({ view }: { view: FreebillToolbarView }) {
  const [guide, setGuide] = useState<FreebillGuide | null>(null)
  const [rulesOpen, setRulesOpen] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const tooltipId = useId()
  const helpTip = useRef<HTMLSpanElement>(null)
  const { open: helpOpen, openNow, closeNow, triggerHandlers, overlayHandlers }
    = useHoverIntent({ openDelay: 120, closeDelay: 220, overlayRef: helpTip })
  async function sync() {
    if (syncing) return
    setSyncing(true)
    try { await view.syncWechat() } finally { setSyncing(false) }
  }

  return <header className="freebill-toolbar">
    <div className="freebill-toolbar-title">
      <h1>Freebill</h1>
      <span tabIndex={0} className="freebill-toolbar-help" aria-label="Freebill 简介"
        aria-describedby={helpOpen ? tooltipId : undefined} data-open={helpOpen}
        {...triggerHandlers} onFocus={openNow} onBlur={closeNow} onClick={openNow}
        onKeyDown={event => { if (event.key === 'Escape') closeNow() }}>
        <FreebillIcon icon="QuestionFilled" />
        <span ref={helpTip} id={tooltipId} role="tooltip" {...overlayHandlers}>
          导入支付宝 CSV、微信支付 Excel 和建行 Excel 后，本页把账单标准化写入本地 SQLite，只在本机做汇总和明细查询。
        </span>
      </span>
      <ToolbarButton icon="QuestionFilled" variant="text" onClick={() => setGuide('concept')}>核心概念</ToolbarButton>
      <ToolbarButton variant="text" onClick={() => setGuide('layers')}>数据层级</ToolbarButton>
      <ToolbarButton variant="text" onClick={() => setRulesOpen(true)}>解释规则</ToolbarButton>
    </div>
    <div className="freebill-toolbar-actions">
      {view.dataset === 'demo' && <ToolbarButton onClick={view.resetDemo} disabled={view.loading} busy={view.resetting}>
        重置官方示例
      </ToolbarButton>}
      <ImportButton source="alipay" upload={view.importFiles} />
      <ImportButton source="wechat" upload={view.importFiles} />
      {view.dataset === 'personal' && <ToolbarButton icon="Refresh" variant="plain" busy={syncing} onClick={() => void sync()}
        title="只读同步微信本地数据库中的支付通知">本机微信</ToolbarButton>}
      <ImportButton source="ccb" upload={view.importFiles} />
      <ToolbarButton icon="FolderOpened" disabled={!view.canOpenWorkbook} onClick={view.openWorkbook}>打开星云表格</ToolbarButton>
      <ToolbarButton icon="Refresh" variant="plain" busy={view.refreshingWorkbook} onClick={view.refreshWorkbook}>刷新表格文件</ToolbarButton>
      <ToolbarButton icon="Refresh" variant="text" busy={view.loading} onClick={view.refresh}>刷新</ToolbarButton>
    </div>
    {guide && <FreebillGuideDialog key={guide} guide={guide} close={() => setGuide(null)} />}
    {rulesOpen && <FreebillInterpretRules operations={view.rules} close={() => setRulesOpen(false)} />}
  </header>
}
