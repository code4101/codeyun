import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import { EditorTabsView } from '@/components/editor-workspace/EditorTabsView'
import { ResourceExplorerView } from '@/components/resource-explorer/ResourceExplorerView'
import { ReaderSettingsPanel } from '@/features/reader/ReaderSettingsPanel'
import { NoteDocAccessDialog } from '@/features/notes/components/NoteDocAccessDialog'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DocumentGraphLinks } from './DocumentGraphLinks'
import { GalleryTool } from './GalleryTool'
import { GraphMenu } from './GraphMenu'
import { GraphShareDialog } from './GraphShareDialog'
import { NodeDetailsPanel } from './NodeDetailsPanel'
import { ProjectGraphCanvas } from './ProjectGraphCanvas'
import { TodoPanel } from './TodoPanel'
import { graphFileName } from './fileName'
import { createGraphCanvasController, type GraphCanvasOptions } from './graphCanvasController'
import { createGraphWorkspaceController, type GraphWorkspaceController } from './graphWorkspaceController'
import { createNodeDetailsController, type NodeDetailsInput } from './nodeDetailsController'
import '@/features/reader/readerTheme.css'
import './graphWorkspace.css'
import './graphPanels.css'

const AgentTaskQueue = lazy(() => import('@/features/agent-tasks/AgentTaskQueue').then(module => ({ default: module.AgentTaskQueue })))
type WorkspaceView = ReturnType<GraphWorkspaceController['getSnapshot']>
type WorkspaceProps = Pick<ReactRouteServices, 'account' | 'navigation' | 'route'>

export default function GraphWorkspace({ account, navigation, route }: WorkspaceProps) {
  const latestRoute = useRef(route)
  latestRoute.current = route
  const [workspace, setWorkspace] = useState<GraphWorkspaceController>()
  useLayoutEffect(() => {
    const controller = createGraphWorkspaceController(account, navigation, latestRoute.current)
    const stop = navigation.beforeLeave?.(controller.prepareNavigation)
    setWorkspace(controller)
    void controller.start()
    return () => { stop?.(); controller.dispose() }
  }, [account, navigation])
  useLayoutEffect(() => { void workspace?.setLocation(route) }, [workspace, route])
  if (!workspace) return null
  return <GraphWorkspaceView workspace={workspace} account={account} navigation={navigation} />
}

