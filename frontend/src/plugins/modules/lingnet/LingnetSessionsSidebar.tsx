import React, { Fragment, type CSSProperties, type KeyboardEvent } from 'react'
import type { FolderPermission } from '@lingnet/apiClient'
import type { SessionsController } from '@lingnet/sessionsController'
import LingnetNewSessionControl from './LingnetNewSessionControl'
import { LingnetSessionState } from './LingnetSessionState'

type Group = ReturnType<SessionsController['toolGroups']>[number]
type Entry = ReturnType<SessionsController['visibleRows']>[number]

function Chevron() {
  return <svg viewBox="0 0 12 12" aria-hidden="true"><path d="m4.5 2.5 3.5 3.5-3.5 3.5" /></svg>
}

function FolderPermissionIcon({ permission }: { permission: FolderPermission }) {
  return <svg className="folder-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {permission === 'edit' ? <>
      <path d="M4 20h4L18 10a2.8 2.8 0 0 0-4-4L4 16v4Z" /><path d="m13.5 7.5 3 3" />
    </> : permission === 'read' ? <>
      <path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="2.8" />
    </> : <>
      <path d="M12 3 5.5 5.8v5.4c0 4.3 2.7 7.5 6.5 9.3 3.8-1.8 6.5-5 6.5-9.3V5.8L12 3Z" /><path d="m9.2 11.9 2 2 3.7-3.7" />
    </>}
  </svg>
}

function keyInput(event: KeyboardEvent) {
  return {
    target: event.target, key: event.key, keyCode: event.keyCode, isComposing: event.nativeEvent.isComposing,
    preventDefault: () => event.preventDefault(), stopPropagation: () => event.stopPropagation(),
  }
}

export function renderSessionCategories(state: SessionsController) {
  return <nav className="session-categories" aria-label="会话分类">
    {state.categories.value.map(item => <button key={item.id} type="button" className={state.category.value === item.id ? 'active' : undefined}
      aria-pressed={state.category.value === item.id} onClick={() => { state.category.value = item.id }}>{item.label}</button>)}
  </nav>
}

function renderGroupHeading(state: SessionsController, group: Group, folderId: string, web: boolean, active: boolean) {
  const key = group.key
  const folder = state.folderOf(key)
  const userFolder = key.startsWith('f:')
  const manage = userFolder && state.canManage(folderId)
  const edit = web && state.canEdit(folderId)
  const highlighted = !group.expanded && (state.current.value ? group.items.includes(state.current.value) : key === 'history' && !!state.selected.value.id)
  const rename = () => { if (folder && state.canManage(folder.id)) void state.startFolderRename(folder) }
  const changeCategory = () => { if (web) state.toggle(key) }

  return <div className="row-menu">
    <div className={['group-head', state.dragHead.value === key && 'drop', highlighted && 'has-current'].filter(Boolean).join(' ')}
      onClick={changeCategory} onContextMenu={event => state.onFolderMenu(event, key)}
      onDragOver={event => state.onHeadDragOver(event, key)} onDragLeave={() => { state.dragHead.value = '' }}
      onDrop={event => { event.preventDefault(); state.onHeadDrop(key) }}>
      {web ? <FolderPermissionIcon permission={state.folderPermission(folderId)} />
        : <button type="button" className={`chevron${group.expanded ? ' expanded' : ''}`} aria-expanded={group.expanded}
          aria-label={`${group.expanded ? '折叠' : '展开'}${group.label}`} onClick={event => { event.stopPropagation(); state.toggle(key) }}
          onDoubleClick={event => event.stopPropagation()}><Chevron /></button>}
      {userFolder && folder && state.folderRenaming.value === folderId
        ? <input ref={element => { state.folderInput.value = element ?? undefined }} value={state.folderDraft.value} className="rename" maxLength={60}
          onChange={event => { state.folderDraft.value = event.target.value }} onClick={event => event.stopPropagation()}
          onKeyDown={event => state.onFolderKey(keyInput(event), folder)} onBlur={() => state.saveFolder(folder)} />
        : <span className="head-label" draggable={manage} role={web ? 'button' : undefined} tabIndex={web ? 0 : undefined}
          aria-expanded={web ? group.expanded : undefined}
          title={userFolder ? (manage ? '拖动排序，双击改名，Delete 删除分组' : '只有分组管理员可以修改') : undefined}
          onDoubleClick={event => { event.stopPropagation(); if (userFolder) rename() }}
          onKeyDown={event => {
            const input = keyInput(event)
            state.onSidebarRename(input, rename)
            if (event.key === 'Delete') state.onSidebarDelete(input, () => { if (userFolder && state.canManage(folderId)) void state.headAction('remove-folder', key) })
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault(); event.stopPropagation(); changeCategory()
            }
          }} onDragStart={event => { event.stopPropagation(); state.onFolderDragStart(event, folderId) }} onDragEnd={state.onFolderDragEnd}>
          {group.label}
        </span>}
      {key !== 'history' && <span className="count">{group.items.length + state.draftRows(key).length}</span>}
      {edit && <span className="lingnet-new-session-host adds">
        <LingnetNewSessionControl choice={state.folderHarness(folderId)} backends={state.backends.value.map(({ id, label, available }) => ({ id, label, available }))}
          active={active} ref={handle => state.setContextMenu(`new:${key}`, handle && { handleClose: () => handle.close() })}
          onSelect={id => { if (active && state.backends.value.some(item => item.id === id && item.available)) state.chooseFolderHarness(folderId, id) }}
          onCreate={id => { if (active && state.backends.value.some(item => item.id === id && item.available)) state.startNew(id, folderId) }} />
      </span>}
    </div>
  </div>
}

