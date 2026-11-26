import React, { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties, type ComponentProps } from 'react'
import { extractRichTextOutline, type RichTextDocument } from '@/components/rich-text/document'
import { formatNoteDateTime } from '@/utils/dateFormat'
import type { SkillBookSkill } from '@/api/skillBooks'
import { ReaderDockLayout } from './ReaderDockLayout'
import { ReaderStatus } from './ReaderStatus'
import { ReaderTocTree } from './ReaderTocTree'
import { ReaderChapterOutline } from './ReaderChapterOutline'
import { appendReaderHeadings, chapterOutlineHeadings, splitReaderTree } from './readerTree'
import { createSkillBookSession, readSkillPreference, writeSkillPreference } from './skillBookSession'
import { LibraryAnnotatedDocument } from './LibraryAnnotatedDocument'
import type { ReaderContextMenuActions } from './readerMenuRequest'
import './skillBookReader.css'

const ReaderQaPanel = lazy(() => import('./ReaderQaPanel'))
const ReaderNotesPanel = lazy(() => import('./ReaderNotesPanel'))
const languageKey = 'codeyun.skill-book.local.language.v1'
const levelKey = 'codeyun.reader.outline-level.local-skill'
const noMenuActions = () => ({})
const noTool = () => null

type SkillDock = Pick<ComponentProps<typeof ReaderDockLayout>, 'layout' | 'tools' | 'actions' | 'request' | 'contentOnly' | 'central'>
interface Props {
  bookshelfId: string
  owner?: number
  active: boolean
  dock: SkillDock
  themeClass: string
  canPersist: () => boolean
  title: (title: string) => void
  notify: (kind: 'error', message: string) => void
  contextMenu: (event: MouseEvent, read: () => ReaderContextMenuActions) => void
}

function tree(skills: SkillBookSkill[], numbers: Map<string, string>) {
  return skills.flatMap(skill => {
    const main = skill.chapters.find(chapter => chapter.kind === 'main')
    return skill.chapters.map(chapter => ({ id: chapter.id, parentId: chapter.kind === 'main' ? null : main?.id,
      title: chapter.kind === 'main' ? skill.name : chapter.title, number: numbers.get(chapter.id) }))
  })
}

function relativePath(base: string, href: string) {
  let decoded: string
  try { decoded = decodeURIComponent(href).replace(/\\/g, '/') } catch { return '' }
  const parts = decoded.startsWith('/') ? [] : base.split('/').slice(0, -1)
  for (const part of decoded.split('/')) {
    if (part === '..') parts.pop()
    else if (part && part !== '.') parts.push(part)
  }
  return parts.join('/')
}

