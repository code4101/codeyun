<script setup lang="ts">
import { EditPen } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, defineAsyncComponent, nextTick, onMounted, ref, watch } from 'vue'
import MarkdownRenderer from '@/research/components/markdown/MarkdownRenderer.vue'
import 'x-markdown-vue/style'

import { errorMessage, http } from '@/research/api/http'
import DocLibraryLayout from './DocLibraryLayout.vue'
import DownloadMd from './DownloadMd.vue'
import NotesTree from './NotesTree.vue'
import OutlineTree from './OutlineTree.vue'
import { useHeadingOutline } from './useHeadingOutline'
import { useNoteDraft } from './useNoteDraft'

/** 思考笔记：一个笔记空间的 Markdown 文章（后端 /paper-research/notes/<space>），左侧树形目录（文件夹可多层），中间正文，右侧目录大纲。
 * 管理员可在页面上新建、编辑（所见即所得，自动保存）、删除文章，管理文件夹，拖动移动文章和文件夹；anchor 为标题文字时打开后跳到该处。离线版只读、不带编辑器。 */
export interface NoteArticle { slug: string; group: string; title: string; markdown: string; updated_at: number }

const props = defineProps<{ space: string; slug: string; anchor?: string; hrefOf?: (slug: string) => string }>()
const emit = defineEmits<{ open: [slug: string] }>()
const NoteEditor = import.meta.env.MODE === 'offline' ? null : defineAsyncComponent(() => import('@/components/PlateEditor.vue'))

const articles = ref<NoteArticle[]>([])
const folders = ref<string[]>([])
const canEdit = ref(false)
const loading = ref(true)
const loadError = ref('')
const api = computed(() => `/paper-research/notes/${props.space}`)
async function refresh() {
  const { data } = await http.get<{ articles: NoteArticle[]; folders?: string[]; can_edit: boolean }>(api.value)
  articles.value = data.articles
  folders.value = data.folders ?? []
  canEdit.value = data.can_edit && !!NoteEditor
}
async function load() {
  loading.value = true
  loadError.value = ''
  try {
    await refresh()
  } catch (error) {
    loadError.value = errorMessage(error)
  } finally {
    loading.value = false
  }
}
onMounted(load)

const current = computed(() => articles.value.find(a => a.slug === props.slug) ?? (creating.value ? undefined : articles.value[0]))

async function openArticle(slug: string) {
  if (slug === current.value?.slug && !creating.value) return
  if (await flush()) {
    stop()
    emit('open', slug)
  }
}

// 编辑：草稿与自动保存见 useNoteDraft；保存时带上读到的 updated_at，防止覆盖别处（另一个标签页或直接改文件）的修改
const group = ref('')
let baseUpdatedAt: number | undefined
const note = (slug: string) => `${api.value}/${slug.split('/').map(encodeURIComponent).join('/')}`
const { editing, draft, saveError, creating, status, begin, stop, save, flush } = useNoteDraft({
  persist: async (slug, markdown) => {
    const { data } = slug
      ? await http.put<NoteArticle>(note(slug), { markdown, base_updated_at: baseUpdatedAt })
      : await http.post<NoteArticle>(api.value, { markdown, group: group.value })
    baseUpdatedAt = data.updated_at
    await refresh()
    // 新文章首次保存后才有自己的地址
    if (!slug) emit('open', data.slug)
    return data.slug
  },
})

