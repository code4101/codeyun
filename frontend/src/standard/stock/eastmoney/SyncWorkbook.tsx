import React, { useCallback, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { EastmoneySheetWorkbook } from '@/api/eastmoney'
import type { ReactRouteServices } from '@/router/reactRoute'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import { SyncSheet } from './SyncSheet'
import { syncSheetTabs, type SyncSheetKey } from './syncModel'

type SheetMenu = { key: SyncSheetKey; trigger: HTMLButtonElement; x: number; y: number }

export function SyncWorkbook({ services, workbook, loading, error, refresh, active, select }: {
  services: ReactRouteServices
  workbook: { data: EastmoneySheetWorkbook; revision: number } | null
  loading: boolean
  error: string
  refresh: () => void
  active: SyncSheetKey
  select: (tab: SyncSheetKey) => void
}) {
  const id = useId()
  const [visited, setVisited] = useState<SyncSheetKey[]>([active])
  if (!visited.includes(active)) setVisited([...visited, active])
  const [menu, setMenu] = useState<SheetMenu | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  const [settings, setSettings] = useState({ key: active, sequence: 0, revision: 0 })
  const [clipboardNotice, setClipboardNotice] = useState('')
  const workbookId = workbook?.data.workbook.id
  const menuSheet = workbook?.data.sheets.find(sheet => sheet.key === menu?.key)

  async function copy(url: string, description: string) {
    try {
      await copyTextToClipboard(new URL(url, window.location.origin).href)
      setClipboardNotice(`已复制${description}链接`)
    } catch {
      setClipboardNotice('复制链接失败')
    }
  }

  return <section className="data-tabs" aria-busy={loading}>
    <div className="sync-sheet-tabs" role="tablist" aria-label="同步工作表">
      {syncSheetTabs.map((tab, index) => <button key={tab.key} id={`${id}-${tab.key}`} type="button" role="tab"
        aria-selected={tab.key === active} aria-controls={`${id}-panel-${tab.key}`} tabIndex={tab.key === active ? 0 : -1}
        onClick={() => { closeMenu(); select(tab.key) }} onContextMenu={event => {
          event.preventDefault()
          if (!workbook?.data.sheets.some(sheet => sheet.key === tab.key)) return
          const trigger = event.currentTarget
          const rect = trigger.getBoundingClientRect()
          setMenu({ key: tab.key, trigger, x: event.clientX || rect.left, y: event.clientY || rect.bottom })
        }} onKeyDown={event => {
          const offset = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
          if (!offset) return
          event.preventDefault()
          const next = syncSheetTabs[(index + offset + syncSheetTabs.length) % syncSheetTabs.length].key
          select(next)
          document.getElementById(`${id}-${next}`)?.focus()
        }}>{tab.label}</button>)}
    </div>
    {error && <p role="alert" className="page-alert">{error} <button type="button" onClick={refresh}>重试</button></p>}
    {clipboardNotice && <p role="status">{clipboardNotice}</p>}
    {syncSheetTabs.map(tab => {
      const sheet = workbook?.data.sheets.find(item => item.key === tab.key)
      const selected = tab.key === active
      return <div key={tab.key} id={`${id}-panel-${tab.key}`} role="tabpanel" aria-labelledby={`${id}-${tab.key}`} hidden={!selected}>
        {workbook && workbookId && sheet ? (selected || visited.includes(tab.key)) && <SyncSheet
          key={`${workbookId}:${sheet.sheet_id}:${workbook.revision}`} services={services}
          workbookId={workbookId} sheetId={sheet.sheet_id} emptyText={tab.emptyText}
          settingsRequest={settings.key === tab.key && settings.revision === workbook.revision ? settings.sequence : 0} />
          : selected && <p className="sync-empty" role="status">{loading ? '正在刷新表格文件' : tab.emptyText}</p>}
      </div>
    })}
    {menu && menuSheet && workbook && workbookId && <WorkbookMenu menu={menu} close={closeMenu} workbookId={workbookId}
      sheetId={menuSheet.sheet_id} copy={copy} refresh={refresh} configure={() => {
        select(menu.key)
        setSettings(value => ({ key: menu.key, sequence: value.sequence + 1, revision: workbook.revision }))
      }} />}
  </section>
}

function WorkbookMenu({ menu, close, workbookId, sheetId, copy, configure, refresh }: {
  menu: SheetMenu
  close: () => void
  workbookId: number
  sheetId: number
  copy: (url: string, description: string) => Promise<void>
  configure: () => void
  refresh: () => void
}) {
  const element = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const popup = element.current
    if (!popup) return
    popup.style.left = `${Math.max(8, Math.min(menu.x, window.innerWidth - popup.offsetWidth - 8))}px`
    popup.style.top = `${Math.max(8, Math.min(menu.y, window.innerHeight - popup.offsetHeight - 8))}px`
    popup.querySelector('button')?.focus()
    const dismissOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !popup.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', dismissOutside)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('pointerdown', dismissOutside)
      window.removeEventListener('resize', close)
    }
  }, [menu, close])

  const workbookUrl = `/workbook/${workbookId}?sheet=${sheetId}`
  const sheetUrl = `/sheet/${sheetId}`
  const commands = [
    { label: '打开完整工作簿', run: () => window.open(workbookUrl, '_blank', 'noopener') },
    { label: '单独打开工作表', run: () => window.open(sheetUrl, '_blank', 'noopener') },
    { label: '复制工作簿链接', run: () => void copy(workbookUrl, '工作簿') },
    { label: '复制工作表链接', run: () => void copy(sheetUrl, '工作表') },
    { label: '设置表格', run: configure },
    { label: '刷新表格文件', run: refresh },
  ]

  return createPortal(<div ref={element} className="eastmoney-sheet-menu" role="menu" aria-label="工作表菜单"
    onContextMenu={event => event.preventDefault()} onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) close()
    }} onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        menu.trigger.focus()
        close()
      } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault()
        const buttons = Array.from(event.currentTarget.querySelectorAll('button'))
        const index = buttons.indexOf(event.target as HTMLButtonElement)
        buttons[(index + buttons.length + (event.key === 'ArrowUp' ? -1 : 1)) % buttons.length]?.focus()
      }
    }}>
    {commands.map(command => <button key={command.label} type="button" role="menuitem" onClick={() => {
      menu.trigger.focus()
      close()
      command.run()
    }}>{command.label}</button>)}
  </div>, document.body)
}
