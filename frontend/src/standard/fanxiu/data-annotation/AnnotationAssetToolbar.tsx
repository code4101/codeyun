import React, { useRef, type ReactNode } from 'react'
import './annotationAssetToolbar.css'

const modes = [
  { value: 'business', label: '资产树' },
  { value: 'scene', label: '识别层' },
  { value: 'recognitionOps', label: '识别运维' },
] as const

export type AssetTreeViewMode = typeof modes[number]['value']

export interface AnnotationAssetToolbarSurface {
  target: HTMLDivElement
  mode: AssetTreeViewMode
  searchText: string
  canCollapse: boolean
  hasDevice: boolean
  aligning: boolean
  saving: boolean
  burstRunning: boolean
  matrix: { text: string; loading: boolean; recomputing: boolean; missing: boolean }
  setMode(mode: AssetTreeViewMode): void
  setSearchText(text: string): void
  search(): void
  collapse(): void
  align(): void
  addFolder(): void
  saveFrame(): void
  openBurst(): void
  recompute(): void
}

const iconPaths = {
  fold: 'M896 192H128v128h768zm0 256H384v128h512zm0 256H128v128h768zM320 384 128 512l192 128z',
  align: 'M512 896a384 384 0 1 0 0-768 384 384 0 0 0 0 768m0 64a448 448 0 1 1 0-896 448 448 0 0 1 0 896M512 96a32 32 0 0 1 32 32v192a32 32 0 0 1-64 0V128a32 32 0 0 1 32-32m0 576a32 32 0 0 1 32 32v192a32 32 0 1 1-64 0V704a32 32 0 0 1 32-32M96 512a32 32 0 0 1 32-32h192a32 32 0 0 1 0 64H128a32 32 0 0 1-32-32m576 0a32 32 0 0 1 32-32h192a32 32 0 1 1 0 64H704a32 32 0 0 1-32-32',
  folder: 'M128 192v640h768V320H485.76L357.504 192zm-32-64h287.872l128.384 128H928a32 32 0 0 1 32 32v576a32 32 0 0 1-32 32H96a32 32 0 0 1-32-32V160a32 32 0 0 1 32-32m384 416V416h64v128h128v64H544v128h-64V608H352v-64z',
  frame: 'M160 160v704h704V160zm-32-64h768a32 32 0 0 1 32 32v768a32 32 0 0 1-32 32H128a32 32 0 0 1-32-32V128a32 32 0 0 1 32-32M384 288q64 0 64 64t-64 64-64-64 64-64M185.408 876.992l-50.816-38.912L350.72 556.032a96 96 0 0 1 134.592-17.856l1.856 1.472 122.88 99.136a32 32 0 0 0 44.992-4.864l216-269.888 49.92 39.936-215.808 269.824-.256.32a96 96 0 0 1-135.04 14.464l-122.88-99.072-.64-.512a32 32 0 0 0-44.8 5.952z',
  search: 'm795.904 750.72 124.992 124.928a32 32 0 0 1-45.248 45.248L750.656 795.904a416 416 0 1 1 45.248-45.248zM480 832a352 352 0 1 0 0-704 352 352 0 0 0 0 704',
}

type ToolbarIcon = keyof typeof iconPaths

function Icon({ name }: { name: ToolbarIcon }) {
  return <svg aria-hidden="true" className="annotation-asset-icon" viewBox="0 0 1024 1024">
    <path fill="currentColor" d={iconPaths[name]} />
  </svg>
}

function Action({ label, title = label, icon, loading, disabled, active, onClick, children }: {
  label?: string; title?: string; icon?: ToolbarIcon; loading?: boolean; disabled?: boolean
  active?: boolean; onClick(): void; children?: ReactNode
}) {
  return <button type="button" className={`annotation-asset-action${active ? ' is-active' : ''}`}
    aria-label={label} title={title} aria-busy={loading || undefined} disabled={disabled || loading} onClick={onClick}>
    {loading ? <span aria-hidden="true" className="annotation-asset-spinner" /> : icon && <Icon name={icon} />}
    {children}
  </button>
}

export default function AnnotationAssetToolbar({ surface }: { surface: AnnotationAssetToolbarSurface }) {
  const search = useRef<HTMLInputElement>(null)
  const { mode, matrix } = surface
  return <div className="annotation-panel-head">
    <div className="annotation-panel-actions">
      <label className="asset-view-picker">
        <select className="asset-view-select" aria-label="资产树视图" value={mode}
          onChange={event => surface.setMode(event.currentTarget.value as AssetTreeViewMode)}>
          {modes.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </label>
      {mode === 'recognitionOps' ? <div className="recognition-ops-toolbar">
        <span>{matrix.text}</span>
        <Action loading={matrix.loading || matrix.recomputing} disabled={!surface.hasDevice}
          title={matrix.missing ? '生成当前资产树的识别矩阵' : '按当前资产树签名重算识别矩阵'} onClick={surface.recompute}>
          {matrix.recomputing ? '重算中' : matrix.missing ? '生成矩阵' : '重算脏节点'}
        </Action>
      </div> : <>
        <div className="asset-frame-search">
          <Icon name="search" />
          <input ref={search} aria-label="编号/名称" placeholder="编号/名称" value={surface.searchText}
            onChange={event => surface.setSearchText(event.currentTarget.value)} onKeyDown={event => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing && event.keyCode !== 229) surface.search()
            }} />
          {surface.searchText && <button type="button" className="asset-frame-search-clear" aria-label="清空搜索"
            onClick={() => { surface.setSearchText(''); search.current?.focus() }}>×</button>}
        </div>
        <Action label="全部折叠资产树" title="全部折叠" icon="fold" disabled={!surface.canCollapse} onClick={surface.collapse} />
        <Action label="对齐凡修信息窗当前场景" icon="align" loading={surface.aligning} disabled={!surface.hasDevice} onClick={surface.align} />
        {mode === 'business' && <Action label="新建分组" icon="folder" onClick={surface.addFolder} />}
        <Action label="保存当前帧" icon="frame" loading={surface.saving} disabled={!surface.hasDevice} onClick={surface.saveFrame} />
        <Action label="连拍管理" active={surface.burstRunning} disabled={!surface.hasDevice} onClick={surface.openBurst}>
          {surface.burstRunning ? '连拍中' : '连拍'}
        </Action>
      </>}
    </div>
  </div>
}