function renderSessionRow(state: SessionsController, group: Group, folderId: string, entry: Entry) {
  const selected = state.selected.value
  const style = { '--branch-indent': `${Math.min(entry.depth, 8) * 12}px` } as CSSProperties
  const draft = entry.draft
  if (draft) {
    const renaming = state.renaming.value === state.draftKey(draft)
    return <div className="row-shell" key={`draft:${draft.id}`} style={style}>
      <div className="row-menu">
        <a className={`row draft-row ai-${draft.ai}${selected.draftId === draft.id || (!!draft.resolvedId && selected.id === draft.resolvedId) ? ' active' : ''}`}
          href={state.sessionHref({ ai: draft.ai, id: draft.resolvedId || '', draftId: draft.id })} draggable={false}
          title="双击重命名" onClick={event => state.onPickDraft(event, draft)}
          onDoubleClick={event => { event.preventDefault(); void state.startRename(draft) }}
          onContextMenu={event => state.openSidebarMenu(event, { kind: 'draft', id: draft.id })}
          onKeyDown={event => {
            state.onSidebarRename(keyInput(event), () => { void state.startRename(draft) })
            if (event.key === 'Delete') { event.preventDefault(); event.stopPropagation(); void state.removeDraft(draft) }
          }}>
          {renaming ? <input ref={element => { state.renameInput.value = element ?? undefined }} value={state.renameDraft.value} className="rename" maxLength={200}
            onChange={event => { state.renameDraft.value = event.target.value }} onClick={event => { event.preventDefault(); event.stopPropagation() }}
            onDoubleClick={event => event.stopPropagation()} onKeyDown={event => { event.stopPropagation(); state.onRenameKey(keyInput(event), draft) }}
            onBlur={() => { void state.saveName(draft) }} /> : <span className="name">{state.draftTitle(draft)}</span>}
          <span className="draft-state">{state.draftState(draft)}</span>
        </a>
      </div>
    </div>
  }

  const session = entry.session!
  const key = state.keyOf(session)
  const isHistory = group.key === 'history'
  const closed = isHistory && state.historyClosed.value.has(session.ai)
  const history = state.historyPages.value[session.ai]
  const renaming = state.renaming.value === key
  const over = state.dragOver.value
  const web = state.isWeb(group.key)
  const collapsed = state.collapsedBranches.value.has(key)
  const warm = () => state.warmSession(session)
  return <Fragment key={key}>
    {isHistory && (entry.index === 0 || group.items[entry.index - 1]?.ai !== session.ai) && <button type="button"
      className={`group-head history-source ai-${session.ai}`} aria-expanded={!closed} onClick={() => state.toggleHistory(session.ai)}>
      <span className={`chevron${closed ? '' : ' expanded'}`} aria-hidden="true"><Chevron /></span>
      <span>{state.historyLabel(session.ai)}</span><span className="count">{session.ai === state.DEVICE ? state.conversations.value.length : state.visibleHistoryCounts.value[session.ai] ?? 0}</span>
    </button>}
    {session.id && <div className="row-shell" style={{ ...style, display: closed ? 'none' : undefined }}>
      <div className="row-menu">
        <a href={state.hrefOf(session)} className={['row', `ai-${session.ai}`, state.current.value === session && 'active', over?.key === key && `drop-${over.mode}`].filter(Boolean).join(' ')}
          title={session.name || session.id} aria-label={renaming ? undefined : state.rowLabel(session)} draggable={web && state.canEdit(folderId)}
          onClick={event => state.onPick(event, session)} onDoubleClick={event => { event.preventDefault(); void state.startRename(session) }}
          onContextMenu={event => state.onSessionMenu(event, group.key, session)}
          onKeyDown={event => {
            const input = keyInput(event)
            state.onSidebarRename(input, () => { void state.startRename(session) })
            if (event.key === 'Delete') state.onSidebarDelete(input, () => { if (web && !session.run_id && !state.running(session)) void state.action('close', session) })
          }} onMouseEnter={warm} onFocus={warm} onPointerDown={warm}
          onDragStart={event => state.onDragStart(event, session)} onDragOver={event => state.onDragOver(event, session)}
          onDragLeave={event => state.onRowDragLeave(event, session)} onDrop={event => { event.preventDefault(); state.onDrop(session) }} onDragEnd={state.onDragEnd}>
          {renaming ? <input ref={element => { state.renameInput.value = element ?? undefined }} value={state.renameDraft.value} className="rename" maxLength={200}
            onChange={event => { state.renameDraft.value = event.target.value }} onClick={event => { event.preventDefault(); event.stopPropagation() }}
            onKeyDown={event => { event.stopPropagation(); state.onRenameKey(keyInput(event), session) }} onBlur={() => { void state.saveName(session) }} />
            : <span className="name">{state.title(session)}</span>}
          <LingnetSessionState item={{ ...session }} spinTokens={state.spinTokens.value} />
          {group.axis && !!session.spans?.length && <span className="timeline">
            {state.segments(session, group.axis).map((segment, index) => <i key={index} style={segment} />)}
          </span>}
        </a>
      </div>
      {entry.hasChildren && <button type="button" className={`chevron branch-toggle${collapsed ? '' : ' expanded'}`}
        aria-expanded={!collapsed} aria-label={`${collapsed ? '展开' : '折叠'} ${state.title(session)} 的子会话`}
        onClick={event => { event.stopPropagation(); state.toggleBranch(session) }}><Chevron /></button>}
    </div>}
    {isHistory && !session.id && !closed && !history?.loading && <p className="hint">暂无匹配的归档会话</p>}
    {isHistory && group.items[entry.index + 1]?.ai !== session.ai && !closed && history?.more && <button type="button"
      className={`history-more ai-${session.ai}`} disabled={history.loading} aria-label={`继续加载${state.historyLabel(session.ai)}归档`}
      title={`继续加载${state.historyLabel(session.ai)}归档`} onClick={() => { void state.loadHistoryGroup(session.ai) }}>
      {history.loading ? <span>加载中…</span> : <span className="more-dots" aria-hidden="true"><i /><i /><i /></span>}
    </button>}
  </Fragment>
}

