import React, { useEffect, useLayoutEffect, useRef, type MouseEvent, type ReactNode } from 'react'
import type { RuntimeItem, RuntimeKind } from '@/api/runtime'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { formatRuntimeNextTrigger, getRuntimeNextTriggerTitle } from './runtimeDisplay'
import { RuntimeOperationsDialogs } from './RuntimeOperationsDialogs'
import type { RuntimeOperationsController, RuntimeOperationsView as OperationsView } from './runtimeOperationsController'
import '@/directives/contextMenu.css'
import './runtimeOperations.css'

export interface RuntimeViewProps {
  view: OperationsView
  controller: RuntimeOperationsController
}

export function RuntimeOperationsView({ view, controller }: RuntimeViewProps) {
  const { device, deviceConfig, tokenVisible, revealingToken } = view
  const tokenAction = tokenVisible ? '隐藏 Token' : '读取并显示 Token'
  return <div className="runtime-operations">
    <button type="button" className="runtime-button runtime-link add-device" onClick={controller.openDeviceDialog}>
      <span aria-hidden="true">＋</span> 添加设备
    </button>
    {device && <div className="device-toolbar">
      <button type="button" className="runtime-button runtime-link muted" onClick={() => { void controller.handleDeleteDevice(device) }}>
        <span className="runtime-trash" aria-hidden="true" /> 移除设备
      </button>
      {view.connectionError && <button type="button" className="runtime-button runtime-small runtime-danger"
        onClick={controller.openTokenDialog}>重连 / 更新 Token</button>}
      {view.editingDevice ? <>
        <button type="button" className="runtime-button runtime-small" onClick={controller.stopEditingDevice}>取消</button>
        <button type="button" className="runtime-button runtime-small runtime-primary"
          onClick={controller.updateDeviceConfig}>保存</button>
      </> : <button type="button" className="runtime-button runtime-small" onClick={controller.startEditingDevice}>
        <span aria-hidden="true">⚙</span> 配置
      </button>}
    </div>}
    {device && view.editingDevice && <div className="device-edit-panel">
      <label>设备名称<input className="runtime-input" style={{ width: 200 }} placeholder="设备显示名称" value={deviceConfig.new_name}
        onChange={event => controller.patchDeviceConfig({ new_name: event.currentTarget.value })} /></label>
      {device.mode === 'remote' && <label>后端地址<input className="runtime-input" style={{ width: 280 }}
        placeholder="例如 http://192.168.1.5:8000" value={deviceConfig.server_url}
        onChange={event => controller.patchDeviceConfig({ server_url: event.currentTarget.value })} /></label>}
      <div className="device-token-row">
        <label>Token<input className="runtime-input device-token-input" value={view.tokenDisplay}
          readOnly={!tokenVisible} disabled={revealingToken} placeholder="点击右侧眼睛读取明文"
          onChange={event => controller.handleDeviceTokenInput(event.currentTarget.value)} /></label>
        <button type="button" className="runtime-button runtime-round" title={tokenAction} aria-label={tokenAction}
          disabled={revealingToken} onClick={controller.toggleDeviceTokenVisibility}>
          <span aria-hidden="true">{tokenVisible ? '◌' : '◎'}</span>
        </button>
      </div>
    </div>}
    <RuntimeTable kind="service" items={view.services} view={view} controller={controller} />
    <RuntimeTable kind="job" items={view.jobs} view={view} controller={controller} />
    {view.menu.visible && <RuntimeMenu view={view} controller={controller} />}
    <RuntimeOperationsDialogs view={view} controller={controller} />
    {!view.confirmation && !view.deviceDialog && !view.taskDialog && !view.scheduleDialog && !view.jobDialog && !view.tokenDialog
      && view.feedback && <div className={`runtime-toast ${view.feedback.type}`}
        role={view.feedback.type === 'error' ? 'alert' : 'status'}>{view.feedback.text}</div>}
  </div>
}