function startEdit() {
  const a = current.value
  if (!a) return
  baseUpdatedAt = a.updated_at
  begin(a.slug, a.markdown)
}
async function startCreate(folder: string) {
  if (!(await flush())) return
  group.value = folder
  begin(null, '')
}
// 浏览器前进后退换了文章：先存完当前编辑
watch(() => props.slug, slug => {
  if (editing.value?.slug && editing.value.slug !== slug) void flush().then(ok => ok && stop())
})
async function finishEdit() {
  if (await flush()) stop()
}
async function removeArticle(slug: string) {
  const a = articles.value.find(x => x.slug === slug)
  if (!a) return
  try {
    await ElMessageBox.confirm(`确定删除「${a.title}」吗？`, '删除文章', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch {
    return
  }
  try {
    if (editing.value?.slug === slug) stop()
    await http.delete(note(slug))
    ElMessage.success('已删除')
    await refresh()
    if (slug === current.value?.slug || !articles.value.some(x => x.slug === props.slug)) {
      if (articles.value[0]) emit('open', articles.value[0].slug)
    }
  } catch (error) {
    ElMessage.error(`删除失败：${errorMessage(error)}`)
  }
}

// 文件夹：建、改名、删（只删空的）；移动文章或文件夹到另一个文件夹。路径变了的当前文章跟着换地址
const join = (folder: string, name: string) => folder ? `${folder}/${name}` : name
const nameOf = (path: string) => path.slice(path.lastIndexOf('/') + 1)
const within = (slug: string | null | undefined, path: string) => !!slug && (slug === path || slug.startsWith(`${path}/`))
async function askName(title: string, value = '') {
  try {
    const { value: name } = await ElMessageBox.prompt('', title, {
      inputValue: value, confirmButtonText: '确定', cancelButtonText: '取消',
      inputValidator: v => !!v.trim() && !/[\\/:*?"<>|#%]/.test(v) && !v.trim().startsWith('.') || '不能为空、不能以 . 开头，不能含 / \\ : * ? " < > | # %',
    })
    return name.trim()
  } catch {
    return null
  }
}
async function createFolder(parent: string) {
  const name = await askName(parent ? `在「${parent}」下新建文件夹` : '新建文件夹')
  if (!name) return
  try {
    folders.value = (await http.post<{ folders: string[] }>(`${api.value}/folders`, { path: join(parent, name) })).data.folders
  } catch (error) {
    ElMessage.error(`新建失败：${errorMessage(error)}`)
  }
}
async function deleteFolder(path: string) {
  try {
    await ElMessageBox.confirm(`确定删除文件夹「${path}」吗？`, '删除文件夹', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
    folders.value = (await http.delete<{ folders: string[] }>(`${api.value}/folders`, { params: { path } })).data.folders
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error(`删除失败：${errorMessage(error)}`)
  }
}
async function relocate(kind: 'article' | 'folder', source: string, target: string) {
  if (target === source) return
  // 正在编辑的文章要搬走：先存完、退出编辑
  if (within(editing.value?.slug, source)) {
    if (!(await flush())) return
    stop()
  }
  try {
    const shown = current.value?.slug
    await http.post(`${api.value}/move`, { kind, source, target })
    await refresh()
    if (shown && within(shown, source)) emit('open', target + shown.slice(source.length))
  } catch (error) {
    ElMessage.error(`移动失败：${errorMessage(error)}`)
    await refresh()
  }
}
const move = (kind: 'article' | 'folder', source: string, folder: string) => relocate(kind, source, join(folder, nameOf(source)))
async function renameFolder(path: string) {
  const name = await askName('文件夹改名', nameOf(path))
  if (name) await relocate('folder', path, join(path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '', name))
}

// 下载编辑中的草稿时用第一个标题作文件名
const draftTitle = computed(() => draft.value.match(/^#{1,6}\s+(.+)$/m)?.[1]?.trim() || current.value?.title || '笔记')

const docEl = ref<HTMLElement>()
const editorRoot = ref<HTMLElement>()
watch(() => editing.value?.session, () => { editorRoot.value = undefined }, { flush: 'sync' })
const outlineRoot = computed(() => editing.value ? editorRoot.value : docEl.value)
const { outline, activeId, jump, jumpToTitle } = useHeadingOutline(outlineRoot, { selector: 'h2, h3' })
watch(() => current.value?.slug, () => void nextTick(() => docEl.value?.scrollIntoView({ block: 'start' })))
watch([() => props.anchor, loading], ([anchor]) => { if (anchor && !loading.value) void nextTick(() => jumpToTitle(anchor)) }, { immediate: true })
</script>

<template>
  <div v-if="loading" class="status" role="status">正在加载笔记…</div>
  <div v-else-if="loadError" class="status" role="status">加载失败：{{ loadError }} <el-button size="small" @click="load()">重试</el-button></div>
  <DocLibraryLayout v-else :has-outline="!!outline.length">
    <template #list>
      <NotesTree
        :articles="articles" :folders="folders" :active-slug="creating ? '' : current?.slug ?? ''" :can-edit="canEdit" :href-of="hrefOf"
        @select="openArticle" @create-article="startCreate" @create-folder="createFolder" @rename-folder="renameFolder"
        @delete-folder="deleteFolder" @delete-article="removeArticle" @move="move"
      />
    </template>
    <div class="reader">
      <div v-if="canEdit && editing" class="toolbar">
        <span class="state" :class="{ error: saveError }">{{ status || '开始写吧，第一行就是标题' }}</span>
        <el-select
          v-if="creating" v-model="group" size="small" filterable clearable placeholder="根目录" class="group"
          aria-label="放在哪个文件夹"
        >
          <el-option v-for="f in folders" :key="f" :label="f" :value="f" />
        </el-select>
        <DownloadMd v-if="draft.trim()" :markdown="draft" :title="draftTitle" />
        <el-button v-if="editing.slug" size="small" text type="danger" @click="removeArticle(editing.slug)">删除</el-button>
        <el-button size="small" type="primary" plain @click="finishEdit">完成</el-button>
      </div>
      <div v-else-if="current" class="doc-actions">
        <DownloadMd :markdown="current.markdown" :title="current.title" />
        <button v-if="canEdit" type="button" class="edit-entry" title="编辑这篇文章" @click="startEdit">
          <el-icon><EditPen /></el-icon>编辑
        </button>
      </div>
      <div ref="docEl" :key="editing ? `edit-${editing.session}` : current?.slug" class="md" :class="{ editing }">
        <component
          :is="NoteEditor" v-if="editing && NoteEditor" ref="noteEditor" v-model="draft" markdown auto-focus
          @save="save" @ready="editorRoot = $event"
        />
        <MarkdownRenderer v-else-if="current" :markdown="current.markdown" allow-html sanitize />
      </div>
    </div>
    <template #outline><OutlineTree :items="outline" :active-id="activeId" @select="jump" /></template>
  </DocLibraryLayout>
</template>

<style scoped>
.status { padding: 20px; font-size: 14px; color: #26384d; }
.reader { position: relative; min-width: 0; }
.toolbar { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-bottom: 8px; padding: 8px 0; background: #fff; border-bottom: 1px solid #eef1f5; }
.doc-actions { position: absolute; top: 6px; right: 0; z-index: 1; display: flex; gap: 2px; }
.edit-entry {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 4px 8px; border: 0; border-radius: 4px; background: transparent; color: #8a97a8; font-size: 13px; cursor: pointer;
  transition: color .15s, background-color .15s;
}
.edit-entry:hover { color: var(--el-color-primary, #409eff); background: #f0f5ff; }
.doc-actions + .md :deep(h1) { padding-right: 168px; }
.toolbar .state { margin-right: auto; font-size: 12px; color: #708196; }
.toolbar .state.error { color: #d03050; }
.toolbar .group { width: 180px; }
.md { line-height: 1.75; overflow-x: auto; scroll-margin-top: 16px; }
.md.editing { background: #fff; border: 1px solid #e3e9f0; border-radius: 6px; }
.md :deep(h1) { margin: 6px 0 12px; font-size: 24px; font-weight: 500; }
.md.editing :deep(.plate-body-editor) { height: min(72vh, 900px); }
.md :deep(h2), .md :deep(h3) { scroll-margin-top: 48px; }
.md:not(.editing) :deep(table) { border-collapse: collapse; margin: 10px 0; font-size: 13px; }
.md:not(.editing) :deep(th), .md:not(.editing) :deep(td) { padding: 6px 10px; border: 1px solid #e5e5e5; vertical-align: top; }
.md:not(.editing) :deep(th) { background: #fafafa; }
.md:not(.editing) :deep(th:first-child), .md:not(.editing) :deep(td:first-child) { min-width: 6em; }
</style>
