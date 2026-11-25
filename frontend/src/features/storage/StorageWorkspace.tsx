import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import type { AccountSession } from '@/features/account/accountSession'
import {
  DEVICE_ROOT_SENTINEL, NODE_PAGE_SIZE, canDeleteNode, formatBytes, formatDeleteTask, formatFileCount,
  formatSizePercent, formatTime, getNodeSiblingMaxBytes, getNodeSiblingTotalBytes, getNodeSize,
  getUsageLevelStyle, getWechatStorageNodeDescription, sizeBarColorModeOptions, sizeBarModeOptions,
  sizeValueModeOptions, type StorageNode, type StorageVisibleRow,
} from './storageModel'
import { StorageController, duplicateScopeKey, type StorageSource } from './storageController'
import './storageWorkspace.css'

const DuplicateAnalysis = lazy(() => import('./StorageDuplicateAnalysis'))

export function StorageRoute({ source, account }: { source: StorageSource; account: AccountSession }) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <StorageWorkspace key={source + ':' + account.getGeneration()} source={source} /> : null
}

type MenuPosition = { x: number; y: number }
type Menu = MenuPosition & ({ kind: 'table' } | { kind: 'node'; node: StorageNode })

function menuPosition(event: React.MouseEvent, height: number): MenuPosition {
  event.preventDefault()
  event.stopPropagation()
  const box = event.currentTarget.getBoundingClientRect()
  const x = event.clientX || box.left
  const y = event.clientY || box.bottom
  return {
    x: Math.max(8, Math.min(x, window.innerWidth - 188)),
    y: Math.max(8, Math.min(y, window.innerHeight - height - 8)),
  }
}