function GraphWorkspaceView({ workspace, account, navigation }: Omit<WorkspaceProps, 'route'> & { workspace: GraphWorkspaceController }) {
  const view = useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const details = view.details && view.detailsView
  const gallery = view.galleryTool?.scope === view.galleryScope ? view.galleryTool : null
  const galleryDisabled = view.busy || !view.mounted || Boolean(view.auxiliary.active)

  function renderTool(id: string, active: boolean) {
    let content: ReactNode
    switch (id) {
      case 'files': content = <GraphFiles workspace={workspace} view={view} />; break
      case 'gallery': content = <GalleryTool state={view.activeGallery} scope={view.galleryScope} disabled={galleryDisabled}
        onCommand={workspace.galleryAction} onItemDrag={workspace.previewGalleryItem} onControls={workspace.bindGallery} />; break
      case 'details': content = <GraphDetails key={view.documentId} workspace={workspace} inert={view.referenceBusy}
        node={view.details} readOnly={view.current?.role === 'viewer'} pendingHost={view.pendingHost} warmEditor={view.editorWarm} />; break
      case 'todos': content = <TodoPanel graphId={view.documentId} request={workspace.agentView}
        readOnly={!view.current || view.current.role === 'viewer'} href={workspace.todoHref} onLocate={workspace.locateNode} />; break
      case 'agent': content = <div className="agent-pane">
        <div className="organization-action">
          <button data-graph-control type="button" disabled={!view.detailsView?.canOrganize || view.detailsView.organizing}
            onClick={workspace.organizeDocument}>{view.detailsView?.organizing ? '正在整理…' : '整理当前文档'}</button>
          {view.organizationMessage ? <span role="status">{view.organizationMessage}</span>
            : <span className="muted">{view.detailsView?.canOrganize ? '按编号收拢详情，可撤销' : '需选中文档并进入编辑模式'}</span>}
        </div>
        <div className="graph-agent-queue"><Suspense fallback={null}>
          <AgentTaskQueue ref={workspace.bindAgentQueue} account={account} documentId={view.detailsView?.documentId ?? null} />
        </Suspense></div>
      </div>; break
      default: return null
    }
    return <GraphDockTool workspace={workspace} id={id} active={active}>{content}</GraphDockTool>
  }

  function renderTitle(id: string) {
    if (id !== 'details') return null
    return <>
      {details?.canEdit && <button data-graph-control type="button" className="details-mode" aria-pressed={details.editing}
        disabled={details.switching} title={details.editing ? '点击切换到阅读模式' : '点击切换到编辑模式'}
        onClick={view.detailsTool?.toggleMode}>{details.editing ? '编辑模式' : '阅读模式'}</button>}
      {details?.documentId ? <a className="details-ref" href={navigation.resolve(`/doc/${encodeURIComponent(details.documentId)}`)}
        target="_blank" rel="noopener" title="打开文档">#{details.documentId}</a>
        : details?.canPromote && <button data-graph-control type="button" className="details-ref"
          title="旧版内嵌正文：完整移入一个新的独立文档，节点改为引用它" onClick={view.detailsTool?.promote}>转为独立文档</button>}
      {details && !details.canEdit && <small className="details-readonly">只读</small>}
      {details?.canShare && details.documentId && <button data-graph-control type="button" className="gallery-header-action details-share" title="分享文档"
        aria-label="分享文档" onClick={() => { if (details.documentId) void workspace.openShare(details.documentId) }}>
        <svg viewBox="0 0 24 24"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/></svg>
      </button>}
    </>
  }

  function renderActions(id: string) {
    if (id === 'gallery') return <>
      <button data-graph-control className="gallery-header-action" title="搜索子图" aria-label="搜索子图"
        aria-pressed={gallery?.searchOpen ?? false} onClick={gallery?.toggleSearch}>
        <svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></svg>
      </button>
      <button data-graph-control className="gallery-header-action" title="添加分组" aria-label="添加分组"
        aria-pressed={gallery?.creating ?? false} disabled={galleryDisabled || !gallery || gallery.locked} onClick={gallery?.toggleCreate}>
        <svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>
      </button>
    </>
    if (id === 'details' && details?.editing && view.detailsTool) return <span className="details-times">
      <time title={`创建时间 ${view.detailsTool.timeTitle(details.times.createdAt)}`}>创建 {view.detailsTool.timeLabel(details.times.createdAt)}</time>
      <time title={`编辑时间 ${view.detailsTool.timeTitle(details.times.updatedAt)}`}>编辑 {view.detailsTool.timeLabel(details.times.updatedAt)}</time>
    </span>
    if (id === 'agent' && view.agentQueue) return <button data-graph-control className="gallery-header-action"
      title="刷新任务队列" aria-label="刷新任务队列" onClick={() => void view.agentQueue?.reload()}>
      <svg viewBox="0 0 24 24"><path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5"/></svg>
    </button>
    return null
  }

  const drag = view.canvasGalleryDrag
  const activeTab = view.settingsActive ? 'view:settings' : view.auxiliary.active ? `aux:${view.auxiliary.active}` : view.documentId
  return <main className={`graph-workspace library-reader-theme-dialog is-reader-theme-${view.theme}`} aria-busy={view.busy}>
    {drag && createPortal(<div className={`gallery-drag-preview${drag.destination ? ' accepted' : ''}`}
      style={{ left: drag.x + 16, top: drag.y + 16 }}>
      <strong>{drag.title}</strong><small>{drag.destination ? `移入 ${drag.destination}` : '拖入图库分组'}</small>
    </div>, document.body)}
    <div hidden={!view.showWorkbench} className="graph-menu-host">{view.showWorkbench && <GraphMenu items={view.workspaceMenus}
      busy={view.busy || (view.mounted && !view.menuReady)} select={workspace.selectMenu} refresh={workspace.refreshMenu} />}</div>
    <WorkbenchDock layout={view.dock.layout} tools={workspace.dock.tools} actions={workspace.dock} request={view.dock.request}
      contentOnly={!view.showWorkbench} contentScroll="auto" nestedMoveMenu
      renderTool={renderTool} renderTitle={renderTitle} renderActions={renderActions}>
      <div className="editor-tab-strip" hidden={!view.showWorkbench}>
        <EditorTabsView visible={view.showWorkbench} tabs={view.tabs} active={activeTab} evict={workspace.closeTab}
          evictionPaused={view.busy} onActivate={workspace.activateTab} onClose={workspace.closeTab} onMove={workspace.moveTab} onContextMenu={workspace.tabContext} />
      </div>
      {view.leaveFailure && view.leaveFailure.id !== view.documentId && <div className="error" role="alert">
        「{view.leaveFailure.title}」未保存：{view.leaveFailure.message} <button data-graph-control onClick={workspace.leaveFailureReturn}>切回该图</button>
      </div>}
      {view.error && <div className="error" role="alert">{view.error}{view.mounted && (view.loadFailed
        ? <button data-graph-control onClick={workspace.reopen}>重新打开</button>
        : <><button data-graph-control onClick={workspace.retrySave}>重试保存</button>
          <button data-graph-control title="本地未保存草稿；关联文档只保留引用，不含其正文（文档正文由文档自身保存）"
            onClick={workspace.exportDraft}>下载本地草稿（仅含文档引用）</button>
          <button data-graph-control title="最后保存的版本，含可读关联文档的快照" onClick={workspace.download}>下载已保存版本（含文档）</button></>)}</div>}
      <div hidden={view.settingsActive} className="canvas">
        {view.slots.map(slot => {
          const active = view.mounted && view.editorKey === slot.key
          return <div key={slot.key} className={`editor-slot${active ? '' : ' parked'}`}>
            <GraphCanvasSlot workspace={workspace} slotKey={slot.key} documentId={slot.id} title={slot.title} active={active}
              galleryActive={view.visibleTools.has('gallery')} detailsActive={view.visibleTools.has('details')}
              detailsTarget={active ? view.detailsTarget : ''} />
          </div>
        })}
        {!view.mounted && <div className="welcome"><div className="welcome-icon">◇</div><h2>从一张图开始</h2>
          <p>把想法连接起来，给每个节点写下正文。</p>
          <button data-graph-control className="primary" disabled={view.busy} onClick={() => workspace.ask('new')}>新建.prg</button>
          <button data-graph-control disabled={view.busy} onClick={workspace.openFilePicker}>导入 .prg</button>
        </div>}
        {view.busy && <div className="busy">正在处理…</div>}
      </div>
      {view.settingsActive && <div className="graph-settings"><ReaderSettingsPanel theme={view.theme} onTheme={workspace.setTheme}
        appearanceLabel="外观" themeDescription="画布与正文共用此主题。" /></div>}
    </WorkbenchDock>
    <input ref={workspace.bindInput} type="file" accept=".prg" hidden onChange={event => void workspace.importDocument(event.currentTarget.files?.[0])} />
    {view.contextMenu && <GraphResourceMenu workspace={workspace} view={view} menu={view.contextMenu} />}
    {view.dialog && <GraphFileDialog workspace={workspace} view={view} />}
    {view.sharing && <GraphShareDialog key={view.sharing.documentId} {...view.sharing} />}
    {view.documentSharing && <NoteDocAccessDialog key={view.documentSharing.noteRef} account={account}
      noteRef={view.documentSharing.noteRef} title={`#${view.documentSharing.noteRef}`}
      onClose={view.documentSharing.onClose} onSaved={view.documentSharing.onSaved}>
      <DocumentGraphLinks graphs={view.documentSharing.graphs} />
    </NoteDocAccessDialog>}
    {view.notice && createPortal(<div className="graph-workspace-notice" role="status">{view.notice}</div>, document.body)}
  </main>
}

