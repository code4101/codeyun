import {
  fetchLocalSkillBookCatalog, fetchLocalSkillBookChapter, fetchLocalSkillBookReadingState, syncLocalSkillBookTranslations,
  updateLocalSkillBookReadingState, type SkillBookCatalog, type SkillBookChapterContent,
} from '@/api/skillBooks'

const catalogInterval = 5 * 60 * 1000
const translationInterval = 2000
const legacyChapterKey = 'codeyun.skill-book.local.last-chapter'

export function readSkillPreference(key: string) {
  try { return localStorage.getItem(key) } catch { return null }
}

export function writeSkillPreference(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* Session-only preference. */ }
}

interface Snapshot {
  catalog: SkillBookCatalog | null
  chapterId: string
  content: SkillBookChapterContent | null
  loadingCatalog: boolean
  loadingChapter: boolean
  catalogError: string
  chapterError: string
  translationError: string
  restore: { offset: number } | null
}

const empty: Snapshot = {
  catalog: null, chapterId: '', content: null, loadingCatalog: true, loadingChapter: false,
  catalogError: '', chapterError: '', translationError: '', restore: null,
}

/** A bookshelf and account own their catalog, chapter, polling and progress writes. */
export function createSkillBookSession({ bookshelfId, owner, canPersist, readOffset }: {
  bookshelfId: string
  owner?: number
  canPersist: () => boolean
  readOffset: () => number
}) {
  const lastChapterKey = `${legacyChapterKey}:${owner ?? 'guest'}:${bookshelfId}`
  const listeners = new Set<() => void>()
  let snapshot = empty
  let active = false
  const scope = new AbortController()
  let catalogRequest: Promise<void> | null = null
  let chapterScope: AbortController | null = null
  let refreshTimer: ReturnType<typeof setInterval> | undefined
  let pollTimer: ReturnType<typeof setTimeout> | undefined
  let translationSync: Promise<void> | null = null
  let lastSyncedRevision: string | undefined
  let progressRequest: Promise<void> = Promise.resolve()

  function update(changes: Partial<Snapshot>) {
    if (scope.signal.aborted) return
    snapshot = { ...snapshot, ...changes }
    listeners.forEach(listener => listener())
  }

  function remember(id: string) {
    if (canPersist()) writeSkillPreference(lastChapterKey, id)
  }

  function persist(offset: number) {
    const chapter = snapshot.content?.chapter
    if (!chapter || chapter.id !== snapshot.chapterId || !canPersist()) return
    remember(chapter.id)
    const payload = { chapter_id: chapter.id, chapter_revision: chapter.revision,
      character_offset: Math.max(0, Math.min(chapter.character_count, offset)) }
    progressRequest = progressRequest.then(async () => {
      if (canPersist()) await updateLocalSkillBookReadingState(payload)
    }).catch(error => { console.warn('Failed to save Skill reading position:', error) })
  }

  function stopPolling() { clearTimeout(pollTimer); pollTimer = undefined }

  function needsTranslation(content: SkillBookChapterContent | null): content is SkillBookChapterContent {
    return content?.chapter.source_language === 'en' &&
      (content.translation.status === 'missing' || content.translation.status === 'pending')
  }

  function syncTranslations(catalog: SkillBookCatalog) {
    if (!catalog.skills.some(skill => skill.chapters.some(chapter => chapter.source_language === 'en')) ||
      translationSync || lastSyncedRevision === catalog.revision) return
    lastSyncedRevision = catalog.revision
    translationSync = syncLocalSkillBookTranslations(scope.signal).then(() => undefined).catch(() => {
      lastSyncedRevision = undefined
      if (needsTranslation(snapshot.content)) {
        stopPolling()
        update({ translationError: '中文版生成服务暂不可用' })
      }
    }).finally(() => { translationSync = null })
  }

  function pollTranslation() {
    stopPolling()
    const { content, translationError } = snapshot
    const request = chapterScope
    if (!active || !needsTranslation(content) || translationError || !request || request.signal.aborted) return
    pollTimer = setTimeout(async () => {
      try {
        const next = await fetchLocalSkillBookChapter(content.chapter.id, request.signal)
        if (!request.signal.aborted && chapterScope === request) {
          update({ content: next })
          pollTranslation()
        }
      } catch {
        if (!request.signal.aborted && chapterScope === request) update({ translationError: '中文版状态读取失败' })
      }
    }, translationInterval)
  }

  async function loadChapter(id: string, offset = 0, silent = false) {
    if (!snapshot.catalog?.skills.some(skill => skill.chapters.some(chapter => chapter.id === id))) return
    stopPolling()
    chapterScope?.abort()
    const request = new AbortController()
    chapterScope = request
    remember(id)
    update({ chapterId: id, loadingChapter: !silent, chapterError: '', translationError: '', ...(!silent ? { content: null } : {}) })
    try {
      const content = await fetchLocalSkillBookChapter(id, request.signal)
      if (request.signal.aborted) return
      update({ content, restore: { offset }, loadingChapter: false })
      pollTranslation()
    } catch (error) {
      if (request.signal.aborted) return
      const status = (error as { response?: { status?: number } } | null)?.response?.status
      if (status === 401 || status === 403) update({ content: null, chapterError: '没有权限读取该章节', loadingChapter: false })
      else if (!silent) update({ chapterError: '章节读取失败', loadingChapter: false })
    }
  }

  async function refreshCatalog(silent: boolean) {
    if (!silent) update({ loadingCatalog: true, catalogError: '' })
    try {
      const catalog = await fetchLocalSkillBookCatalog(bookshelfId, scope.signal)
      if (scope.signal.aborted) return
      const initial = !snapshot.catalog
      const previousRevision = snapshot.catalog?.revision
      update({ catalog })
      syncTranslations(catalog)
      const saved = initial ? await fetchLocalSkillBookReadingState(scope.signal).catch(() => null) : null
      if (scope.signal.aborted) return
      const chapters = catalog.skills.flatMap(skill => skill.chapters)
      const requested = snapshot.chapterId || saved?.chapter_id || readSkillPreference(lastChapterKey) || readSkillPreference(legacyChapterKey)
      const chapter = chapters.find(item => item.id === requested) ?? chapters[0]
      if (!chapter) {
        stopPolling()
        chapterScope?.abort()
        update({ chapterId: '', content: null, chapterError: '', loadingChapter: false })
      } else if (chapter.id !== snapshot.chapterId || (!snapshot.content && !snapshot.loadingChapter)) {
        await loadChapter(chapter.id, saved?.chapter_id === chapter.id ? saved.character_offset : 0)
      } else if (previousRevision !== catalog.revision && snapshot.content && chapter.revision !== snapshot.content.chapter.revision) {
        await loadChapter(chapter.id, readOffset(), true)
      }
    } catch (error) {
      if (scope.signal.aborted) return
      const status = (error as { response?: { status?: number } } | null)?.response?.status
      if (status === 401 || status === 403 || status === 404) {
        stopPolling()
        chapterScope?.abort()
        update({ catalog: null, content: null, chapterId: '', chapterError: '', loadingChapter: false, catalogError: '没有权限访问该技能书' })
      } else if (!silent) update({ catalogError: 'Skill 目录读取失败' })
    } finally {
      if (!silent) update({ loadingCatalog: false })
    }
  }

  function refresh(silent = false) {
    if (catalogRequest || scope.signal.aborted) return catalogRequest
    catalogRequest = refreshCatalog(silent).finally(() => { catalogRequest = null })
    return catalogRequest
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    refresh,
    retryChapter() { return loadChapter(snapshot.chapterId) },
    select(id: string) { return loadChapter(id) },
    persist,
    setActive(value: boolean) {
      if (value === active || scope.signal.aborted) return
      active = value
      clearInterval(refreshTimer)
      if (active) {
        refreshTimer = setInterval(() => { void refresh(true) }, catalogInterval)
        pollTranslation()
      } else stopPolling()
    },
    dispose() {
      scope.abort()
      chapterScope?.abort()
      clearInterval(refreshTimer)
      stopPolling()
      listeners.clear()
    },
  }
}