export function StorageWorkspace({ source }: { source: StorageSource }) {
  const [workspace] = useState(() => new StorageController(source))
  useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const [loadAttempt, retry] = useState(0)
  const [menu, setMenu] = useState<Menu | null>(null)
  const [pendingDelete, setPendingDelete] = useState<{ entryId: string; node: StorageNode } | null>(null)
  const table = useRef<HTMLDivElement>(null)
  const scrollRequest = workspace.scrollRequest

  useEffect(() => {
    const controller = new AbortController()
    void workspace.initialize(controller.signal)
    return () => {
      controller.abort()
      workspace.dispose()
    }
  }, [workspace, loadAttempt])

  useLayoutEffect(() => {
    const shell = table.current
    if (shell) shell.scrollTo({ left: scrollRequest.left, top: scrollRequest.top })
  }, [scrollRequest])

  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    window.addEventListener('click', close)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('keydown', onKey)
    }
  }, [menu])

  const root = workspace.selectedRoot
  const placeholder = root?.system ? '留空列出磁盘，也可输入绝对路径'
    : workspace.isWechat ? '留空表示当前范围根，也可输入微信相关绝对路径'
    : '留空表示磁盘根目录，或输入相对路径'
  const duplicateRequest = workspace.activeView === 'duplicates' ? workspace.duplicateRequest : null
  const browsingDisabled = workspace.loadingDevices || workspace.loadingRoots || !workspace.canBrowse

  return <div className="storage-page">
    <form className="storage-toolbar" onSubmit={event => {
      event.preventDefault()
      setMenu(null)
      workspace.openDirectory()
    }}>
      <div className="storage-fields">
        <label className="storage-field storage-field-device">
          <span className="storage-field-label">设备</span>
          <select value={workspace.entryId} className="storage-select" disabled={workspace.loadingDevices}
            onChange={event => { setMenu(null); void workspace.loadDevice(event.target.value) }}>
            {!workspace.entryId && <option value="">选择设备</option>}
            {workspace.devices.map(device => <option key={device.id} value={device.id}>{device.name || device.device_id}</option>)}
          </select>
        </label>
        <label className="storage-field storage-field-root">
          <span className="storage-field-label">范围</span>
          <select value={root?.key ?? ''} className="storage-select" disabled={browsingDisabled}
            onChange={event => { setMenu(null); workspace.changeRoot(event.target.value) }}>
            {!root && <option value="">选择范围</option>}
            {workspace.roots.map(item => <option key={item.key} value={item.key} title={item.path}>{item.label}</option>)}
          </select>
        </label>
        <label className="storage-field storage-field-path">
          <span className="storage-field-label">路径</span>
          <input type="text" value={workspace.path} placeholder={placeholder} disabled={browsingDisabled}
            onChange={event => workspace.changePath(event.target.value)} />
        </label>
      </div>
      <div className="storage-actions">
        <button type="submit" className="storage-control-button storage-primary" disabled={browsingDisabled || workspace.loading}>进入</button>
        <button type="button" className="storage-control-button" title="刷新当前目录" aria-label="刷新当前目录"
          disabled={browsingDisabled || !workspace.request || workspace.loading || workspace.refreshing}
          onClick={() => { setMenu(null); void workspace.reload() }}>↻</button>
        <button type="button" className="storage-help-button" aria-label="TreeSize说明"
          title="大小可切换包含总量或直接文件口径；条形图会跟随大小口径，并可单独切换参照和配色。">?</button>
      </div>
    </form>

    {workspace.notice && <div role={workspace.notice.kind === 'error' ? 'alert' : 'status'} className={'storage-notice ' + workspace.notice.kind}>
      {workspace.notice.message}
    </div>}
    {workspace.loadingDevices ? <section className="storage-empty" role="status">正在读取设备</section>
      : workspace.deviceError ? <section className="storage-error" role="alert">
        {workspace.deviceError}
        <button type="button" className="storage-control-button" onClick={() => retry(attempt => attempt + 1)}>重试</button>
      </section>
        : !workspace.devices.length ? <section className="storage-empty">
          {workspace.isWechat ? '当前没有可用微信目录' : '当前没有可用设备，请先在运行管理里添加本机或远程设备。'}
        </section> : <>
          {!workspace.isWechat && <nav className="storage-view-tabs" aria-label="TreeSize子页">
            <button type="button" className={workspace.activeView === 'tree' ? 'is-active' : ''} aria-pressed={workspace.activeView === 'tree'}
              onClick={() => { setMenu(null); workspace.setView('tree') }}>目录树</button>
            <button type="button" className={workspace.activeView === 'duplicates' ? 'is-active' : ''} aria-pressed={workspace.activeView === 'duplicates'}
              onClick={() => { setMenu(null); workspace.setView('duplicates') }}>重复文件</button>
          </nav>}
          {workspace.activeView === 'tree' ? <StorageTree workspace={workspace} table={table} menu={menu}
            onOpenTableMenu={event => setMenu({ kind: 'table', ...menuPosition(event, 280) })}
            onOpenNodeMenu={(event, node) => setMenu({ kind: 'node', node, ...menuPosition(event, 42) })} />
            : duplicateRequest && duplicateRequest.absolute_path !== DEVICE_ROOT_SENTINEL
              ? <Suspense fallback={<section className="storage-empty" role="status">正在加载重复文件分析</section>}>
                <DuplicateAnalysis key={duplicateScopeKey(workspace.entryId, duplicateRequest)} entryId={workspace.entryId} request={duplicateRequest} />
              </Suspense> : <section className="storage-empty duplicate-prerequisite">请先进入具体磁盘或目录，再分析重复文件。</section>}
        </>}
    {menu && createPortal(<div className={'storage-context-menu' + (menu.kind === 'table' ? ' storage-config-menu' : '')}
      style={{ left: menu.x, top: menu.y }} aria-label={menu.kind === 'table' ? '大小设置' : '文件操作'}
      onClick={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
      {menu.kind === 'node' ? <button type="button" className="storage-menu-item is-danger"
        disabled={!canDeleteNode(menu.node) || Boolean(workspace.deleteSubmittingNodeId)}
        onClick={() => { setPendingDelete({ entryId: workspace.entryId, node: menu.node }); setMenu(null) }}>
        {canDeleteNode(menu.node) ? '永久删除' : '根目录不可删除'}
      </button> : <>
        <StorageOptions label="大小" options={sizeValueModeOptions} current={workspace.sizeValueMode}
          select={mode => { workspace.setSizeValueMode(mode); setMenu(null) }} />
        <StorageOptions label="参照" options={sizeBarModeOptions} current={workspace.sizeBarMode}
          select={mode => { workspace.setSizeBarMode(mode); setMenu(null) }} />
        <StorageOptions label="颜色" options={sizeBarColorModeOptions} current={workspace.sizeBarColorMode}
          select={mode => { workspace.setSizeBarColorMode(mode); setMenu(null) }} />
      </>}
    </div>, document.body)}
    {pendingDelete && <DeleteDialog node={pendingDelete.node} close={() => setPendingDelete(null)} confirm={() => {
      void workspace.deleteNode(pendingDelete.entryId, pendingDelete.node)
      setPendingDelete(null)
    }} />}
  </div>
}

