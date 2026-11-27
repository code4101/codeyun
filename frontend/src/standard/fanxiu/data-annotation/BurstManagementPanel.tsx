import React, { useId, useState, type ComponentProps, type ReactNode } from 'react'
import { StandardPagination } from '@/components/StandardPagination'
import { AnnotationDialog } from './AnnotationDialog'
import type { AnnotationBurstPanel } from './annotationControls'
import './burstManagementPanel.css'

function ActionButton({ variant, loading, children, disabled, ...props }: ComponentProps<'button'> & {
  variant?: string
  loading?: boolean
  children: ReactNode
}) {
  const className = ['el-button', 'el-button--small', variant, disabled && 'is-disabled', loading && 'is-loading']
    .filter(Boolean).join(' ')
  return <button {...props} type="button" className={className} disabled={disabled || loading}>
    {loading && <span className="burst-action-spinner" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
        <path d="M12 2.25v4.5m0 10.5v4.5M2.25 12h4.5m10.5 0h4.5" />
        <path d="M12 2.25v4.5m0 10.5v4.5M2.25 12h4.5m10.5 0h4.5" transform="rotate(45 12 12)" />
      </svg>
    </span>}
    <span>{children}</span>
  </button>
}

export default function BurstManagementPanel({ panel }: { panel: AnnotationBurstPanel }) {
  const [confirmClear, setConfirmClear] = useState(false)
  const clearDescription = useId()
  const { running, importing, clearing, loading, saved, skipped, total, items, selected, previews } = panel
  return <>
    <AnnotationDialog name="burst" title="连拍管理" close={panel.close}>
      <div className="burst-toolbar">
        <span className="burst-summary">{running ? '连拍中' : '已停止'}，已存 {saved}，跳过 {skipped}，缓存 {total}</span>
        <div className="burst-actions">
          <ActionButton variant={running ? 'el-button--primary' : 'el-button--default'} disabled={importing}
            onClick={panel.toggleCapture}>{running ? '停止连拍' : '开始连拍'}</ActionButton>
          <ActionButton variant="el-button--primary is-plain" loading={importing} disabled={!selected.length || importing}
            onClick={panel.saveSelected}>保存选中</ActionButton>
          <ActionButton loading={loading} onClick={panel.refresh}>刷新</ActionButton>
          <ActionButton variant="el-button--danger is-plain" disabled={!total || clearing}
            onClick={() => setConfirmClear(true)}>清空</ActionButton>
        </div>
      </div>
      <div className="burst-grid" aria-busy={loading}>
        {items.map(({ filename }) => {
          const checked = selected.includes(filename)
          return <div key={filename} className={checked ? 'burst-card is-selected' : 'burst-card'}
            onClick={() => panel.toggleSelection(filename)}>
            <label className={checked ? 'el-checkbox burst-card-check is-checked' : 'el-checkbox burst-card-check'}
              onClick={event => event.stopPropagation()}>
              <span className={checked ? 'el-checkbox__input is-checked' : 'el-checkbox__input'}>
                <input className="el-checkbox__original" type="checkbox" aria-label={filename} checked={checked}
                  onChange={() => panel.toggleSelection(filename)} />
                <span className="el-checkbox__inner" />
              </span>
            </label>
            {previews[filename] ? <img src={previews[filename]} alt={filename} /> : <div className="burst-card-empty">加载中</div>}
            <div className="burst-card-meta"><span>{filename}</span></div>
          </div>
        })}
        {!items.length && <div className="burst-empty">暂无连拍缓存</div>}
        {loading && <div className="el-loading-mask" aria-hidden="true">
          <div className="el-loading-spinner">
            <svg viewBox="0 0 50 50" className="circular">
              <circle className="path" cx="25" cy="25" r="20" fill="none" />
            </svg>
          </div>
        </div>}
      </div>
      <div className="burst-pager">
        <StandardPagination page={panel.page} pageSize={panel.pageSize} total={total}
          showPageSize={false} showFixedPageSize onPageChange={panel.changePage} />
      </div>
    </AnnotationDialog>
    {confirmClear && <AnnotationDialog title="清空连拍" descriptionId={clearDescription}
      close={() => setConfirmClear(false)} centered>
      <div className="burst-clear-question">
        <svg viewBox="0 0 1024 1024" aria-hidden="true">
          <path fill="currentColor" d="M512 64a448 448 0 1 1 0 896 448 448 0 0 1 0-896m0 192a58.43 58.43 0 0 0-58.24 63.744l23.36 256.384a35.072 35.072 0 0 0 69.76 0l23.296-256.384A58.43 58.43 0 0 0 512 256m0 512a51.2 51.2 0 1 0 0-102.4 51.2 51.2 0 0 0 0 102.4" />
        </svg>
        <p id={clearDescription}>清空全部连拍缓存？</p>
      </div>
      <div className="burst-clear-actions">
        <button type="button" className="el-button" onClick={() => setConfirmClear(false)}>Cancel</button>
        <button type="button" className="el-button el-button--primary" data-dialog-default
          onClick={() => { setConfirmClear(false); panel.clear() }}>OK</button>
      </div>
    </AnnotationDialog>}
  </>
}
