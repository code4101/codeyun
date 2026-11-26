import React, { Fragment, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { ResourceExplorerView } from '@/components/resource-explorer/ResourceExplorerView'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
import { useScrollTail } from '@/components/useScrollTail'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { WorkbookDialog } from '@/standard/notes/sheets-manager/WorkbookControls'
import { createVideoResources, folderDraftId, itemId, videoResourceLabels, type VideoResourcesController, type VideoResourcesModel } from './videoResourcesController'
import { transcriptSearch } from './transcriptSearch'
import { subtitleStageLabels } from './subtitleStage'
import { videoDurationScale } from './videoTimeline'
import './videoResourcesTool.css'

export interface StudyResourceHandle {
  add(): void
  openSearch(): void
  visible(): boolean
}

interface Props extends VideoResourcesModel {
  id: string
  positions: Readonly<Record<string, number>>
  onPanel: (id: string, panel: StudyResourceHandle | null) => void
  onImporting?: (importing: boolean) => void
}

type View = ReturnType<VideoResourcesController['getSnapshot']>
const submenuEntries = [{ kind: 'grouping', label: '分组视图' }, { kind: 'order', label: '排序' }] as const
const orderOptions = [{ id: 'asc', label: '升序' }, { id: 'desc', label: '降序' }] as const

function clockLabel(seconds: number, includeHours = false) {
  const hours = Math.floor(seconds / 3600)
  const minutes = String(Math.floor(seconds / 60) % 60).padStart(2, '0')
  const rest = String(Math.floor(seconds) % 60).padStart(2, '0')
  return hours || includeHours ? `${hours}:${minutes}:${rest}` : `${minutes}:${rest}`
}

function DurationBar({ duration, position }: { duration: number; position?: number }) {
  const scale = videoDurationScale(duration, position)
  if (!scale) return null
  const details = [`片长 ${clockLabel(duration)}`, `每格 1 小时，共 ${scale.hours} 格`]
  if (scale.bookmark !== undefined) details.push(`上次观看位置 ${clockLabel(scale.bookmark)}`)
  const description = details.join(' · ')
  return <span className="video-duration-bar" role="img" aria-label={description} title={description}>
    <span className="duration-fill" style={{ width: `${scale.fill}%` }} />
    {scale.hours > 1 && <span className="duration-ticks" style={{ backgroundSize: `${100 / scale.hours}% 100%` }} />}
    {scale.bookmarkOffset !== undefined && <span className="duration-bookmark" style={{ left: `${scale.bookmarkOffset}%` }} />}
  </span>
}

function ResourcePrompt({ request, complete }: { request: NonNullable<View['prompt']>; complete: (value?: string) => void }) {
  const [value, setValue] = useState(request.inputValue ?? '')
  const [error, setError] = useState('')
  const validationId = useId()
  return createPortal(<WorkbookDialog title={request.title} busy={false} dismissOnBackdrop className="video-resource-prompt"
    header={<header><h2>{request.title}</h2><button type="button" aria-label="关闭" onClick={() => complete()}>×</button></header>}
    close={() => complete()} onSubmit={event => {
      event.preventDefault()
      const invalid = request.inputValidator?.(value)
      if (typeof invalid === 'string') { setError(invalid); return }
      complete(value)
    }}>
    <p>{request.message}</p>
    <input ref={node => node?.setAttribute('autofocus', '')} value={value} placeholder={request.inputPlaceholder} aria-label={request.message} aria-invalid={!!error}
      aria-describedby={error ? validationId : undefined} onChange={event => { setValue(event.currentTarget.value); setError('') }} />
    {error && <p id={validationId} role="alert">{error}</p>}
    <footer><button type="button" onClick={() => complete()}>Cancel</button>
      <button type="submit">{request.confirmButtonText ?? 'OK'}</button></footer>
  </WorkbookDialog>, document.body)
}

function ResourceMenu({ controller, view, group }: { controller: VideoResourcesController; view: View; group: Props['group'] }) {
  const root = useRef<HTMLDivElement>(null)
  const child = useRef<HTMLDivElement>(null)
  const { menu, submenu } = view
  const clamp = (position: number, extent: number, length: number) => Math.max(4, Math.min(position, extent - length - 4))
  useLayoutEffect(() => {
    if (!menu || !root.current) return
    const bounds = root.current.getBoundingClientRect()
    root.current.style.left = `${clamp(menu.x, innerWidth, bounds.width)}px`
    root.current.style.top = `${clamp(menu.y, innerHeight, bounds.height)}px`
    root.current.querySelector('button')?.focus({ preventScroll: true })
  }, [menu])
  useLayoutEffect(() => {
    if (!submenu || !root.current || !child.current) return
    const parent = root.current.getBoundingClientRect()
    const { width, height } = child.current.getBoundingClientRect()
    const preferred = parent.right + width <= innerWidth - 4 ? parent.right - 1 : parent.left - width + 1
    child.current.style.left = `${clamp(preferred, innerWidth, width)}px`
    child.current.style.top = `${clamp(submenu.trigger.getBoundingClientRect().top - 4, innerHeight, height)}px`
    if (submenu.focus) (child.current.querySelector<HTMLButtonElement>('[aria-checked="true"]')
      ?? child.current.querySelector('button'))?.focus({ preventScroll: true })
  }, [submenu])
  if (!menu) return null
  const { node, scope } = menu
  return createPortal(<div ref={root} className="video-resource-menu" role="menu" style={{ left: menu.x, top: menu.y }}>
    {node?.kind === 'file' ? <>
      <button type="button" role="menuitem" onClick={() => controller.editSeries(node)}>自订系列…</button>
      {group === 'bilibili' && <button type="button" role="menuitem" onClick={() => void controller.refreshCollection(node)}>同步 B 站合集</button>}
    </> : <>
      {!node?.virtual && <button type="button" role="menuitem" onMouseEnter={() => controller.closeSubmenu()} onClick={() => controller.folder(scope.parent)}>新建目录</button>}
      {view.batchImportAvailable && <button type="button" role="menuitem" disabled={view.importing}
        onMouseEnter={() => controller.closeSubmenu()} onClick={controller.batchImport}>批量导入</button>}
      {submenuEntries.map(({ kind, label }) => <button key={kind} type="button" className="submenu-trigger" role="menuitem"
        aria-haspopup="menu" aria-expanded={submenu?.kind === kind} onMouseEnter={event => controller.openSubmenu(kind, event.currentTarget)}
        onClick={event => controller.openSubmenu(kind, event.currentTarget, true)} onKeyDown={event => {
          if (event.key === 'ArrowRight') { event.preventDefault(); controller.openSubmenu(kind, event.currentTarget, true) }
        }}>
        {label}<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="m6 3 5 5-5 5" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg>
      </button>)}
      {submenu && <div ref={child} className="video-resource-menu resource-submenu" role="menu" aria-label={submenu.kind === 'grouping' ? '分组视图' : '排序'}
        onKeyDown={event => {
          if (event.key === 'ArrowLeft') { event.preventDefault(); controller.closeSubmenu(true); return }
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
          const options = [...event.currentTarget.querySelectorAll('button')]
          if (!options.length) return
          event.preventDefault()
          const index = options.findIndex(option => option === event.target)
          options[(index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length]?.focus()
        }}>
        {submenu.kind === 'grouping' ? view.menuOptions.map(option => {
          const checked = controller.viewAt(scope.parent, scope.path) === option.id
          return <button key={option.id} type="button" role="menuitemradio" aria-checked={checked} onClick={() => controller.setView(scope, option.id, node)}>
            <span aria-hidden="true">{checked ? '✓' : ''}</span>{option.label}
          </button>
        }) : orderOptions.map(option => {
          const checked = controller.orderAt(scope.parent, scope.path) === option.id
          return <button key={option.id} type="button" role="menuitemradio" aria-checked={checked} onClick={() => controller.setOrder(scope, option.id, node)}>
            <span aria-hidden="true">{checked ? '✓' : ''}</span>{option.label}
          </button>
        })}
      </div>}
    </>}
  </div>, document.body)
}

function ResourceProgress({ view, group }: { view: View; group: Props['group'] }) {
  const { progress, ocrProgress } = view
  return <footer>
    {group === 'chan' && progress ? <>
      <div>字幕 {progress.completed} / {progress.total} · 时长 {progress.total_seconds ? (100 * progress.processed_seconds / progress.total_seconds).toFixed(1) : 0}%
        {progress.failed > 0 && <span> · {progress.failed} 个异常/待重试</span>}</div>
      <div className="progress-folders">{progress.folders.map(folder => `${folder.name} ${folder.completed}/${folder.total}`).join(' · ')}</div>
      {progress.current && <div className="progress-current" title={progress.current.path}>接续：{progress.current.path}<br />
        {clockLabel(progress.current.offset, true)} / {clockLabel(progress.current.duration, true)}</div>}
      <div className="progress-order">{progress.order}；闲时自动补齐，每 20 秒更新</div>
    </> : <>{view.itemCount} 个视频</>}
    {!!ocrProgress?.total && <div className="ocr-progress">
      画面字幕校对 {ocrProgress.checked} / {ocrProgress.total} · 自动校正 {ocrProgress.corrected}
      {ocrProgress.review_required > 0 && <span> · 待复核 {ocrProgress.review_required}</span>}
      {(ocrProgress.failed || ocrProgress.retry) > 0 && <span> · {ocrProgress.failed + ocrProgress.retry} 个异常/待重试</span>}
    </div>}
    {ocrProgress?.current && <div className="progress-current" title={ocrProgress.current.path}>画面接续：{ocrProgress.current.path}<br />
      {ocrProgress.current.sampled_frames} / {ocrProgress.current.total_frames} 帧 · OCR {ocrProgress.current.ocr_frames} 次</div>}
  </footer>
}

export default function VideoResourcesTool({ id, group, ownerId, selectedId, positions, onOpen, onPanel, onImporting }: Props) {
  const [controller] = useState(() => createVideoResources({ group, ownerId, selectedId, onOpen }))
  const view = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const root = useRef<HTMLElement>(null)
  const searchInput = useRef<HTMLInputElement>(null)
  const folderInput = useRef<HTMLInputElement>(null)
  const scroll = useScrollTail('y')
  useEffect(() => { controller.start(); return controller.dispose }, [controller])
  useLayoutEffect(() => { controller.update(selectedId, onOpen) }, [controller, selectedId, onOpen])
  useLayoutEffect(() => {
    onPanel(id, { add: controller.add, openSearch: controller.openSearch, visible: () => !!root.current?.getClientRects().length })
    return () => onPanel(id, null)
  }, [id, controller, onPanel])
  useLayoutEffect(() => { onImporting?.(view.importing) }, [onImporting, view.importing])
  useLayoutEffect(() => { searchInput.current?.focus(); searchInput.current?.select() }, [view.searchFocus])
  useLayoutEffect(() => { folderInput.current?.focus() }, [view.folderFocus])
  useLayoutEffect(() => { if (scroll.frame.current) return registerContextMenuSurface(scroll.frame.current) }, [scroll.frame])

  function stage(node: ResourceNode) { return view.stages?.[itemId(node)] ?? 'unprocessed' }
  function avatar(node: ResourceNode) {
    const author = view.avatars.get(node.id)
    return author && !view.failedAvatars.has(author.face) ? author : undefined
  }
  function avatarIcon(node: ResourceNode, directory = false) {
    const author = avatar(node)
    const unfinished = !directory && stage(node) !== 'complete'
    return author ? <img className={`uploader-avatar${directory ? ' directory-avatar' : ''}${unfinished ? ' subtitle-unfinished' : ''}`}
      src={author.face} alt={directory ? '' : author.name} referrerPolicy="no-referrer" loading="lazy"
      onError={() => controller.avatarFailed(author.face)} /> : !directory && <svg className={`video-icon${unfinished ? ' subtitle-unfinished' : ''}`}
      viewBox="0 0 20 20" aria-label="视频"><rect x="2" y="3" width="16" height="14" rx="2" /><path d="m8 7 5 3-5 3z" /></svg>
  }

  return <section ref={root} className="video-resources" onKeyDownCapture={event => {
    if (event.key !== 'Escape' || !view.searchOpen || event.defaultPrevented || event.nativeEvent.isComposing
      || (event.target instanceof HTMLInputElement && event.target !== searchInput.current)) return
    event.preventDefault(); event.stopPropagation()
    controller.closeSearch()
    scroll.frame.current?.querySelector<HTMLElement>('[role="tree"]')?.focus()
  }}>
    {view.searchOpen && <div className="resource-filter"><input ref={searchInput} value={view.query} type="search" placeholder="搜索视频…"
      aria-label="搜索视频资源" onChange={event => controller.setSearch(event.currentTarget.value)} /></div>}
    {view.importing && <p role="status">{view.importMessage}</p>}
    {view.error && <p role="alert">{view.error} <button type="button" onClick={() => void controller.load()}>重试加载</button></p>}
    <div ref={scroll.frame} className="resource-list" onScroll={event => controller.closeMenuAfterScroll(event.currentTarget.scrollTop)} onContextMenu={event => {
      if (event.target instanceof Element && event.target.closest('[role="treeitem"]')) return
      event.preventDefault(); event.stopPropagation()
      controller.context(event.nativeEvent)
    }}>
      <div ref={scroll.body}>
        <ResourceExplorerView nodes={view.tree.nodes} selectedId={view.selectedRowId} compactFolders={false} label={videoResourceLabels[group]}
          multiSelect canDrag={controller.canDrag} canDrop={controller.canDrop} onOpen={controller.openVideo} onToggle={controller.toggleExpansion}
          onSelection={controller.select} onContextMenu={controller.context} onMove={controller.move} onCommand={controller.command}
          renderFileIcon={({ node }) => avatarIcon(node)} renderLabel={row => {
            const { node, label } = row
            const folder = view.folderDraft
            if (row.id === folderDraftId && folder) return <input ref={folderInput} value={folder.name} className="folder-draft-input"
              aria-label="新建目录名称" placeholder="目录名称" aria-invalid={!!folder.error} title={folder.error || undefined} readOnly={folder.saving}
              onChange={event => controller.setFolderName(event.currentTarget.value)} onClick={event => event.stopPropagation()}
              onDoubleClick={event => event.stopPropagation()} onContextMenu={event => event.stopPropagation()}
              onKeyDown={event => {
                event.stopPropagation()
                if (!event.nativeEvent.isComposing && event.keyCode !== 229) controller.folderDraftKey(event)
              }} onBlur={() => void controller.finishFolderDraft()} />
            const file = node.kind === 'file'
            const subtitleStage = file ? stage(node) : undefined
            return <span>
              <span className={file ? 'video-resource-name video-subtitle-title' : undefined} data-subtitle-stage={subtitleStage}
                title={subtitleStage && `${label} · ${subtitleStageLabels[subtitleStage]}`} onDoubleClick={event => {
                  event.stopPropagation(); controller.rename(node)
                }}>
                {!file && avatarIcon(node, true)}
                {view.search ? transcriptSearch([label], view.query)[0]?.map((part, index) => part.match
                  ? <mark key={index} className="resource-search-match">{part.text}</mark>
                  : <Fragment key={index}>{part.text}</Fragment>) : label}
              </span>
              {file && <DurationBar duration={view.durations.get(itemId(node)) ?? 0} position={positions[itemId(node)]} />}
            </span>
          }} />
      </div>
    </div>
    <ResourceProgress view={view} group={group} />
    <ResourceMenu controller={controller} view={view} group={group} />
    {view.prompt && <ResourcePrompt key={view.prompt.title} request={view.prompt} complete={controller.completePrompt} />}
    {view.notice && createPortal(<div className={`video-resource-notice tone-${view.notice.tone}`}
      role={view.notice.tone === 'error' ? 'alert' : 'status'}>{view.notice.message}</div>, document.body)}
  </section>
}
