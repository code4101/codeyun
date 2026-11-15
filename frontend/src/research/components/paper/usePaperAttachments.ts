import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { http, errorMessage } from '@/research/api/http'
import { knowledgeChanged, PAPER_KNOWLEDGE_CHANGED, type FaqDraft, type FaqEntry } from './paperFaq'

/** 正文讲解和 FAQ 引用同一条目，写入统一走服务端事务接口。 */
export function usePaperAttachments(paper: () => string) {
  const items = ref<FaqEntry[]>([]), editable = ref(false), busy = ref(false), error = ref('')
  const undo = ref<{ entry: FaqEntry; block: string } | null>(null)
  const endpoint = () => `/paper-research/papers/${encodeURIComponent(paper())}`
  let revision = 0
  async function load() {
    const n = ++revision
    try {
      const { data } = await http.get<{ items: FaqEntry[]; editable: boolean }>(`${endpoint()}/faq`)
      if (n !== revision) return
      items.value = data.items; editable.value = data.editable; error.value = ''
    } catch (e) { if (n === revision) error.value = errorMessage(e) }
  }
  const byBlock = computed(() => {
    const map = new Map<string, FaqEntry[]>()
    for (const item of items.value) for (const anchor of item.anchors ?? []) {
      const rows = map.get(anchor.block) ?? []; rows.push(item); map.set(anchor.block, rows)
    }
    return map
  })
  function replace(entry: FaqEntry) {
    items.value = [entry, ...items.value.filter(item => item.id !== entry.id)]
  }
  async function attach(draft: FaqDraft, block: string): Promise<boolean> {
    if (busy.value) return false
    const key = paper(), base = endpoint()
    busy.value = true; error.value = ''
    const exists = items.value.some(item => item.source.message_id && item.source.message_id === draft.source.message_id
      && item.source.session === draft.source.session && item.source.ai === draft.source.ai && item.anchors?.some(a => a.block === block))
    try {
      const { data } = await http.post<FaqEntry>(`${base}/attachments`, { entry: { ...draft, in_faq: false, anchors: [] }, block })
      if (paper() !== key) return false
      replace(data); undo.value = exists ? null : { entry: data, block }; knowledgeChanged(key)
      return true
    } catch (e) { if (paper() === key) error.value = errorMessage(e); return false }
    finally { busy.value = false }
  }
  async function detach(item: FaqEntry, block: string) {
    if (busy.value) return
    const key = paper(), base = endpoint()
    busy.value = true; error.value = ''
    try {
      const { data } = await http.delete<FaqEntry | Record<string, never>>(`${base}/attachments/${encodeURIComponent(item.id)}/${encodeURIComponent(block)}`, { params: { base_version: item.version } })
      if (paper() !== key) return
      items.value = items.value.filter(row => row.id !== item.id)
      if (data.id) replace(data as FaqEntry)
      undo.value = null; knowledgeChanged(key)
    } catch (e) { if (paper() === key) error.value = errorMessage(e) }
    finally { busy.value = false }
  }
  async function save(item: FaqEntry, change: Partial<FaqDraft>) {
    if (busy.value) return
    const key = paper(), base = endpoint()
    busy.value = true; error.value = ''
    try {
      const { data } = await http.put<FaqEntry>(`${base}/faq/${item.id}`, { ...item, ...change, base_version: item.version })
      if (paper() !== key) return
      replace(data); undo.value = null; knowledgeChanged(key)
    } catch (e) { if (paper() === key) error.value = errorMessage(e) }
    finally { busy.value = false }
  }
  function changed(event: Event) {
    if ((event as CustomEvent).detail === paper() && !busy.value) { undo.value = null; void load() }
  }
  watch(paper, () => { revision++; items.value = []; undo.value = null; void load() }, { immediate: true })
  onMounted(() => window.addEventListener(PAPER_KNOWLEDGE_CHANGED, changed))
  onBeforeUnmount(() => { revision++; window.removeEventListener(PAPER_KNOWLEDGE_CHANGED, changed) })
  return { byBlock, editable, busy, error, undo, attach, detach, save }
}
