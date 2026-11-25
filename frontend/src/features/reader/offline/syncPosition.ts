import { offlineOwner, type OfflineBook } from './store'

export async function syncOfflinePosition(book: OfflineBook, section: number, offset: number, signal: AbortSignal) {
  const current = book.sections[section]
  const token = localStorage.getItem('token')
  if (book.owner === 'anonymous' || book.owner !== offlineOwner() || !token || !current) throw new Error('请联网登录后再同步')
  const auth = { Authorization: `Bearer ${token}` }
  let path: string, payload: Record<string, unknown>
  if (book.kind === 'pdf') {
    path = `/api/pdf-documents/${book.id}/my-state`
    const detail = await fetch(`/api/pdf-documents/${book.id}`, { headers: auth, signal })
    if (!detail.ok) throw new Error(detail.status === 401 ? '请联网登录后再同步' : '无法读取服务器进度，请稍后重试')
    const remote = (await detail.json()).my_state
    // A position update preserves the online reader's layout preferences.
    payload = { zoom: 'page-width', sidebar_open: true, state_json: {}, ...remote, current_page: section + 1 }
  } else if (book.kind === 'ebook') {
    path = `/api/linux-do-books/${encodeURIComponent(book.id)}/reading-state`
    payload = { chapter_id: current.id, character_offset: offset, chapter_revision: book.revision,
      current_page: section + 1, page_count: book.sectionCount }
  } else {
    path = '/api/skill-books/local/my-state'
    payload = { chapter_id: current.id.replace(/:zh-CN$/, ''), character_offset: offset, chapter_revision: current.revision ?? '' }
  }
  if (book.owner !== offlineOwner()) throw new Error('账号已切换，请重新同步')
  const response = await fetch(path, {
    method: 'PUT', headers: { ...auth, 'Content-Type': 'application/json' }, body: JSON.stringify(payload), signal,
  })
  if (!response.ok) throw new Error(response.status === 401 ? '请联网登录后再同步' : '同步失败，请稍后重试')
}
