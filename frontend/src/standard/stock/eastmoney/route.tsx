import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { importEastmoneyTradeDetailFromOcr, openEastmoneyTradeAccountPage, syncEastmoneyTradeData } from '@/api/eastmoney'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import type { ReactRouteServices } from '@/router/reactRoute'
import { formatSmartMoney, formatTime, parseMoneyValue } from './batchProfileFormat'
import { SyncBatchSection } from './SyncBatchSection'
import { SyncWorkbook } from './SyncWorkbook'
import { defaultSyncDateParams, extractClipboardImage, type SyncSheetKey } from './syncModel'
import { useSyncData } from './useSyncData'
import './sync.css'

const tradesPath = '/notes/eastmoney/trade'
const assetFields = ['证券市值', '资金余额', '持仓盈亏'] as const
const loginHelp = '交易同步需要东方财富资金账户网页登录。请打开登录页完成登录，再同步到本地库。截图导入可独立使用。'

export default function EastmoneySync(services: ReactRouteServices) {
  const { account } = services
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <SyncWorkspace key={account.getGeneration()} services={services} /> : null
}

function SyncWorkspace({ services }: { services: ReactRouteServices }) {
  const data = useSyncData()
  const login = useCatalogAction()
  const write = useCatalogAction()
  const { run, busy } = write
  const [operation, setOperation] = useState<'sync' | 'ocr'>('sync')
  const [pasteEnabled, setPasteEnabled] = useState(false)
  const [activeTab, setActiveTab] = useState<SyncSheetKey>('local-history')
  const snapshot = data.asset.data?.item
  const assetValues = assetFields.flatMap(label => {
    const value = snapshot?.raw_json?.[label]
    return value ? [{ label, text: formatSmartMoney(value), negative: parseMoneyValue(value) < 0 }] : []
  })

  function openAccount() {
    write.dismiss()
    void login.run(async signal => {
      const state = await openEastmoneyTradeAccountPage(signal)
      if (state.login_required) {
        const duration = state.login_duration_preset ? '在线时间已选 3 小时，' : ''
        return state.captcha_ocr_filled && state.captcha_ocr_text
          ? `${duration}验证码已尝试填入 ${state.captcha_ocr_text}，请核对后手动登录。`
          : `${duration}已打开东方财富登录页，请手动输入验证码并登录。`
      }
      return state.account_label ? `资金账户已登录：${state.account_label}` : '已打开东方财富登录页。'
    })
  }

  function sync() {
    login.dismiss()
    setOperation('sync')
    void run(async signal => {
      const result = await syncEastmoneyTradeData(defaultSyncDateParams(), signal)
      signal.throwIfAborted()
      data.refreshAfterWrite(result.sheet_workbook)
      if (result.status === 'login_required') return '证券交易系统未登录，请先打开登录页并完成资金账号登录。'
      if (result.status === 'success') {
        setActiveTab('operation-history')
        return `同步完成：新增 ${result.inserted_count} 条，更新 ${result.updated_count} 条`
      }
    })
  }

  useEffect(() => {
    if (!pasteEnabled || busy) return
    function onPaste(event: ClipboardEvent) {
      const image = extractClipboardImage(event)
      if (!image) return
      event.preventDefault()
      event.stopPropagation()
      login.dismiss()
      setOperation('ocr')
      void run(async signal => {
        const result = await importEastmoneyTradeDetailFromOcr(image, signal)
        signal.throwIfAborted()
        setActiveTab('local-history')
        data.refreshAfterWrite(result.sheet_workbook)
        const record = result.record
        return `已${result.created ? '新增' : '更新'} ${record.security_code || record.security_name || '成交明细'} ${record.trade_date}，可继续粘贴`
      })
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [pasteEnabled, busy, run, login.dismiss, data.refreshAfterWrite])

  const actionError = login.error || write.error
  const notice = login.notice || write.notice || (pasteEnabled ? '请粘贴东方财富手机交易明细截图。' : '')
  return <div className="eastmoney-page">
    <header className="page-toolbar">
      <div className="title-line">
        <h1>东方财富数据同步维护</h1>
        <span title={loginHelp} className="help-icon" aria-label={loginHelp} tabIndex={0}>ⓘ</span>
        {snapshot?.account_label && <span className="sync-account-label">{snapshot.account_label}</span>}
      </div>
      <div className="toolbar-actions">
        <button type="button" onClick={() => services.navigation.push(tradesPath)}>返回操作建议</button>
        <div className="action-group">
          <button type="button" onClick={openAccount} disabled={login.busy || busy}>{login.busy ? '正在打开…' : '登录页'}</button>
          <button type="button" className="sync-primary" onClick={sync} disabled={busy || login.busy}>
            {busy && operation === 'sync' ? '同步中…' : '同步到本地库'}
          </button>
        </div>
        <div className="action-group">
          <span className="action-group-label">手动导入</span>
          <button type="button" aria-pressed={pasteEnabled} disabled={busy} onClick={() => {
            login.dismiss(); write.dismiss(); setPasteEnabled(value => !value)
          }}>{busy && operation === 'ocr' ? '识别中…' : pasteEnabled ? '关闭截图导入' : '粘贴截图导入'}</button>
        </div>
      </div>
    </header>

    {actionError && <p className="page-alert" role="alert">{actionError}</p>}
    {notice && <p className="sync-notice" role="status">{notice}</p>}
    {assetValues.length > 0 && <section className="summary-strip" aria-label="资产摘要">
      {assetValues.map(item => <div key={item.label} className="summary-item">
        <span>{item.label}</span><strong className={item.negative ? 'negative' : undefined}>{item.text}</strong>
      </div>)}
      {!!snapshot?.captured_at && <div className="summary-item muted">
        <span>资产更新时间</span><strong>{formatTime(snapshot.captured_at)}</strong>
      </div>}
    </section>}

    <SyncBatchSection profile={data.profile} quote={data.quoteText} options={data.options} selected={data.selected}
      select={data.setSecurityKey} loading={data.holdings.loading} error={data.holdings.error} retry={data.holdings.retry} />
    <SyncWorkbook services={services} workbook={data.workbook} loading={data.loadingWorkbook} error={data.workbookError}
      refresh={data.refreshWorkbook} active={activeTab} select={setActiveTab} />
  </div>
}
