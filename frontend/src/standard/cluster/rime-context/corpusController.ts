import { errorMessage } from '@/api/httpErrors'
import {
  deleteRimeContextArticle, fetchRimeContextArticleContent, fetchRimeContextArticles, importRimeContextArticle,
  saveRimeContextArticleContent, updateRimeContextArticle,
  type RimeContextArticle, type RimeContextArticleContentResponse, type RimeContextArticleImportPayload,
  type RimeContextArticlesResponse,
} from '@/api/rimeContextPrediction'
import type { AccountSession } from '@/features/account/accountSession'

export type ArticleSourceType = 'imported_article' | 'lexicon' | 'negative_lexicon'

export function articleKind(source: string) {
  if (source === 'negative_lexicon' || source === 'negative_terms') return '负向短语'
  if (source === 'lexicon' || source === 'manual_english_terms') return '自定义短语'
  if (source === 'device_history' || source === 'input_history') return '输入历史'
  return '文章'
}

export const isReadonlyArticle = (article: RimeContextArticle) => Boolean(article.readonly || article.source_type === 'input_history')

const PAGE_SIZE = 2000
const LAST_PAGE = 2_147_483_647

interface Draft {
  articleId: string
  page: number
  pageSize: number
  content: string
}

interface CorpusState {
  listing: RimeContextArticlesResponse | null
  articleId: string
  page: number
  content: RimeContextArticleContentResponse | null
  text: string
  readError: string
  operation: string
  saveStatus: 'idle' | 'dirty' | 'saving' | 'saved' | 'error'
  saveError: string
  feedback: { error?: boolean; message: string } | null
}

