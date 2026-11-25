import React, { lazy, Suspense, useCallback, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { syncWeChatDbFromLive, type WeChatDbChat, type WeChatDbDevice, type WeChatDbLiveSyncResult } from '@/api/wechatArchive'
import { StandardPagination } from '@/components/StandardPagination'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { chatPreview, deviceOptionLabel, formatChatTime, formatNumber, getErrorMessage, typeLabel } from './archiveDisplay'
import { Avatar, MessageStream } from './MessageStream'
import { useArchiveChats, useArchiveDevices, useArchiveMessages, useArchiveStatus, useArchiveTypes } from './useArchiveQueries'
import './archive.css'

const Book = lazy(() => import('./ArchiveBook'))
const pageSizes = [20, 50, 100, 200]

export default function WeChatArchiveRoute({ account, route, navigation }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const qq = route.path.startsWith('/notes/qq-data')
  return <Archive key={`${generation}:${qq}`} qq={qq} navigation={navigation} />
}

function Archive({ qq, navigation }: { qq: boolean; navigation: RouteNavigation }) {
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [chatSize, setChatSize] = useState(50)
  const [messageSize, setMessageSize] = useState(20)
  const [chatDraft, setChatDraft] = useState('')
  const [messageDraft, setMessageDraft] = useState('')
  const report = useCallback((message: string) => setError(message), [])
  const refresh = useCallback(() => {
    setError('')
    setRevision(value => value + 1)
  }, [])
  const { devices, device, select, loading } = useArchiveDevices(qq, revision, report)
  const selectDevice = (next: string) => {
    setError('')
    setNotice('')
    select(next)
  }
  return <main className="wechat-db-page" data-archive-kind={qq ? 'qq' : 'wechat'}>
    <ArchiveWorkspace key={device?.id ?? ''} {...{
      qq, navigation, device, devices, revision, selectDevice, loading, refresh, setNotice,
      chatSize, setChatSize, messageSize, setMessageSize, chatDraft, setChatDraft, messageDraft, setMessageDraft,
      error, notice, report,
    }} />
  </main>
}

interface WorkspaceProps {
  qq: boolean
  navigation: RouteNavigation
  device?: WeChatDbDevice
  devices: WeChatDbDevice[]
  revision: number
  selectDevice: (id: string) => void
  loading: boolean
  refresh: () => void
  chatSize: number
  setChatSize: (size: number) => void
  messageSize: number
  setMessageSize: (size: number) => void
  chatDraft: string
  setChatDraft: (text: string) => void
  messageDraft: string
  setMessageDraft: (text: string) => void
  error: string
  notice: string
  report: (message: string) => void
  setNotice: (message: string) => void
}

function syncDescription(device: WeChatDbDevice | undefined, result: WeChatDbLiveSyncResult | null, qq: boolean) {
  if (result?.structured && qq) {
    return `上次同步 ${result.elapsed_seconds}s，新增 ${result.structured.inserted} 条，共 ${result.structured.total} 条`
  }
  if (result) return `上次同步 ${result.elapsed_seconds}s，新增资源 ${result.media?.new_files ?? 0}`
  if (device?.can_sync_live) return qq ? '读取运行中的 TIM，并把 QQ 消息结构化存入 CodeYun' : '复制本机微信数据库快照、解密并导出新增资源'
  return qq ? '需要本机 TIM 正在运行' : '只能同步本机微信数据'
}

function ArchiveWorkspace(props: WorkspaceProps) {
  const { device, devices, revision, qq, chatSize, chatDraft, setChatDraft, refresh, report, setNotice } = props
  const deviceId = device?.id ?? ''
  const [folded, setFolded] = useState(false)
  const [chatPage, setChatPage] = useState(1)
  const [chatSearch, setChatSearch] = useState(chatDraft.trim())
  const [cachedChat, selectChat] = useState<WeChatDbChat | null>(null)
  const [syncResult, setSyncResult] = useState<WeChatDbLiveSyncResult | null>(null)
  const [syncing, setSyncing] = useState(false)
  const syncController = useRef<AbortController | null>(null)
  useLayoutEffect(() => () => syncController.current?.abort(), [])
  const status = useArchiveStatus(deviceId, revision, report)
  const chats = useArchiveChats({ device: deviceId, revision, search: chatSearch, page: chatPage, size: chatSize, folded }, report)
  const selected = chats.items.find(item => item.username === cachedChat?.username) ?? cachedChat

  async function sync() {
    if (!deviceId || !device?.can_sync_live || syncController.current) return
    const request = new AbortController()
    syncController.current = request
    setSyncing(true)
    report('')
    setNotice('')
    try {
      const result = await syncWeChatDbFromLive({ device_id: deviceId }, request.signal)
      if (request.signal.aborted) return
      setSyncResult(result)
      refresh()
      setNotice(qq && result.structured
        ? `同步完成，新增 ${result.structured.inserted} 条，共 ${result.structured.total} 条`
        : `同步完成，复制 ${result.copy.copied}，解密 ${result.decrypt.decrypted}，新增资源 ${result.media?.new_files ?? 0}`)
    } catch (error) {
      if (!request.signal.aborted) report(getErrorMessage(error))
    } finally {
      if (syncController.current === request) syncController.current = null
      if (!request.signal.aborted) setSyncing(false)
    }
  }

  function applyChatSearch(keyword: string) {
    setChatSearch(keyword.trim())
    setChatPage(1)
  }

  return <>
    <aside className="conversation-sidebar">
      <div className="device-switcher">
        <select className="device-select" value={deviceId} aria-label="选择设备"
          onChange={event => props.selectDevice(event.currentTarget.value)} disabled={!devices.length}>
          {!devices.length && <option value="">{props.loading ? '正在读取设备…' : qq ? '暂无 QQ/TIM 设备' : '暂无微信设备'}</option>}
          {devices.map(item => <option key={item.id} value={item.id} disabled={!item.ready && !item.current}>{deviceOptionLabel(item)}</option>)}
        </select>
      </div>
      {folded && <div className="folded-list-header">
        <button type="button" className="folded-back" aria-label="返回会话列表" onClick={() => { setFolded(false); setChatPage(1) }}>‹</button>
        <span>折叠的聊天</span>
      </div>}
      <form className="sidebar-search" onSubmit={event => { event.preventDefault(); applyChatSearch(chatDraft) }}>
        <input type="search" aria-label="搜索会话" placeholder="搜索会话" value={chatDraft}
          onChange={event => {
            const value = event.currentTarget.value
            setChatDraft(value)
            if (!value) applyChatSearch('')
          }} />
        <button type="submit" disabled={!deviceId}>搜索</button>
        <button type="button" disabled={props.loading || syncing} aria-label="刷新归档" title="刷新归档" onClick={refresh}>↻</button>
      </form>
      <div className="sidebar-meta"><span>{formatNumber(chats.total)} 个会话</span><span>第 {chats.page} 页</span></div>
      <CatalogViewport className="conversation-list" label="会话列表">
        <div aria-busy={chats.loading}>
          {chats.items.map(chat => <ConversationRow key={chat.username} chat={chat}
            active={!chat.is_folded_entry && selected?.username === chat.username}
            open={() => {
              if (chat.is_folded_entry) { setFolded(true); setChatPage(1) }
              else if (selected?.username === chat.username) refresh()
              else selectChat(chat)
            }} />)}
          {!chats.items.length && <div className="empty-state" role="status">{chats.loading ? '正在读取会话…' : '暂无会话'}</div>}
        </div>
      </CatalogViewport>
      <div className="conversation-footer">
        <StandardPagination page={chats.page} pageSize={chatSize} total={chats.total} pageSizeOptions={pageSizes} disabled={!deviceId}
          onPageChange={setChatPage} onPageSizeChange={size => { props.setChatSize(size); setChatPage(1) }} />
      </div>
    </aside>
    <MessagePane key={selected?.username ?? ''} {...{
      ...props, deviceId, status, selected, syncing, syncTitle: syncDescription(device, syncResult, qq), sync,
    }} />
  </>
}

function ConversationRow({ chat, active, open }: { chat: WeChatDbChat; active: boolean; open: () => void }) {
  const folded = chat.is_folded_entry
  const name = folded ? '折叠的聊天' : chat.name
  const count = folded ? chat.unread_count : chat.message_count
  return <button type="button" className={`conversation-row ${active ? 'active' : ''} ${folded ? 'folded-entry' : ''}`}
    aria-label={name} aria-pressed={folded ? undefined : active} onClick={open}>
    {folded ? <span className="folded-entry-icon">{chat.message_count}</span>
      : <Avatar name={name} url={chat.avatar_data_url} className={chat.chat_type === 'chatroom' ? 'group' : ''} />}
    <div className="conversation-main">
      <div className="conversation-title"><strong>{name}</strong><time>{formatChatTime(chat.last_time)}</time></div>
      <div className="conversation-preview"><span>{chatPreview(chat)}</span>{(folded || Boolean(count)) && <em>{formatNumber(count)}</em>}</div>
    </div>
  </button>
}

function MessagePane({
  deviceId, status, selected, syncing, syncTitle, sync,
  device, revision, qq, messageDraft, setMessageDraft, messageSize, setMessageSize,
  navigation, error, notice, report,
}: WorkspaceProps & {
  deviceId: string; status: ReturnType<typeof useArchiveStatus>; selected: WeChatDbChat | null
  syncing: boolean; syncTitle: string; sync: () => Promise<void>
}) {
  const [search, setSearch] = useState(messageDraft.trim())
  const [searchAttempt, setSearchAttempt] = useState(0)
  const [type, setType] = useState('')
  const [pageRequest, setPageRequest] = useState<{ revision: number; page: number } | null>(null)
  const [bookOpen, setBookOpen] = useState(false)
  const username = selected?.username ?? ''
  const types = useArchiveTypes(deviceId, username, revision, report)
  const messages = useArchiveMessages({
    device: deviceId, username, revision: revision + searchAttempt, qq, search, type,
    page: pageRequest?.revision === revision ? pageRequest.page : null,
    size: messageSize, initialCount: selected?.message_count ?? null,
  }, report)

  function applySearch(value: string) {
    setSearch(value.trim())
    setPageRequest(null)
    setSearchAttempt(attempt => attempt + 1)
  }

  const source = selected?.username || status?.db_storage_path || '未读取'
  const cacheText = qq && status
    ? status.structured_total
      ? ` · CodeYun缓存 ${formatNumber(status.structured_total)} 条 / ${formatNumber(status.structured_chats)} 会话`
      : status.structured_ready ? ' · CodeYun缓存已就绪' : ' · 尚未写入CodeYun缓存'
    : ''
  return <section className="chat-shell" aria-label="聊天归档">
    <div>
      <header className="chat-header">
        <div className="chat-title">
          <h1>{selected?.name || (qq ? 'QQ数据' : '微信数据')}</h1>
          <span title={status?.archive_path || status?.db_storage_path}>{source}{cacheText}</span>
        </div>
        <form className="chat-tools" onSubmit={event => { event.preventDefault(); applySearch(messageDraft) }}>
          <input type="search" className="message-search" aria-label="搜索消息" placeholder="搜索消息" value={messageDraft}
            onChange={event => {
              const value = event.currentTarget.value
              setMessageDraft(value)
              if (!value && search) applySearch('')
            }} />
          <select className="type-select" aria-label="消息类型" value={type} disabled={!username}
            onChange={event => { setType(event.currentTarget.value); setPageRequest(null) }}>
            <option value="">全部类型</option>
            {type && !types.some(item => String(item.local_type) === type) && <option value={type}>{typeLabel(type)}</option>}
            {types.map(item => <option key={item.local_type} value={String(item.local_type)}>
              {typeLabel(item.local_type)} {formatNumber(item.count)}
            </option>)}
          </select>
          <button type="submit" disabled={!username}>查询</button>
          {!qq && selected?.chat_type === 'chatroom' &&
            <button type="button" onClick={() => setBookOpen(true)}>语录成书</button>}
          <button type="button" disabled={!device?.can_sync_live || syncing} title={syncTitle}
            onClick={() => { void sync() }}>{syncing ? '正在同步…' : '同步本机'}</button>
        </form>
      </header>
      {error && <p className="archive-feedback" role="alert">{error}</p>}
      {notice && <p className="archive-feedback" role="status">{notice}</p>}
    </div>
    <MessageStream messages={messages.items} chat={selected} device={deviceId} self={status?.self_username}
      loading={messages.loading} resources={messages.resources} report={report} />
    <footer className="chat-footer">
      <span>第 {messages.page} 页 · {formatNumber(messages.total)} 条</span>
      <StandardPagination page={messages.page} pageSize={messageSize} total={messages.total} pageSizeOptions={pageSizes}
        disabled={!username} onPageChange={page => setPageRequest({ revision, page })}
        onPageSizeChange={size => { setMessageSize(size); setPageRequest(null) }} />
    </footer>
    {bookOpen && selected && deviceId && <Suspense fallback={<p role="status">正在加载书稿界面…</p>}>
      <Book chat={selected} device={deviceId} close={() => setBookOpen(false)} openLibrary={path => {
        setBookOpen(false)
        navigation.push(path.startsWith('/') && !path.startsWith('//') ? path : '/notes/library')
      }} />
    </Suspense>}
  </section>
}