function GraphDockTool({ workspace, id, active, children }: { workspace: GraphWorkspaceController; id: string; active: boolean; children: ReactNode }) {
  useLayoutEffect(() => { workspace.toolVisibility(id, active) }, [workspace, id, active])
  return children
}

function GraphFiles({ workspace, view }: { workspace: GraphWorkspaceController; view: WorkspaceView }) {
  const surface = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (surface.current) return registerContextMenuSurface(surface.current)
  }, [])
  return <div ref={surface} className="graph-files" onContextMenu={event => {
    if (event.nativeEvent.defaultPrevented) return
    event.preventDefault(); workspace.showContext(event.nativeEvent)
  }}>
    <ResourceExplorerView nodes={view.tree} selectedId={`file:${view.documentId}`} multiSelect cutIds={view.cutIds}
      canDrag={workspace.canDragFile} canDrop={workspace.canDropFile} onSelection={workspace.selectResources}
      onCommand={workspace.explorerCommand} onMove={workspace.moveFile} onOpen={workspace.openNode}
      onToggle={workspace.toggleFolders} onContextMenu={workspace.treeContext} />
  </div>
}

function GraphCanvasSlot({ workspace, slotKey, documentId, ...options }: Omit<GraphCanvasOptions, 'storage' | 'viewStateKey'> & {
  workspace: GraphWorkspaceController; slotKey: string
}) {
  const [canvas] = useState(() => {
    const events = workspace.canvasEvents(slotKey, documentId)
    return createGraphCanvasController({ ...options, documentId, storage: workspace.graphStorage,
      viewStateKey: workspace.viewStateKey(documentId) }, (event, ...args) => events[event]?.(...args))
  })
  useLayoutEffect(() => {
    workspace.bindEditor(slotKey, canvas.handle)
    return () => { canvas.dispose(); workspace.bindEditor(slotKey, null) }
  }, [workspace, slotKey, canvas])
  useLayoutEffect(() => { canvas.update(options) })
  return <ProjectGraphCanvas controller={canvas} />
}