export function createCorpusController(account: AccountSession, entryId: string) {
  const lifetime = new AbortController()
  const { signal } = lifetime
  const accountGeneration = account.getGeneration()
  const unsubscribe = account.subscribe(() => {
    if (account.getGeneration() !== accountGeneration) lifetime.abort()
  })
  const listeners = new Set<() => void>()
  let pending: Draft | null = null
  let saving: Promise<boolean> | null = null
  let timer: number | undefined
  let state: CorpusState = {
    listing: null, articleId: '', page: 1, content: null, text: '', readError: '', operation: '',
    saveStatus: 'idle', saveError: '', feedback: null,
  }

  function update(changes: Partial<CorpusState>) {
    if (signal.aborted) return
    state = { ...state, ...changes }
    listeners.forEach(listener => listener())
  }

  function resetSelection() {
    update({ articleId: '', content: null, text: '', page: 1, readError: '', saveStatus: 'idle', saveError: '' })
  }

  async function drainDraft(): Promise<boolean> {
    while (pending && !signal.aborted) {
      const draft = pending
      pending = null
      update({ saveStatus: 'saving', saveError: '' })
      try {
        const content = await saveRimeContextArticleContent(entryId, draft.articleId, {
          content: draft.content, page: draft.page, page_size: draft.pageSize,
        }, signal)
        if (content.article && state.listing) {
          const article = content.article
          update({ listing: { ...state.listing, articles: state.listing.articles.map(item => item.id === article.id ? article : item) } })
        }
        if (!pending) update({ content, page: content.pagination?.page ?? draft.page, text: content.content, saveStatus: 'saved' })
      } catch (error) {
        if (signal.aborted) return false
        if (pending) continue
        pending = draft
        update({ saveStatus: 'error', saveError: errorMessage(error) })
        return false
      }
    }
    return !signal.aborted
  }

  function flush(): Promise<boolean> {
    window.clearTimeout(timer)
    timer = undefined
    if (!saving && pending && !signal.aborted) {
      saving = drainDraft().finally(() => { saving = null })
    }
    return saving ?? Promise.resolve(!signal.aborted)
  }

  function editText(text: string) {
    const article = state.listing?.articles.find(item => item.id === state.articleId)
    if (signal.aborted || state.operation || !article || isReadonlyArticle(article) || !state.content?.available) return
    pending = { articleId: article.id, page: state.page, pageSize: state.content.pagination?.page_size ?? PAGE_SIZE, content: text }
    update({ text, saveStatus: 'dirty', saveError: '' })
    window.clearTimeout(timer)
    timer = window.setTimeout(() => { void flush() }, 900)
  }

  async function readArticle(articleId: string, page: number) {
    update({ articleId, page, content: null, text: '', readError: '', saveStatus: 'idle', saveError: '' })
    try {
      const content = await fetchRimeContextArticleContent(entryId, articleId, { page, page_size: PAGE_SIZE }, signal)
      update({ content, text: content.content, page: content.pagination?.page ?? page })
    } catch (error) {
      update({ readError: errorMessage(error) || '读取语料内容失败。' })
    }
  }

  async function run(operation: string, task: () => Promise<void>, failure: string) {
    if (signal.aborted || state.operation) return false
    update({ operation, feedback: null })
    try {
      if (!await flush() || signal.aborted) return false
      await task()
      return !signal.aborted
    } catch (error) {
      update({ feedback: { error: true, message: errorMessage(error) || failure } })
      return false
    } finally {
      update({ operation: '' })
    }
  }

  function refresh() {
    return run('list', async () => {
      const listing = await fetchRimeContextArticles(entryId, signal)
      update({ listing })
      if (signal.aborted || !state.articleId) return
      if (listing.articles.some(article => article.id === state.articleId)) await readArticle(state.articleId, state.page)
      else resetSelection()
    }, '读取语料库失败。')
  }

  function select(articleId: string) {
    if (state.articleId === articleId && state.content) return
    return run('content', () => readArticle(articleId, LAST_PAGE), '读取语料内容失败。')
  }

  function importArticle(payload: RimeContextArticleImportPayload) {
    return run('import', async () => {
      const listing = await importRimeContextArticle(entryId, payload, signal)
      update({ listing, feedback: { message: payload.source_type === 'imported_article' ? '语料已导入' : `${articleKind(payload.source_type || '')}已导入` } })
      if (!signal.aborted && state.articleId && listing.articles.some(article => article.id === state.articleId)) {
        await readArticle(state.articleId, state.page)
      }
    }, '导入语料失败')
  }

  function createNegative() {
    const negative = state.listing?.articles.find(article => article.source_type === 'negative_lexicon' || article.source_type === 'negative_terms')
    if (negative) return select(negative.id)
    return run('negative', async () => {
      const listing = await importRimeContextArticle(entryId, {
        title: '负向短语', content: '\n', enabled: true, source_type: 'negative_lexicon', weight_multiplier: 8,
      }, signal)
      update({ listing })
      const created = listing.articles.find(article => article.source_type === 'negative_lexicon')
      if (created && !signal.aborted) await readArticle(created.id, LAST_PAGE)
    }, '新建负向短语失败')
  }

  function toggle(article: RimeContextArticle, enabled: boolean) {
    if (isReadonlyArticle(article)) return
    return run(article.id, async () => {
      update({ listing: await updateRimeContextArticle(entryId, article.id, { enabled }, signal) })
    }, '更新文章状态失败')
  }

  function remove(article: RimeContextArticle) {
    if (isReadonlyArticle(article)) return
    return run(article.id, async () => {
      const listing = await deleteRimeContextArticle(entryId, article.id, signal)
      update({ listing, feedback: { message: `${articleKind(article.source_type)}已删除` } })
      if (state.articleId === article.id) resetSelection()
    }, '删除文章失败')
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    refresh, select, editText, flush, importArticle, createNegative, toggle, remove,
    changePage(page: number) {
      return run('content', () => readArticle(state.articleId, Math.max(1, page)), '读取语料内容失败。')
    },
    dispose() {
      lifetime.abort()
      unsubscribe()
      window.clearTimeout(timer)
      listeners.clear()
    },
  }
}