function StorageOptions<Value extends string>({ label, options, current, select }: {
  label: string; options: { value: Value; label: string }[]; current: Value; select: (value: Value) => void
}) {
  return <div className="storage-config-menu-section">
    <strong>{label}</strong>
    {options.map(option => <button type="button" key={option.value} className={'storage-menu-item' + (option.value === current ? ' is-active' : '')}
      aria-pressed={option.value === current} onClick={() => select(option.value)}>{option.label}</button>)}
  </div>
}

function StorageTree({ workspace, table, menu, onOpenTableMenu, onOpenNodeMenu }: {
  workspace: StorageController
  table: React.RefObject<HTMLDivElement | null>
  menu: Menu | null
  onOpenTableMenu: (event: React.MouseEvent<HTMLTableCellElement>) => void
  onOpenNodeMenu: (event: React.MouseEvent<HTMLTableRowElement>, node: StorageNode) => void
}) {
  const visibleRows = workspace.visibleRows()
  const readSize = (node: StorageNode) => getNodeSize(node, workspace.sizeValueMode)
  const totals = workspace.nodes.reduce((stats, node) => {
    const size = readSize(node)
    if (node.isDir) stats.directories += 1
    if (size == null) stats.unknown += 1
    else {
      stats.bytes += size
      stats.maximum = Math.max(stats.maximum, size)
    }
    return stats
  }, { directories: 0, unknown: 0, bytes: 0, maximum: 0 })
  const barMode = sizeBarModeOptions.find(option => option.value === workspace.sizeBarMode) ?? sizeBarModeOptions[0]
  const sizeMode = sizeValueModeOptions.find(option => option.value === workspace.sizeValueMode) ?? sizeValueModeOptions[0]
  const colorMode = sizeBarColorModeOptions.find(option => option.value === workspace.sizeBarColorMode) ?? sizeBarColorModeOptions[0]
  const rootPath = workspace.selectedRoot?.absolutePath ?? ''
  const activeDeleteTask = workspace.activeDeleteTask

  return <>
    <section className="storage-summary">
      <span className="summary-path" title={workspace.currentDisplayPath}><strong>当前位置</strong><code>{workspace.currentDisplayPath}</code></span>
      <span><strong>当前层</strong>{workspace.nodes.length} 项</span>
      <span><strong>已知大小</strong>{formatBytes(totals.bytes)}</span>
      <span><strong>目录</strong>{totals.directories}</span>
      <span><strong>文件</strong>{workspace.nodes.length - totals.directories}</span>
      {totals.unknown > 0 && <span><strong>未统计</strong>{totals.unknown}</span>}
      {activeDeleteTask && <span className={'summary-delete-task is-' + activeDeleteTask.status} title={activeDeleteTask.path}>
        <strong>删除任务</strong>{formatDeleteTask(activeDeleteTask)}
      </span>}
    </section>
    <div ref={table} className="storage-table-shell" aria-busy={workspace.loading || workspace.loadingRoots}
      onScroll={event => workspace.recordScroll(event.currentTarget.scrollTop, event.currentTarget.scrollLeft)}>
      {workspace.loadError ? <div className="storage-error" role="alert">{workspace.loadError}</div>
        : !visibleRows.length ? <div className="storage-empty" role="status">
          {workspace.loading || workspace.loadingRoots ? '正在加载目录' : '当前范围没有可展示的文件或目录。'}
        </div>
          : <table className={'storage-table' + (workspace.isWechat ? ' is-wechat-storage' : '')} aria-label="目录大小树">
            <thead>
              <tr className="storage-table-head">
                <th className="storage-cell storage-cell-name" scope="col">名称</th>
                <th className="storage-cell storage-cell-size storage-configurable-head" title={'右键配置：' + sizeMode.label}
                  scope="col" tabIndex={0} onContextMenu={onOpenTableMenu}>大小</th>
                <th className="storage-cell storage-cell-percent storage-configurable-head" title={'右键配置：' + barMode.label + ' / ' + colorMode.label}
                  scope="col" tabIndex={0} onContextMenu={onOpenTableMenu}>{barMode.columnTitle}</th>
                <th className="storage-cell storage-cell-count" scope="col">文件数/剩余</th>
                <th className="storage-cell storage-cell-time" scope="col">修改时间</th>
                <th className="storage-cell storage-cell-path" scope="col">{workspace.isWechat ? '说明' : '路径'}</th>
                <th className="storage-cell storage-cell-spacer" scope="col" aria-hidden="true" />
              </tr>
            </thead>
            <tbody>{visibleRows.map(row => <StorageTreeRow key={row.id} {...{ row, workspace, rootPath, menu, onOpenNodeMenu }}
              globalMaximum={totals.maximum} />)}</tbody>
          </table>}
    </div>
  </>
}

