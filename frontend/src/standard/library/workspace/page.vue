<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api from '@/api'
import ReaderWorkspace from '../library/ReaderWorkspace.vue'
import { useReaderWorkspace } from '../library/useReaderWorkspace'
import { readerChapterTarget, readerLocation, readerTarget } from '../library/bookReaderRoute'
import { readerTabKey, type ReaderTab } from '../library/readerWorkspaceState'
const route = useRoute()
const router = useRouter()
const workspace = useReaderWorkspace()
const props = defineProps<{ library?: boolean }>()
if (props.library) workspace.enterLibrary()
const routeError = ref('')
let navigation = 0
let applyingRoute = false
function syncAddress() {
  if (applyingRoute || routeError.value || !workspace.ready) return
  const tab = workspace.state.tabs.find(tab => readerTabKey(tab) === workspace.state.active)
  if (!workspace.shelfActive && tab && tab.kind !== 'pdf' && !tab.publicId) return
  const chapter = readerChapterTarget(route.query, tab?.publicId)
  // 章节定位属于当前书；切换标签时不能把另一册的定位参数带过来。
  const sameBook = readerTarget(route.query) === (tab?.publicId ?? (tab?.kind === 'pdf' ? Number(tab.id) : undefined))
  const location = workspace.shelfActive ? { name: 'ReaderWorkspace', query: { view: 'bookshelf' } } : readerLocation(tab, {
    ...(chapter ? { chapter } : {}),
    ...(sameBook ? { reading: route.query.reading, entry: route.query.entry } : {}),
  })
  const target = { ...location, name: props.library ? 'PdfDocumentLibrary' : location.name,
    query: { ...location.query, ui: props.library && route.query.reading === 'structured' && route.query.ui === '0' ? '2' : route.query.ui }, hash: route.hash }
  if (router.resolve(target).fullPath !== route.fullPath) void router.replace(target)
}
async function applyRoute() {
  const version = ++navigation
  applyingRoute = true
  routeError.value = ''
  try {
    const id = readerTarget(route.query)
    if (route.query.id !== undefined && !id) throw new Error('invalid resource id')
    if (route.query.view === 'bookshelf' && !id) {
      await workspace.initialize()
      if (version !== navigation) return
      workspace.openShelf()
    } else if (id) {
      const tab = (await api.get<ReaderTab>(`/reader-workspace/resources/${id}`)).data
      if (version !== navigation) return
      const size = Number(route.query.pageSize)
      tab.bookshelfId = typeof route.query.bookshelf === 'string' ? route.query.bookshelf : ''
      tab.readingMode = route.query.mode === 'paginated' ? 'paginated' : 'scroll'
      tab.pageSize = Number.isInteger(size) && size >= 200 && size <= 20000 ? size : 1600
      if (workspace.shelfActive || !workspace.ready || workspace.state.active !== readerTabKey(tab)) await workspace.open(tab)
    } else await workspace.initialize()
  } catch {
    if (version === navigation) routeError.value = '无法打开这本书，请检查编号和访问权限。'
    return
  } finally { if (version === navigation) applyingRoute = false }
  if (version === navigation) syncAddress()
}
// 正文条目切换只改变 entry；无需重新解析书籍或重建工作区。
watch([() => route.query.id, () => route.query.view, () => route.query.bookshelf, () => route.query.mode, () => route.query.pageSize], applyRoute, { immediate: true })
watch(() => [workspace.shelfActive, workspace.state.active, workspace.state.tabs.find(tab => readerTabKey(tab) === workspace.state.active)?.publicId], syncAddress)
</script>
<template>
  <div v-if="routeError" role="alert">{{ routeError }} <button @click="applyRoute">重试</button></div>
  <ReaderWorkspace standalone />
</template>