function GraphDetails({ workspace, inert, node, readOnly, pendingHost, warmEditor }: NodeDetailsInput & {
  workspace: GraphWorkspaceController; inert: boolean
}) {
  const [details] = useState(() => createNodeDetailsController({ node, readOnly, pendingHost, warmEditor }, {
    change: workspace.editDetails, document: workspace.nodeDocument,
  }))
  useLayoutEffect(() => {
    workspace.bindDetails(details)
    return () => { workspace.bindDetails(null); details.dispose() }
  }, [workspace, details])
  useLayoutEffect(() => { details.update({ node, readOnly, pendingHost, warmEditor }) }, [details, node, readOnly, pendingHost, warmEditor])
  return <div className="graph-react-panel-host" inert={inert || undefined}><NodeDetailsPanel controller={details} /></div>
}

function GraphResourceMenu({ workspace, view, menu }: { workspace: GraphWorkspaceController; view: WorkspaceView; menu: NonNullable<WorkspaceView['contextMenu']> }) {
  const panel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = panel.current!
    const bounds = element.getBoundingClientRect()
    element.style.left = `${Math.max(8, Math.min(menu.x, window.innerWidth - bounds.width - 8))}px`
    element.style.top = `${Math.max(8, Math.min(menu.y, window.innerHeight - bounds.height - 8))}px`
    element.querySelector('button')?.focus()
  }, [menu])
  const editable = view.explorerSelection.length > 0 && view.explorerSelection.every(workspace.canDragFile)
  return <>
    <div className="menu-dismiss" onPointerDown={workspace.closeContext} onContextMenu={event => { event.preventDefault(); workspace.closeContext() }} />
    <div ref={panel} className="menu-items library-context" role="menu" aria-label="文件区菜单"
      onContextMenu={event => event.preventDefault()} onKeyDown={event => {
        if (event.key === 'Escape' || event.key === 'Tab') { workspace.closeContext(); return }
        if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
        event.preventDefault()
        const items = Array.from(panel.current?.querySelectorAll('button') ?? [])
        const index = items.indexOf(document.activeElement as HTMLButtonElement)
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
          : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
        items[next]?.focus()
      }}>
      {menu.document && <button data-graph-control role="menuitem" disabled={menu.document.id === view.documentId && !view.menuReady}
        onClick={workspace.resetView}>重置比例与位置</button>}
      {!menu.tab && <>
        <button data-graph-control role="menuitem" onClick={() => workspace.ask('new')}>新建.prg</button>
        <button data-graph-control role="menuitem" onClick={() => workspace.ask('folder')}>新建文件夹</button>
        <button data-graph-control role="menuitem" onClick={workspace.openFilePicker}>导入 .prg</button>
        <button data-graph-control role="menuitem" disabled={!view.clipboard} onClick={() => workspace.explorerCommand('paste')}>粘贴 <small>Ctrl+V</small></button>
        {(menu.document || menu.folder) && <><hr />
          <button data-graph-control role="menuitem" disabled={!editable} onClick={() => workspace.explorerCommand('cut')}>剪切 <small>Ctrl+X</small></button>
          <button data-graph-control role="menuitem" onClick={() => workspace.explorerCommand('copy')}>复制 <small>Ctrl+C</small></button>
          <button data-graph-control role="menuitem" disabled={!editable || view.explorerSelection.length !== 1}
            onClick={() => workspace.explorerCommand('rename')}>重命名 <small>F2</small></button>
          <button data-graph-control role="menuitem" disabled={!editable} onClick={() => workspace.explorerCommand('move')}>移动到…</button>
          <button data-graph-control role="menuitem" className="danger" disabled={!editable} onClick={() => workspace.explorerCommand('delete')}>删除 <small>Delete</small></button>
        </>}
        {menu.document && <><hr />
          {menu.document.role === 'manager' && <>
            <button data-graph-control role="menuitem" onClick={() => workspace.fileAction('share')}>分享权限…</button>
            {menu.document.collaborative
              ? <button data-graph-control role="menuitem" onClick={() => workspace.fileAction('stop-collaboration')}>结束协作并保存为普通文件</button>
              : <button data-graph-control role="menuitem" onClick={() => workspace.fileAction('collaborate')}>启用多人协作</button>}
          </>}
          <button data-graph-control role="menuitem" onClick={() => workspace.fileAction('copy')}>另存为副本</button>
          <button data-graph-control role="menuitem" onClick={() => workspace.fileAction('download')}>下载文件</button>
        </>}
      </>}
    </div>
  </>
}