function StorageTreeRow({ row, workspace, rootPath, menu, onOpenNodeMenu, globalMaximum }: {
  row: StorageVisibleRow
  workspace: StorageController
  rootPath: string
  menu: Menu | null
  onOpenNodeMenu: (event: React.MouseEvent<HTMLTableRowElement>, node: StorageNode) => void
  globalMaximum: number
}) {
  if (row.kind === 'more') return <tr className="storage-table-row storage-more-row">
    <td className="storage-cell storage-more-cell" colSpan={7}>
      <button type="button" className="load-more-button" style={{ paddingInlineStart: row.depth * 18 }} onClick={() => workspace.revealMore(row)}>
        <span className="storage-entry-toggle more-toggle">...</span>
        <span>再显示 {Math.min(NODE_PAGE_SIZE, row.remainingCount)} 项</span>
        <small>已显示 {row.visibleCount} / {row.totalCount}</small>
      </button>
    </td>
  </tr>

  const { node } = row
  const mode = workspace.sizeValueMode
  const size = getNodeSize(node, mode)
  const denominator = workspace.sizeBarMode === 'globalMax' ? globalMaximum
    : workspace.sizeBarMode === 'siblingTotal' ? getNodeSiblingTotalBytes(node, mode)
    : getNodeSiblingMaxBytes(node, mode)
  const percent = size != null && denominator > 0 ? (size / denominator) * 100 : null
  const barWidth = percent != null && percent > 0 ? Math.max(2, Math.min(100, percent)) : 0
  const contextTarget = menu?.kind === 'node' && menu.node.id === node.id
  const description = workspace.isWechat ? getWechatStorageNodeDescription(node, rootPath) : null
  const label = <><span className={'storage-entry-icon ' + (node.isDir ? 'entry-icon-dir' : 'entry-icon-file')}
    aria-hidden="true">{node.isDir ? '📁' : '▤'}</span><span className="storage-entry-name" title={node.name}>{node.name}</span></>

  return <tr className={'storage-table-row' + (contextTarget ? ' is-context-target' : '')}
    onContextMenu={workspace.isWechat ? undefined : event => onOpenNodeMenu(event, node)}>
    <td className="storage-cell storage-cell-name">
      {node.isDir ? <button type="button" className="storage-entry-button" style={{ paddingInlineStart: node.depth * 18 }}
        disabled={node.loading || workspace.loading} aria-expanded={node.expanded} onClick={() => workspace.toggleNode(node)}>
        <span className="storage-entry-toggle" aria-hidden="true">{node.loading ? '…' : node.expanded ? '−' : '+'}</span>
        {label}
      </button> : <div className="storage-entry-label" style={{ paddingInlineStart: node.depth * 18 }}>
        <span className="storage-entry-toggle" />{label}
      </div>}
      {node.loadError && <div className="storage-node-error" role="alert">{node.loadError}</div>}
    </td>
    <td className="storage-cell storage-cell-size">{formatBytes(size)}</td>
    <td className="storage-cell storage-cell-percent">
      <div className={'usage-bar' + (percent == null ? ' is-unknown' : '')} style={getUsageLevelStyle(node, workspace.sizeBarColorMode) as React.CSSProperties}>
        <span className="usage-fill" style={{ width: String(barWidth) + '%' }} />
        <span className="usage-text">{percent == null ? '--' : formatSizePercent(percent)}</span>
      </div>
    </td>
    <td className="storage-cell storage-cell-count">{formatFileCount(node)}</td>
    <td className="storage-cell storage-cell-time">{formatTime(node.modifiedAt)}</td>
    <td className="storage-cell storage-cell-path"><span title={description?.detail ?? node.path}>{description?.brief ?? node.path}</span></td>
    <td className="storage-cell storage-cell-spacer" aria-hidden="true" />
  </tr>
}

function DeleteDialog({ node, close, confirm }: { node: StorageNode; close: () => void; confirm: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="storage-delete-dialog" aria-label="确认永久删除" onClose={close}>
    <h2>确认永久删除</h2>
    <p>将永久删除{node.isDir ? '目录' : '文件'} <code>{node.path}</code></p>
    <p>此操作会绕过回收站，删除后不可恢复。</p>
    <div className="storage-actions">
      <button type="button" className="storage-control-button" autoFocus onClick={() => dialog.current?.close()}>取消</button>
      <button type="button" className="storage-control-button storage-danger" onClick={confirm}>永久删除</button>
    </div>
  </dialog>
}