/** Read the current model in the host effect so updates retain the same keyed React rows. */
export function renderSessionsSidebar(state: SessionsController, tool: string, active: boolean) {
  const touch = state.longPress
  return <aside className="side lingnet-sessions-sidebar" onContextMenuCapture={state.closeSideMenus}>
    <div className={`list${state.category.value === 'web' ? ' folder-list' : ''}`} onContextMenu={state.onSideMenu}
      onContextMenuCapture={event => touch.onContextmenu(event.nativeEvent)} onClickCapture={touch.onClickCapture}
      onTouchStart={event => touch.onTouchstart(event.nativeEvent)} onTouchMove={event => touch.onTouchmove(event.nativeEvent)}
      onTouchEnd={touch.onTouchend} onTouchCancel={touch.onTouchend}>
      {state.toolGroups(tool).map(group => {
        const folderId = state.folderOfKey(group.key)
        const web = state.isWeb(group.key)
        const drop = state.folderDrop.value
        const hidden = group.expanded ? state.hiddenSessions(group) : 0
        return <section key={group.key} style={web ? state.folderPalette.value.get(folderId) : undefined}
          className={['group', web ? 'web' : group.key, group.expanded && 'expanded', state.draggingFolder.value && state.draggingFolder.value === folderId && 'folder-dragging',
            drop?.id === folderId && (drop.after ? 'folder-after' : 'folder-before')].filter(Boolean).join(' ')}
          onDragOverCapture={event => state.onFolderDragOver(event, group.key)} onDropCapture={event => state.onFolderDrop(event, group.key)}
          onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) state.folderDrop.value = null }}>
          {!['auto', 'history'].includes(group.key) && renderGroupHeading(state, group, folderId, web, active)}
          {group.expanded && group.key === 'history' && <div className="filter">
            <input value={state.query.value} className="search" placeholder="搜索名称、目录"
              onChange={event => { state.query.value = event.target.value; state.onSearch() }} />
          </div>}
          {group.expanded && <div className="group-body">
            {state.visibleRows(group).map(entry => renderSessionRow(state, group, folderId, entry))}
            {!!hidden && <button type="button" className="load-more" onClick={event => { void state.loadMore(group, event) }}>加载更多…（还有 {hidden} 个）</button>}
            {group.key === 'auto' && !group.items.length && <p className="hint">暂无自动会话</p>}
            {group.key === 'history' && !group.items.length && !state.historyLoading.value && <p className="hint">暂无匹配的归档会话</p>}
            {group.key === 'history' && state.historyLoading.value && <p className="hint">加载中…</p>}
          </div>}
        </section>
      })}
    </div>
    {tool === 'web' && <button className="side-settings" title="会话栏配置" onClick={() => { state.settingsOpen.value = true }}>
      <svg className="gear-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
      </svg>配置
    </button>}
  </aside>
}