const dialogTitles: Record<string, string> = { new: '新建.prg', folder: '新建文件夹', rename: '重命名', 'rename-folder': '重命名文件夹',
  'delete-folder': '删除文件夹', move: '移动到', copy: '另存为副本', delete: '删除图文件',
  'explorer-rename': '重命名', 'explorer-delete': '删除所选资源', 'explorer-move': '移动到' }

function GraphFileDialog({ workspace, view }: { workspace: GraphWorkspaceController; view: WorkspaceView }) {
  return <div className="modal-backdrop" onKeyDown={event => { if (event.key === 'Escape') workspace.closeDialog() }}>
    <form className="modal" role="dialog" aria-modal="true" aria-label={dialogTitles[view.dialog]}
      onSubmit={event => { event.preventDefault(); void workspace.submit() }}>
      <h3>{dialogTitles[view.dialog]}</h3>
      {(view.dialog === 'move' || view.dialog === 'explorer-move') ? <>
        <label htmlFor="graph-folder">目标文件夹</label><select data-graph-control id="graph-folder" value={view.targetFolder}
          onChange={event => workspace.setTargetFolder(event.currentTarget.value)}>
          <option value="">根目录</option>{view.folderRows.map(folder => <option key={folder.id} value={folder.id}
            disabled={view.dialog === 'explorer-move' && view.operationNodes.some(node => !workspace.canDropFile(node, { id: `folder:${folder.id}`, name: folder.title, kind: 'directory' }))}>
            {workspace.folderPath(folder.id)}
          </option>)}
        </select>
      </> : view.dialog === 'delete' ? <p>删除“{graphFileName(view.title)}”？此操作无法撤销。</p>
        : view.dialog === 'delete-folder' ? <p>删除当前空文件夹？</p>
        : view.dialog === 'explorer-delete' ? <p>删除 {view.operationNodes.map(node => `“${node.name}”`).join('、')}？文件夹内的全部内容将一并删除，此操作无法撤销。</p>
        : <><label htmlFor="graph-name">名称</label><input data-graph-control id="graph-name" value={view.name} autoFocus autoComplete="off"
          maxLength={120} onChange={event => workspace.setName(event.currentTarget.value)} /></>}
      {view.error && <p className="dialog-error">{view.error}</p>}
      <div className="dialog-actions"><button data-graph-control type="button" disabled={view.busy} onClick={workspace.closeDialog}>取消</button>
        <button data-graph-control className="primary" disabled={view.busy} type="submit">{view.busy ? '处理中…' : '确定'}</button></div>
    </form>
  </div>
}