function RuntimeTable({ kind, items, view, controller }: RuntimeViewProps & { kind: RuntimeKind; items: RuntimeItem[] }) {
  const service = kind === 'service'
  const wrapper = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLTableSectionElement>(null)
  const sortable = service && items.filter(item => item.source === 'command').length > 1 && !view.reordering
  useLayoutEffect(() => {
    if (wrapper.current) return registerContextMenuSurface(wrapper.current, { selector: 'tbody tr[data-runtime-row]' })
  }, [])
  useEffect(() => {
    const element = body.current
    if (!sortable || !element) return
    let mounted = true
    let destroy: (() => void) | undefined
    void import('sortablejs').then(({ default: Sortable }) => {
      if (!mounted || !element.isConnected) return
      const sort = Sortable.create(element, {
        handle: '.sortable-order-handle', draggable: '.runtime-command-row', animation: 150,
        onMove: event => event.related.classList.contains('runtime-command-row'),
        onEnd({ item, oldIndex, newIndex, oldDraggableIndex, newDraggableIndex }) {
          if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
          // Restore the DOM before React reconciles the refreshed server order.
          element.insertBefore(item, element.children[oldIndex + (oldIndex > newIndex ? 1 : 0)] ?? null)
          if (oldDraggableIndex != null && newDraggableIndex != null) {
            void controller.reorderServices(oldDraggableIndex, newDraggableIndex)
          }
        },
      })
      destroy = () => sort.destroy()
    }).catch(() => { /* The table remains usable if the drag helper cannot load. */ })
    return () => { mounted = false; destroy?.() }
  }, [sortable, controller])

  const { name, command, next } = view.columnWidths
  const width = name + command + next + 144
  const addLabel = service ? '新建服务' : '新建作业'
  return <section className="runtime-section">
    <div className="runtime-section-title">
      <span>{service ? '服务' : '作业'}</span>
      <button type="button" className="runtime-button runtime-link runtime-new" title={addLabel} aria-label={addLabel}
        onClick={service ? () => controller.openCreateDialog('service') : controller.openJobCatalogDialog}>＋</button>
    </div>
    <div ref={wrapper} className="runtime-table" aria-busy={view.loading || undefined}>
      <table style={{ width }} aria-label={service ? '服务' : '作业'}>
        <colgroup>{[60, name, command, 84, next].map((cellWidth, index) => <col key={index} style={{ width: cellWidth }} />)}</colgroup>
        <thead><tr><th scope="col">序号</th><th scope="col">名称</th><th scope="col">执行</th><th scope="col">状态</th><th scope="col">下次触发</th></tr></thead>
        <tbody ref={body}>
          {items.map((item, index) => {
            const commandRow = item.source === 'command'
            const running = controller.isRuntimeItemRunning(item)
            const pending = view.busyRows.has(item.id) || !!item.actionLoading
            const disabled = pending || (!service && controller.isJobStatusButtonDisabled(item))
            const statusType = pending ? 'warning' : service ? (running ? 'success' : 'info') : controller.jobRuntimeStatusType(item)
            const title = service ? controller.getServiceStatusButtonTitle(item) : controller.getJobStatusButtonTitle(item)
            const message = commandRow ? item.command : service
              ? [item.schedule_label, item.description].filter(Boolean).join(' · ') || item.title
              : item.description || item.title
            return <tr key={item.id} data-runtime-row="" className={service && commandRow ? 'runtime-command-row' : undefined}
              onContextMenu={event => controller.handleRuntimeRowContextMenu(item, event.nativeEvent)}>
              <td>{service && commandRow ? <button type="button" className="runtime-order-badge sortable-order-handle"
                title={`拖拽调整顺序（当前第 ${index + 1} 项）`} aria-label={`拖拽调整顺序，当前第 ${index + 1} 项`}
                disabled={view.reordering}>{index + 1}</button> : <span className="runtime-order-badge">{index + 1}</span>}</td>
              <td><div className="task-name">{item.title}</div></td>
              <td><div className={`command-cell${commandRow ? '' : ' muted'}`} title={message}>{message}</div></td>
              <td><div className="status-action">
                <button type="button" className={`runtime-button runtime-round runtime-state-${statusType}`}
                  title={title} aria-label={title} disabled={disabled} aria-busy={pending || undefined}
                  onClick={() => { void (service ? controller.handleServiceStatusClick(item) : controller.handleJobStatusClick(item)) }}>
                  {pending ? <span aria-hidden="true" className="runtime-state-icon loading" /> :
                    <svg aria-hidden="true" className="runtime-state-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor">
                      <circle cx="8" cy="8" r="6.5" />
                      {running ? <path d="M6.5 6v4m3-4v4" strokeLinecap="round" /> :
                        <path d="M6.75 5.4 10.65 8l-3.9 2.6Z" strokeLinejoin="round" />}
                    </svg>}
                </button>
              </div></td>
              <td><div className="runtime-next-cell">
                <span className={`runtime-next-trigger${running ? ' running' : ''}${!service && !commandRow && !item.enabled ? ' disabled' : ''}`}
                  title={getRuntimeNextTriggerTitle(item)}>{formatRuntimeNextTrigger(item)}</span>
              </div></td>
            </tr>
          })}
        </tbody>
      </table>
      {!items.length && <div className="runtime-empty" style={{ width }}>No Data</div>}
      {view.loading && <div className="runtime-loading-mask" role="status" aria-label="正在加载运行状态" />}
    </div>
  </section>
}

function RuntimeMenu({ view, controller }: RuntimeViewProps) {
  const { target, x, y } = view.menu
  const menu = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = menu.current
    if (!element) return
    const bounds = element.getBoundingClientRect()
    element.style.left = `${Math.max(0, Math.min(x, innerWidth - bounds.width - 4))}px`
    element.style.top = `${Math.max(0, Math.min(y, innerHeight - bounds.height - 4))}px`
  }, [x, y, target])

  function option(text: string, icon: string, action: () => void, danger = false): ReactNode {
    return <button type="button" className={`context-menu-item${danger ? ' danger' : ''}`} onClick={action}>
      <span aria-hidden="true">{icon}</span><span>{text}</span>
    </button>
  }
  if (!target) return null
  return <div ref={menu} className="runtime-context-menu" style={{ left: x, top: y }}
    onClick={(event: MouseEvent) => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
    {target.kind === 'job' && target.source === 'command' && controller.isRuntimeItemRunning(target)
      && option('停止', 'Ⅱ', controller.handleRuntimeContextExecute)}
    {controller.canConfigureRuntimeItem(target)
      && option(controller.runtimeConfigureLabel(target), '⚙', controller.handleRuntimeContextConfigure)}
    {controller.runtimeItemSupportsAction(target, 'inspect')
      && option(controller.runtimeInspectLabel(target), '◎', controller.handleRuntimeContextInspect)}
    {controller.runtimeItemSupportsAction(target, 'wake')
      && option(controller.runtimeWakeLabel(target), '▷', controller.handleRuntimeContextWake)}
    {controller.runtimeItemSupportsAction(target, 'restart')
      && option(controller.runtimeRestartLabel(target), '⟳', controller.handleRuntimeContextRestart)}
    {controller.runtimeItemSupportsAction(target, 'reset') && option('重置状态', '⟳', controller.handleRuntimeContextReset, true)}
    {option('日志', '▤', controller.handleRuntimeContextLogs)}
    {controller.canDeleteRuntimeItem(target) && option('删除', '×', controller.handleRuntimeContextDelete, true)}
  </div>
}
