import React, { useRef } from 'react'
import { dockSideLabels, dockSides } from '@/components/docking/dockLayout'
import type { ReactDockState } from '@/components/docking/reactDockState'
import type { ProjectionControl } from './WindowProjectionWorkspace'
import type { ProjectionView } from './windowProjectionController'

export function ProjectionToolbar({ view, controller, dock }: { view: ProjectionView; controller: ProjectionControl; dock: ReactDockState }) {
  const menu = useRef<HTMLDetailsElement>(null)
  const { selected, busy, status, streamAvailable, streamActive, streamEnabled, autoUpdate, rateValue, rateUnit, displayScale, zoom } = view

  function closeMenu() {
    if (menu.current) {
      menu.current.open = false
      menu.current.querySelector('summary')?.focus()
    }
  }

  return <header className="projection-toolbar">
    <details ref={menu} className="projection-menu" onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
    }} onKeyDown={event => {
      if (event.key === 'Escape') closeMenu()
    }}>
      <summary>窗口</summary>
      <div className="projection-menu-items">
        <div role="group" aria-label="区域">
          <span>区域</span>
          {dockSides.map(side => <label key={side}>
            <input type="checkbox" checked={dock.layout.regions[side].visible} onChange={() => { dock.toggleRegion(side); closeMenu() }} />
            {dockSideLabels[side]}
          </label>)}
        </div>
        <button type="button" onClick={() => { dock.reset(); closeMenu() }}>恢复默认布局</button>
      </div>
    </details>
    <div className="projection-toolbar-actions">
      <button type="button" className="menu-refresh" disabled={busy || !selected} title="刷新画面" onClick={() => void controller.current?.refresh()}>↻ 刷新</button>
      {streamAvailable && <div className="period-setting">
        <select value={streamEnabled ? 'video' : 'capture'} aria-label="画面传输方式" onChange={event => controller.current?.setStreamEnabled(event.target.value === 'video')}>
          <option value="video">实时视频</option><option value="capture">清晰截图</option>
        </select>
      </div>}
      {!streamActive && <div className="update-modes" role="group" aria-label="画面更新方式">
        <label title="开启后按设置的频率同步画面；关闭后，操作会自动触发更新">
          <input checked={autoUpdate} type="checkbox" onChange={event => controller.current?.setAutoUpdate(event.target.checked)} />自动更新
        </label>
        {autoUpdate && <div className="period-setting">
          <input value={rateValue} type="number" min={rateUnit === 'seconds' ? 1 / 30 : 1 / 3600} max={rateUnit === 'seconds' ? 3600 : 30}
            step="any" aria-label="自动更新频率" onChange={event => controller.current?.setRateValue(event.target.value)}
            onBlur={() => controller.current?.normalizeRate()} />
          <select value={rateUnit} aria-label="更新频率单位" onChange={event => controller.current?.setRateUnit(event.target.value === 'fps' ? 'fps' : 'seconds')}>
            <option value="seconds">秒 / 帧</option><option value="fps">FPS</option>
          </select>
        </div>}
      </div>}
      <div className="zoom-toolbar" role="toolbar" aria-label="画面缩放">
        <button type="button" disabled={!selected || displayScale <= .1} aria-label="缩小画面" title="缩小画面" onClick={() => controller.current?.stepZoom(-1)}>−</button>
        <span className="zoom-value" aria-live="polite">{Math.round(displayScale * 100)}%</span>
        <button type="button" disabled={!selected || displayScale >= 4} aria-label="放大画面" title="放大画面" onClick={() => controller.current?.stepZoom(1)}>＋</button>
        <button type="button" disabled={!selected} aria-pressed={zoom === 'fit'} onClick={() => controller.current?.changeZoom('fit')}>适应窗口</button>
        <button type="button" disabled={!selected} aria-pressed={zoom === 1} title="按原始像素显示" onClick={() => controller.current?.changeZoom(1)}>100%</button>
        <button type="button" disabled={busy || !view.token} title="截图并复制" onClick={() => void controller.current?.screenshot()}>截图</button>
      </div>
      <div className="status-bar" title={status}>
        {autoUpdate && !streamActive && <span className="sync-stats">{view.pageHidden ? '自动更新已暂停' : `自动 · ${view.syncStats || '正在同步…'}`}</span>}
        <span title="左／右／中键、双击、横向／纵向滚动；拖拽松手后执行">{busy ? '正在执行操作…' : status}</span>
      </div>
    </div>
  </header>
}
