import { Fragment, lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { captureReadingOffset, highlightText, readingDocument, restoreReadingOffset } from './readingFrame'
import { ensureOfflineRuntime } from './runtime'
import { searchOfflineSections } from './search'
import { syncOfflinePosition } from './syncPosition'
import {
  deleteOfflineBook, formatOfflineBytes, listOfflineBooks, offlineOwner, readOfflineBook, readOfflinePosition,
  saveOfflinePosition, type OfflineBook, type OfflineBookSummary,
} from './store'
import './OfflineLibrary.css'

const PdfPage = lazy(() => import('./OfflinePdfPage'))
const shelfTitle = 'CodeYun 离线书架'
const clampSection = (book: OfflineBook, section: number) =>
  Number.isFinite(section) ? Math.max(0, Math.min(book.sections.length - 1, Math.trunc(section))) : 0

export default function OfflineLibrary() {
  const [books, setBooks] = useState<OfflineBookSummary[]>([])
  const [book, setBook] = useState<OfflineBook>()
  const [section, setSection] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [online, setOnline] = useState(() => navigator.onLine)
  const [sidebar, setSidebar] = useState(() => window.innerWidth > 700)
  const [panel, setPanel] = useState<'toc' | 'search' | 'annotations'>('toc')
  const [query, setQuery] = useState('')
  const [fontSize, setFontSize] = useState(18)
  const [zoom, setZoom] = useState(1)
  const [textView, setTextView] = useState(false)
  const [noteOpen, setNoteOpen] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [syncMessage, setSyncMessage] = useState('')

  const reading = useRef<{ book: OfflineBook; section: number; offset: number; anchor?: string } | undefined>(undefined)
  const owner = useRef(offlineOwner())
  const operation = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const disposeFrame = useRef<(() => void) | undefined>(undefined)
  const frame = useRef<HTMLIFrameElement>(null)
  const syncRequest = useRef<AbortController | undefined>(undefined)
  const current = book?.sections[section]
  const pageNote = book?.notes?.[String(section + 1)]
  const hits = useMemo(() => searchOfflineSections(book?.sections ?? [], query), [book, query])
  const sourceDocument = useMemo(() => readingDocument(current?.html ?? '', fontSize, query), [current, fontSize, query])
  const noteDocument = useMemo(() => readingDocument(pageNote ?? '', fontSize), [pageNote, fontSize])

  async function refreshBooks() {
    const scope = offlineOwner()
    const entries = await listOfflineBooks()
    if (scope === owner.current && scope === offlineOwner()) setBooks(entries)
  }

  async function remember() {
    clearTimeout(timer.current)
    const cursor = reading.current
    if (!cursor || cursor.book.owner !== offlineOwner()) return
    const { book, section, offset } = cursor
    try { await saveOfflinePosition({ key: book.key, section, offset, updatedAt: Date.now() }) }
    catch { if (book.owner === offlineOwner()) setError('阅读进度保存失败，请检查设备存储空间') }
  }

  function clearReader() {
    disposeFrame.current?.()
    syncRequest.current?.abort()
    syncRequest.current = undefined
    setSyncing(false)
    setSyncMessage('')
    reading.current = undefined
    setBook(undefined)
    setQuery('')
    setNoteOpen(false)
    setTextView(false)
    setZoom(1)
  }

  async function open(key: string) {
    const ticket = ++operation.current
    const scope = owner.current
    const active = () => ticket === operation.current && scope === offlineOwner()
    setBusy(true)
    setError('')
    await remember()
    try {
      const downloaded = await readOfflineBook(key)
      if (!active()) return
      if (!downloaded) throw new Error('此书尚未下载，或属于其他账号')
      const saved = await readOfflinePosition(key)
      if (!active()) return
      clearReader()
      const index = clampSection(downloaded, saved?.section ?? downloaded.initialSection)
      reading.current = { book: downloaded, section: index, offset: saved?.offset ?? downloaded.initialOffset }
      setSection(index)
      setBook(downloaded)
      history.replaceState(null, '', `?book=${encodeURIComponent(key)}`)
      document.title = `${downloaded.title} · 离线阅读`
    } catch (cause) {
      if (active()) { clearReader(); setError(cause instanceof Error ? cause.message : '书籍加载失败') }
    } finally {
      if (active()) setBusy(false)
    }
  }

  function navigate(index: number, offset = 0, anchor?: string) {
    const cursor = reading.current
    if (!cursor) return
    const next = clampSection(cursor.book, index)
    setSection(next)
    setNoteOpen(false)
    if (cursor.section !== next) {
      reading.current = { book: cursor.book, section: next, offset: Math.max(0, offset), anchor }
    } else {
      cursor.offset = Math.max(0, offset)
      const doc = frame.current?.contentDocument
      if (doc) {
        const target = anchor && doc.getElementById(anchor)
        if (target) target.scrollIntoView()
        else restoreReadingOffset(doc, offset)
      } else {
        cursor.anchor = anchor
      }
    }
    if (window.innerWidth <= 700) setSidebar(false)
    void remember()
  }

  function frameLoaded(frame: HTMLIFrameElement) {
    disposeFrame.current?.()
    const doc = frame.contentDocument, win = doc?.defaultView, cursor = reading.current
    if (!doc || !win || !cursor || cursor.book.owner !== offlineOwner()) return
    const initialOffset = cursor.offset
    const anchor = cursor.anchor && doc.getElementById(cursor.anchor)
    cursor.anchor = undefined
    let active = true
    const restore = () => {
      if (!active || reading.current !== cursor) return
      if (anchor) anchor.scrollIntoView()
      else restoreReadingOffset(doc, initialOffset)
    }
    restore()
    const capture = () => {
      if (!active || reading.current !== cursor) return
      const offset = captureReadingOffset(doc)
      if (offset === undefined) return
      cursor.offset = offset
      clearTimeout(timer.current)
      timer.current = setTimeout(() => { if (reading.current === cursor) void remember() }, 300)
    }
    const followAnchor = (event: MouseEvent) => {
      const href = (event.target as Element)?.closest('a')?.getAttribute('href')
      if (!href?.startsWith('#')) return
      event.preventDefault()
      let id = href.slice(1)
      try { id = decodeURIComponent(id) } catch { /* Use the literal fragment. */ }
      const local = doc.getElementById(id)
      if (local) { local.scrollIntoView(); return }
      const target = cursor.book.toc.find(item => item.id === id || item.anchor === id)?.section
        ?? cursor.book.sections.findIndex(part => new DOMParser().parseFromString(part.html, 'text/html').getElementById(id))
      if (target >= 0) navigate(target, 0, id)
    }
    const images = Array.from(doc.images).filter(image => !image.complete)
    for (const image of images) {
      image.addEventListener('load', restore, { once: true })
      image.addEventListener('error', restore, { once: true })
    }
    win.addEventListener('scroll', capture, { passive: true })
    doc.addEventListener('click', followAnchor)
    disposeFrame.current = () => {
      active = false
      win.removeEventListener('scroll', capture)
      doc.removeEventListener('click', followAnchor)
      for (const image of images) {
        image.removeEventListener('load', restore)
        image.removeEventListener('error', restore)
      }
    }
  }

  async function shelf() {
    ++operation.current
    void remember()
    clearReader()
    setError('')
    setBusy(false)
    history.replaceState(null, '', location.pathname)
    document.title = shelfTitle
    try { await refreshBooks() }
    catch { setError('无法读取本地书架，请检查浏览器存储权限') }
  }

  async function remove(key: string) {
    try { await deleteOfflineBook(key); await refreshBooks() }
    catch { setError('删除失败，请重试') }
  }

  async function sync() {
    const cursor = reading.current
    if (!cursor || !navigator.onLine || syncRequest.current) return
    const request = new AbortController()
    syncRequest.current = request
    setSyncing(true)
    setSyncMessage('')
    try {
      await syncOfflinePosition(cursor.book, cursor.section, cursor.offset, request.signal)
      if (syncRequest.current === request) setSyncMessage('进度已同步')
    } catch (cause) {
      if (syncRequest.current === request) setSyncMessage(cause instanceof Error ? cause.message : '同步失败，本地进度已保留')
    } finally {
      if (syncRequest.current === request) { syncRequest.current = undefined; setSyncing(false) }
    }
  }

  useEffect(() => {
    const networkChanged = () => setOnline(navigator.onLine)
    const accountChanged = () => {
      const scope = offlineOwner()
      if (owner.current === scope) return
      owner.current = scope
      setBooks([])
      void shelf()
    }
    const pageHidden = () => { void remember() }
    window.addEventListener('online', networkChanged)
    window.addEventListener('offline', networkChanged)
    window.addEventListener('storage', accountChanged)
    window.addEventListener('focus', accountChanged)
    window.addEventListener('pagehide', pageHidden)
    void (async () => {
      const ticket = operation.current
      try {
        await refreshBooks()
        if (ticket !== operation.current) return
        const key = new URLSearchParams(location.search).get('book')
        if (key) await open(key)
        if (navigator.onLine) void ensureOfflineRuntime().catch(cause => { setError(cause.message) })
      } catch { setError('无法读取本地书架，请检查浏览器存储权限') }
    })()
    return () => {
      ++operation.current
      void remember()
      disposeFrame.current?.()
      syncRequest.current?.abort()
      window.removeEventListener('online', networkChanged)
      window.removeEventListener('offline', networkChanged)
      window.removeEventListener('storage', accountChanged)
      window.removeEventListener('focus', accountChanged)
      window.removeEventListener('pagehide', pageHidden)
    }
  }, [])

  return <div className="offline-app">
    <header>
      {book && <button onClick={() => void shelf()}>离线书架</button>}
      <strong>{book?.title || shelfTitle}</strong>
      <span className="connection" role="status">{online ? '已联网' : '离线 · 飞行模式可用'}</span>
      {!book && online && <a href="/notes/library">在线图书馆</a>}
    </header>
    {error && <p className="error" role="alert">{error}</p>}
    {busy && <p className="busy" role="status">正在打开本地书籍…</p>}
    {!book ? <main className="shelf">
      <p>在图书馆右键或长按一本书，选择“下载供离线阅读”。下载完成后，将此页面加入书签，断网也可重新打开。</p>
      {!books.length && <p className="empty">当前账号还没有下载完成的书籍。</p>}
      <ul className="books">{books.map(item => <li key={item.key}>
        <button className="book-title" onClick={() => void open(item.key)}>{item.title}</button>
        <span>{item.kind === 'pdf' ? 'PDF' : item.kind === 'skill' ? '技能书' : '电子书'} · {item.sectionCount} {item.kind === 'pdf' ? '页' : '章节'} · {formatOfflineBytes(item.bytes)}</span>
        <time>{new Date(item.downloadedAt).toLocaleString()}</time>
        <button onClick={() => void remove(item.key)} aria-label={`删除缓存 ${item.title}`}>删除缓存</button>
      </li>)}</ul>
      <small>缓存保存在当前设备的当前浏览器中。主动下载的书籍没有自动到期时间；清除网站数据会删除这些副本。</small>
    </main> : <>
      <nav className="toolbar" aria-label="阅读控制">
        <button aria-expanded={sidebar} onClick={() => setSidebar(!sidebar)}>目录 / 搜索</button>
        <button disabled={section === 0} onClick={() => navigate(section - 1)}>上一{book.kind === 'pdf' ? '页' : '章'}</button>
        <label>跳转 <input key={`${book.key}:${section}`} aria-label="跳转页或章节" type="number" min={1} max={book.sectionCount}
          defaultValue={section + 1} onBlur={event => {
            const field = event.currentTarget
            if (field.value && Number(field.value) !== section + 1) navigate(Number(field.value) - 1)
            field.value = String((reading.current?.section ?? section) + 1)
          }} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} /></label>
        <span>/ {book.sectionCount}</span>
        <button disabled={section + 1 === book.sectionCount} onClick={() => navigate(section + 1)}>下一{book.kind === 'pdf' ? '页' : '章'}</button>
        {book.kind === 'pdf' && <>
          <button onClick={() => setTextView(!textView)}>{textView ? '查看原文' : '查看文本'}</button>
          {!textView && <label>缩放 <select value={zoom} aria-label="PDF 缩放" onChange={event => setZoom(Number(event.target.value))}>
            <option value={1}>适合宽度</option><option value={1.5}>150%</option><option value={2}>200%</option>
          </select></label>}
          {pageNote && <button aria-expanded={noteOpen} onClick={() => setNoteOpen(!noteOpen)}>已有笔记</button>}
        </>}
        {(book.kind !== 'pdf' || textView) && <label>字号 <input type="range" aria-label="阅读字号" min={12} max={32}
          value={fontSize} onChange={event => setFontSize(Number(event.target.value))} /></label>}
        {online && book.owner !== 'anonymous' && <button disabled={syncing} onClick={() => void sync()}>{syncing ? '同步中…' : '同步进度'}</button>}
        <span role="status">{syncMessage}</span>
      </nav>
      <div className={`reader${sidebar ? ' with-sidebar' : ''}`}>
        {sidebar && <aside aria-label="离线导航">
          <div className="panel-tabs"><button onClick={() => setPanel('toc')}>目录</button>
            <button onClick={() => setPanel('search')}>搜索全书</button>
            <button onClick={() => setPanel('annotations')}>批注 {book.annotations.length}</button></div>
          {panel === 'toc' ? <ul className="toc">
            {book.toc.map(item => <li key={item.id}><button style={{ paddingLeft: 12 + Math.min(5, item.level) * 12 }}
              className={item.section === section ? 'active' : undefined} onClick={() => navigate(item.section, 0, item.anchor)}>{item.title}</button></li>)}
            {!book.toc.length && <li>此书没有目录，请按页查阅。</li>}
          </ul> : panel === 'search' ? <section className="search">
            <input type="search" placeholder="输入关键词" aria-label="搜索全书" value={query} onChange={event => setQuery(event.target.value)} />
            {query && <p>{hits.length} 条结果{hits.length === 200 ? '（最多显示 200 条）' : ''}</p>}
            <ul aria-label="全文搜索结果">{hits.map((hit, index) => <li key={index}><button onClick={() => navigate(hit.section, hit.offset)}>
              <strong>{hit.title}</strong><span>{hit.snippet}</span></button></li>)}</ul>
            {book.kind === 'pdf' && <small>搜索 PDF 文字与下载时已有的 OCR 文本。未识别的扫描页可查看完整原文。</small>}
          </section> : <ul className="annotations">{book.annotations.map((annotation, index) => <li key={index}>
            <blockquote style={{ borderColor: annotation.color }}>{annotation.quote_text}</blockquote><p>{annotation.comment_text}</p></li>)}</ul>}
        </aside>}
        <section className="content" aria-label="书籍正文">
          {book.kind === 'pdf' ? <>
            {book.pdf && <Suspense fallback={<p role="status">正在打开离线 PDF…</p>}>
              <PdfPage key={book.key} source={book.pdf} section={section} zoom={zoom} visible={!textView} />
            </Suspense>}
            {textView && <div className="text-page" style={{ fontSize }}><h2>{current?.title}</h2>
              {!current?.text && <p>此页暂无识别文本，请查看原文。</p>}
              <pre>{highlightText(current?.text ?? '', query).map((part, index) => part.match
                ? <mark key={index}>{part.text}</mark> : <Fragment key={index}>{part.text}</Fragment>)}</pre>
            </div>}
          </> : <iframe ref={frame} key={`${book.key}:${section}`} srcDoc={sourceDocument} title="离线书籍正文"
            sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" onLoad={event => frameLoaded(event.currentTarget)} />}
          {noteOpen && pageNote && <iframe className="page-note" srcDoc={noteDocument} title="已有页面笔记" sandbox="allow-same-origin" />}
        </section>
      </div>
      <footer>本地完整副本 · {current?.title} · 阅读进度自动保存在本机</footer>
    </>}
  </div>
}