export function SkillBookReader(props: Props) {
  const { bookshelfId, owner, active, dock, themeClass, contextMenu, notify, title } = props
  const latest = useRef(props)
  latest.current = props
  const viewport = useRef<HTMLDivElement>(null)
  const offset = useRef(0)
  const lastRestore = useRef<{ offset: number } | null>(null)
  const [book] = useState(() => createSkillBookSession({ bookshelfId, owner,
    canPersist: () => latest.current.canPersist(), readOffset: () => offset.current }))
  const { catalog, chapterId, content, loadingCatalog, loadingChapter, catalogError, chapterError, translationError, restore } =
    useSyncExternalStore(book.subscribe, book.getSnapshot)
  const [language, setLanguage] = useState(readSkillPreference(languageKey) === 'original' ? 'original' : 'zh')
  const [search, setSearch] = useState('')
  const [heading, setHeading] = useState('')
  const [position, setPosition] = useState(0)
  const [outlineLevel, setLevel] = useState(() => {
    const value = Number(readSkillPreference(levelKey))
    return [1, 2, 3, 4].includes(value) ? value : 0
  })
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const chapters = useMemo(() => catalog?.skills.flatMap(skill => skill.chapters) ?? [], [catalog])
  const index = chapters.findIndex(chapter => chapter.id === chapterId)
  const chapter = content?.chapter ?? chapters[index]
  const english = chapter?.source_language === 'en'
  const translated = Boolean(english && content?.translation.status === 'done' && content.translation.markdown)
  const showTranslation = language === 'zh' && translated
  const doc = useMemo<RichTextDocument | null>(() => content ? {
    id: showTranslation ? `${chapterId}:zh-CN` : chapterId, title: content.chapter.title,
    content: showTranslation ? content.translation.markdown : content.markdown, format: 'markdown',
    revision: showTranslation ? content.translation.revision : content.chapter.revision,
    capabilities: { canEdit: false, canAnnotate: Boolean(owner), canEditContent: false, editMode: null, sourcePolicy: 'external' },
  } : null, [content, showTranslation, chapterId, owner])
  const headings = useMemo(() => extractRichTextOutline(doc), [doc])
  const subheadings = chapterOutlineHeadings(headings, doc?.title ?? '')
  const query = search.trim().toLowerCase()
  const numbers = useMemo(() => new Map(catalog?.skills.flatMap((skill, i) =>
    skill.chapters.filter(item => item.kind === 'main').map(item => [item.id, String(i + 1)] as const)) ?? []), [catalog])
  const notesTree = useMemo(() => tree(catalog?.skills ?? [], numbers), [catalog, numbers])
  const toc = useMemo(() => query ? tree((catalog?.skills ?? []).flatMap(skill => {
    if (`${skill.name}\n${skill.description}`.toLowerCase().includes(query)) return [skill]
    const matches = skill.chapters.filter(item => item.title.toLowerCase().includes(query))
    return matches.length ? [{ ...skill, chapters: matches }] : []
  }), numbers) : notesTree, [query, catalog, notesTree, numbers])
  const withHeadings = appendReaderHeadings(toc, chapterId, subheadings)
  const activeTarget = withHeadings.some(item => item.id === `heading:${heading}`) ? `heading:${heading}` : chapterId
  const split = outlineLevel ? splitReaderTree(withHeadings, activeTarget, outlineLevel) : null
  const capacity = Math.max(1, catalog?.page_capacity_units ?? 1000)
  const page = chapter?.character_count
    ? Math.floor((chapter.book_character_start + Math.min(chapter.character_count - 1, position)) / capacity) + 1
    : chapter?.page_start ?? 1
  const width = catalog?.page_width_mm ?? 210
  const height = catalog?.page_height_mm ?? 297
  const paperWidth = Math.round(760 * width / 210)
  const freed = (dock.layout.regions.left.visible && dock.layout.regions.left.active.length ? 0 : 260) +
    (dock.layout.regions.right.visible && dock.layout.regions.right.active.length ? 0 : 220)
  const paper = { '--skill-page-width': `${paperWidth}px`, '--skill-reading-max-width': `${paperWidth + freed}px`,
    '--skill-page-aspect-ratio': `${width} / ${height}` } as CSSProperties

  function headingAtViewport() {
    const node = viewport.current
    if (!node) return
    const top = node.getBoundingClientRect().top
    let first = headings[0]?.id ?? ''
    for (const item of headings) {
      const match = node.querySelector<HTMLElement>(`#${CSS.escape(item.id)}`)
      if (!match) continue
      if (match.getBoundingClientRect().top - top > 72) break
      first = item.id
    }
    setHeading(first)
  }

  function scroll() {
    if (!latest.current.active || !viewport.current || !content) return
    const node = viewport.current
    const max = node.scrollHeight - node.clientHeight
    offset.current = max > 0 ? Math.round(Math.max(0, Math.min(1, node.scrollTop / max)) * content.chapter.character_count) : 0
    setPosition(offset.current)
    headingAtViewport()
    clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => book.persist(offset.current), 180)
  }

  function select(id: string) {
    if (id === chapterId) return
    clearTimeout(saveTimer.current)
    book.persist(offset.current)
    void book.select(id)
  }

  function navigateHeading(id: string) {
    const node = viewport.current
    const match = node?.querySelector<HTMLElement>(`#${CSS.escape(id)}`)
    if (node && match) {
      node.scrollTop += match.getBoundingClientRect().top - node.getBoundingClientRect().top - 16
      setHeading(id)
    }
  }

  function selectTree(id: string) {
    if (id.startsWith('heading:')) navigateHeading(id.slice(8))
    else select(id)
  }

  function onLink({ href, event }: { href: string; event: MouseEvent }) {
    const path = href.split('#', 1)[0]
    if (!chapter || !path.toLowerCase().endsWith('.md') || /^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith('//')) return
    const relative = relativePath(chapter.relative_path, path)
    const target = chapters.find(item => item.relative_path === relative)
    if (target) { event.preventDefault(); select(target.id) }
  }

  useLayoutEffect(() => {
    void book.refresh()
    return () => { clearTimeout(saveTimer.current); book.persist(offset.current); book.dispose() }
  }, [book])
  useLayoutEffect(() => {
    book.setActive(active)
    if (!active) { clearTimeout(saveTimer.current); book.persist(offset.current) }
  }, [active, book])
  useLayoutEffect(() => { if (catalog?.title) title(catalog.title) }, [catalog?.title])
  useLayoutEffect(() => {
    if (!active || !restore || lastRestore.current === restore || !content || !viewport.current) return
    lastRestore.current = restore
    const node = viewport.current
    const count = content.chapter.character_count
    offset.current = Math.min(count, Math.max(0, restore.offset))
    setPosition(offset.current)
    node.scrollTop = count > 0 ? (node.scrollHeight - node.clientHeight) * offset.current / count : 0
    headingAtViewport()
  }, [restore, chapterId, active])
  useLayoutEffect(() => {
    if (!active) return
    const handle = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
        (event.target instanceof HTMLElement && event.target.closest('input, textarea, [contenteditable="true"], [role="tablist"], [role="tree"], [role="dialog"]'))) return
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
      const target = chapters[index + (event.key === 'ArrowLeft' ? -1 : 1)]
      if (target) { event.preventDefault(); select(target.id) }
    }
    window.addEventListener('keydown', handle, true)
    return () => window.removeEventListener('keydown', handle, true)
  }, [active, chapters, index, chapterId])

  const openMenu = useRef((event: MouseEvent) => contextMenu(event, noMenuActions)).current

  function renderTool(id: string, visible: boolean) {
    if (id === 'toc') return <section className="reader-navigation-panel">
      <input className="skill-catalog-search" type="search" value={search} placeholder="搜索目录" aria-label="搜索目录" onChange={event => setSearch(event.currentTarget.value)} />
      {loadingCatalog && !catalog ? <ReaderStatus message="正在读取目录…" /> : catalogError && !catalog
        ? <ReaderStatus message={catalogError} error onRetry={() => { void book.refresh() }} />
        : <ReaderTocTree items={split?.toc ?? toc} activeId={split?.tocActiveId ?? chapterId} storageKey="codeyun.reader.tree.local-skill"
          expandAll={Boolean(query)} outline={{ level: outlineLevel, themeClass, onSelect(level) {
            setLevel(level); writeSkillPreference(levelKey, String(level))
          } }} onSelect={selectTree} />}
    </section>
    if (id === 'outline') return <section className="reader-navigation-panel">
      {split ? <ReaderTocTree items={split.outline} activeId={split.outlineActiveId} storageKey="codeyun.reader.split-outline.local-skill" onSelect={selectTree} />
        : <ReaderChapterOutline items={headings} activeId={heading} documentTitle={doc?.title ?? ''} onSelect={navigateHeading} />}
    </section>
    if (!catalog) return null
    if (id === 'qa') return <Suspense fallback={null}><ReaderQaPanel resourceType="skill-book" resourceId={catalog.asset_id}
      chapterId={chapterId} chapterTitle={chapter?.title} bookshelfId={bookshelfId} bookTitle={catalog.title} owner={owner}
      navigate={source => { if (source.chapter_id) select(source.chapter_id) }} /></Suspense>
    if (id === 'notes') return <Suspense fallback={null}><ReaderNotesPanel resourceType="skill-book" resourceId={catalog.asset_id}
      chapterId={chapterId} items={notesTree} bookTitle="Skill 图书" owner={owner} active={active && visible} /></Suspense>
    return null
  }

  function changeLanguage(next: 'zh' | 'original') {
    if (language === next) return
    clearTimeout(saveTimer.current)
    book.persist(offset.current)
    setLanguage(next)
    writeSkillPreference(languageKey, next)
    if (viewport.current) viewport.current.scrollTop = 0
    offset.current = 0
    setPosition(0)
    setHeading('')
  }

  return <ReaderDockLayout {...dock} contentScroll="hidden" renderTool={renderTool} renderTitle={noTool} renderActions={noTool} onContextMenu={openMenu}>
    <header className="skill-book-content-toolbar">
      <div><strong>{chapter?.title ?? '未选择章节'}</strong>
        {catalog && <span>页码：{page}/{catalog.estimated_page_count}</span>}
        {chapter && <span className="skill-book-file-times">创建：{formatNoteDateTime(chapter.created_at * 1000)} · 修改：{formatNoteDateTime(chapter.modified_at * 1000)}</span>}
      </div>
      <div className="skill-book-content-actions">
        {translated ? <div role="group" aria-label="正文语言">
          <button type="button" aria-pressed={showTranslation} onClick={() => changeLanguage('zh')}>中文</button>
          <button type="button" aria-pressed={!showTranslation} onClick={() => changeLanguage('original')}>原文</button>
        </div> : english && content && content.translation.status !== 'not_needed' && <span className="skill-book-translation-status"
          title={translationError || content.translation.error_message}>{translationError || content.translation.status === 'error' ? '中文版生成失败' : '中文版生成中'}</span>}
        <button type="button" disabled={index <= 0} aria-keyshortcuts="ArrowLeft" onClick={() => select(chapters[index - 1].id)}>上一篇</button>
        <button type="button" disabled={index < 0 || index >= chapters.length - 1} aria-keyshortcuts="ArrowRight" onClick={() => select(chapters[index + 1].id)}>下一篇</button>
      </div>
    </header>
    {loadingCatalog && !catalog ? <ReaderStatus message="正在读取目录…" />
      : loadingChapter ? <ReaderStatus message="正在读取最新内容…" />
        : catalogError || chapterError ? <ReaderStatus message={catalogError || chapterError} error
          onRetry={() => { if (catalogError) void book.refresh(); else void book.retryChapter() }} />
          : <div ref={viewport} className="skill-book-document" style={paper} onScroll={scroll}>
            {doc && catalog && <LibraryAnnotatedDocument resourceType="skill-book" resourceId={catalog.asset_id} chapterId={doc.id}
              document={doc} active={active} canPersist={props.canPersist} notify={notify} onLink={onLink} />}
          </div>}
  </ReaderDockLayout>
}
