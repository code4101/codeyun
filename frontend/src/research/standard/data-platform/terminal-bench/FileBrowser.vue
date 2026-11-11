<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import MarkdownRenderer from '@/research/components/markdown/MarkdownRenderer.vue'
import 'x-markdown-vue/style'

import { errorMessage, http } from '@/research/api/http'
import DirSummary from '@/research/components/filetree/DirSummary.vue'
import DirTree from '@/research/components/filetree/DirTree.vue'
import IcicleTree from '@/research/components/filetree/IcicleTree.vue'
import { setTreeView, TREE_VIEWS, useTreeView } from '@/research/components/filetree/viewMode'
import { safeHref } from '../ai-data-platforms/scoring'

/** 任务文件浏览：左侧默认常规目录树，可切换成冰柱图（components/filetree，选择按浏览器记住），右侧预览——文本直接显示，图片与 PDF 内嵌，其余提供下载；选中目录时显示目录简介。 */
const props = defineProps<{
  slug: string
  /** [相对路径, 字节数] */
  tree: [string, number][]
  /** 随快照内嵌的主要文本文件，未下载全部文件时用于预览。 */
  embedded: Record<string, string>
  /** 服务器是否已下载全部任务文件。 */
  local: boolean
  /** GitHub 上该任务目录的地址，未下载时据此链到原文件；为空时不显示链接。 */
  githubBase?: string
  /** 逐文件的用途说明，显示在预览栏。 */
  notes?: Record<string, string>
  en: boolean
  /** 打开时选中的文件。 */
  initial?: string
  /** 文件接口前缀（后接相对路径），默认 terminal-bench 任务文件。 */
  apiBase?: string
  /** .md 文件渲染成排版后的文档（可切回源码）。 */
  markdown?: boolean
  /** 按路径给文件指定颜色（如按类别），未给的按文件种类配色。 */
  colors?: Record<string, string>
  /** 目录说明，按目录路径（不带末尾斜杠）。 */
  dirNotes?: Record<string, string>
  /** 冰柱图上金边强调的路径及其含义。 */
  highlight?: Set<string>
  highlightLabel?: string
  /** 不在磁盘上的条目（如把 .git 收成一格）：路径 → 预览栏显示的说明文字，不读文件接口。 */
  virtual?: Record<string, string>
}>()

const view = useTreeView()
const T = (zh: string, en: string) => props.en ? en : zh
const size = (n: number) => n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 ** 2).toFixed(1)} MB`

const entries = computed(() => props.tree.map(([path, bytes]) => ({ path, bytes, color: props.colors?.[path] })))

const DEFAULT = ['instruction.md', 'task.toml', 'environment/Dockerfile']
const selected = ref('')
watch(() => props.slug, () => {
  selected.value = [props.initial ?? '', ...DEFAULT].find(p => props.tree.some(([x]) => x === p)) ?? props.tree[0]?.[0] ?? ''
}, { immediate: true })
const isFile = computed(() => props.tree.some(([p]) => p === selected.value))
const isDir = computed(() => !isFile.value && props.tree.some(([p]) => p.startsWith(selected.value + '/')))
const select = (path: string) => { selected.value = path }
const isMarkdown = computed(() => !!props.markdown && /\.md$/i.test(selected.value))
// 开头的 YAML frontmatter（如 SKILL.md）单独按源码显示，不交给 markdown 渲染
const frontmatter = computed(() => preview.value.kind === 'text' ? /^---\n([\s\S]*?)\n---\n?/.exec(preview.value.text) : null)
const showSource = ref(false)
const selectedSize = computed(() => props.tree.find(([p]) => p === selected.value)?.[1] ?? 0)
const githubUrl = computed(() => `${props.githubBase}/${selected.value.split('/').map(encodeURIComponent).join('/')}`)

const IMAGE = /\.(png|jpe?g|gif|svg|webp|bmp)$/i
const PDF = /\.pdf$/i
const BINARY = /\.(zip|gz|tgz|zst|xz|bz2|tar|whl|so|bin|qcow2|img|iso|xlsx?|docx?|pptx?|parquet|npy|npz|pt|pth|safetensors|onnx|h5|db|sqlite|mp3|wav|flac|mp4|ttf|otf|woff2?|jar|class|exe|dll|o|a|pkl)$/i
const MAX_TEXT = 2 * 1024 * 1024
// 超过 MAX_TEXT 的文本（如完整轨迹 jsonl）仍读进来，只显示开头一段
const MAX_FETCH = 20 * 1024 * 1024
const HEAD = 256 * 1024

type Preview = { kind: 'text'; text: string; cut?: boolean } | { kind: 'image' | 'pdf'; url: string } | { kind: 'binary' } | { kind: 'remote' } | { kind: 'loading' } | { kind: 'error'; message: string }
const preview = ref<Preview>({ kind: 'loading' })
let objectUrl = ''
const release = () => { if (objectUrl) URL.revokeObjectURL(objectUrl); objectUrl = '' }
onBeforeUnmount(release)

const fileApi = (path: string) => `${props.apiBase ?? `/paper-research/terminal-bench/tasks/${encodeURIComponent(props.slug)}/files`}/${path.split('/').map(encodeURIComponent).join('/')}`
const fetchBlob = (path: string) => http.get<Blob>(fileApi(path), { responseType: 'blob', timeout: 300_000 }).then(r => r.data)

watch([selected, () => props.local], async ([path]) => {
  release()
  if (!path || !isFile.value) return
  if (props.virtual?.[path] != null) { preview.value = { kind: 'text', text: props.virtual[path]! }; return }
  // 未下载时用快照内嵌的主要文本（超长的已截断）；已下载则一律读完整文件。
  if (!props.local) {
    preview.value = props.embedded[path] != null ? { kind: 'text', text: props.embedded[path]! } : { kind: 'remote' }
    return
  }
  const bytes = selectedSize.value
  if (BINARY.test(path) || (!IMAGE.test(path) && !PDF.test(path) && bytes > MAX_FETCH)) { preview.value = { kind: 'binary' }; return }
  preview.value = { kind: 'loading' }
  try {
    const blob = await fetchBlob(path)
    if (selected.value !== path) return
    if (IMAGE.test(path) || PDF.test(path)) {
      objectUrl = URL.createObjectURL(PDF.test(path) ? new Blob([blob], { type: 'application/pdf' }) : blob)
      preview.value = { kind: PDF.test(path) ? 'pdf' : 'image', url: objectUrl }
      return
    }
    const text = await blob.text()
    // 含 NUL 的视为二进制。
    if (text.slice(0, 8000).includes('\u0000')) preview.value = { kind: 'binary' }
    else preview.value = bytes > MAX_TEXT ? { kind: 'text', text: text.slice(0, HEAD), cut: true } : { kind: 'text', text }
  } catch (error) {
    preview.value = { kind: 'error', message: errorMessage(error) }
  }
}, { immediate: true })

const downloading = ref(false)
async function download() {
  downloading.value = true
  try {
    const url = URL.createObjectURL(await fetchBlob(selected.value))
    const a = Object.assign(document.createElement('a'), { href: url, download: selected.value.split('/').pop() })
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  } catch (error) {
    preview.value = { kind: 'error', message: errorMessage(error) }
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <div class="browser">
    <div class="tree">
      <div class="views" role="group" aria-label="文件结构显示方式">
        <button v-for="v in TREE_VIEWS" :key="v.id" type="button" :aria-pressed="view === v.id" :class="{ on: view === v.id }" @click="setTreeView(v.id)">{{ v.label }}</button>
      </div>
      <DirTree v-if="view === 'tree'" :files="entries" :selected="selected" :highlight="highlight" :notes="{ ...notes, ...dirNotes }" @select="select" />
      <IcicleTree v-else :files="entries" :selected="selected" :highlight="highlight" :highlight-label="highlightLabel" :notes="{ ...notes, ...dirNotes }" @select="select" />
    </div>
    <div class="pane">
      <template v-if="isDir">
        <div class="bar"><code>{{ selected }}/</code></div>
        <DirSummary :files="entries" :path="selected" :note="dirNotes?.[selected]" :notes="{ ...notes, ...dirNotes }" @select="select" />
      </template>
      <template v-else>
      <div class="bar">
        <code>{{ selected }}</code>
        <span class="muted">{{ size(selectedSize) }}</span>
        <span v-if="notes?.[selected]" class="note-tag">{{ notes[selected] }}</span>
        <span class="acts">
          <button v-if="isMarkdown && preview.kind === 'text'" type="button" @click="showSource = !showSource">{{ showSource ? T('排版', 'Rendered') : T('源码', 'Source') }}</button>
          <button v-if="local && virtual?.[selected] == null" type="button" :disabled="downloading" @click="download">{{ downloading ? T('下载中…', 'Downloading…') : T('下载', 'Download') }}</button>
          <a v-if="githubBase" :href="safeHref(githubUrl)" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
        </span>
      </div>
      <div v-if="preview.kind === 'text' && isMarkdown && !showSource" class="md">
        <pre v-if="frontmatter" class="front">{{ frontmatter[1] }}</pre>
        <MarkdownRenderer :markdown="frontmatter ? preview.text.slice(frontmatter[0].length) : preview.text" />
      </div>
      <template v-else-if="preview.kind === 'text' && preview.cut">
        <p class="note muted">{{ T(`文件较大，只显示开头 ${HEAD / 1024} KB，完整内容请下载。`, `Large file — showing the first ${HEAD / 1024} KB; download for the rest.`) }}</p>
        <pre class="text">{{ preview.text }}</pre>
      </template>
      <pre v-else-if="preview.kind === 'text'" class="text" :class="{ wrap: /\.(md|txt)$/i.test(selected) || virtual?.[selected] != null }">{{ preview.text }}</pre>
      <img v-else-if="preview.kind === 'image'" :src="preview.url" :alt="selected" class="image">
      <iframe v-else-if="preview.kind === 'pdf'" :src="preview.url" :title="selected" class="pdf" />
      <p v-else-if="preview.kind === 'binary'" class="note">{{ T('二进制或较大的文件，不在页面内预览，可下载查看。', 'Binary or large file — download to inspect.') }}</p>
      <p v-else-if="preview.kind === 'remote'" class="note">{{ T('服务器尚未下载全部任务文件（运行 uv run scripts/fetch_terminal_bench.py --files），可在 GitHub 查看此文件。', 'Task files are not downloaded on this server (run the fetch script with --files). View it on GitHub.') }}</p>
      <p v-else-if="preview.kind === 'error'" class="note">{{ T('加载失败', 'Failed to load') }}：{{ preview.message }}</p>
      <p v-else class="note muted">{{ T('正在加载…', 'Loading…') }}</p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.browser { display: flex; min-height: 420px; }
.tree { flex: none; max-width: 62%; max-height: 820px; padding: 10px 12px; border-right: 1px solid #e5e5e5; overflow: auto; }
.views { display: flex; gap: 2px; margin-bottom: 6px; }
.views button { padding: 1px 8px; border: 0; border-radius: 4px; background: none; color: #8a8a8a; font: inherit; font-size: 12px; cursor: pointer; }
.views button:hover { color: #111; }
.views button.on { background: #f0f0f0; color: #111; }
.pane { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.md .front { margin: 8px 0 0; padding: 6px 8px; background: #fafafa; color: #525252; font: 12px/1.6 var(--mono); white-space: pre-wrap; }
.bar { display: flex; align-items: center; gap: 10px; padding: 8px 14px; border-bottom: 1px solid #e5e5e5; font-size: 12px; }
.bar code { padding: 0; background: none; font: 12px var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.acts { margin-left: auto; display: flex; gap: 10px; align-items: center; flex: none; }
.acts button { padding: 2px 10px; border: 1px solid #e5e5e5; background: #fff; color: #111; font-size: 12px; cursor: pointer; }
.acts a { color: #525252; text-decoration: none; }
.acts a:hover { color: #111; }
.text.wrap { white-space: pre-wrap; word-break: break-word; }
.text { margin: 0; padding: 14px 16px; max-height: 720px; overflow: auto; font: 12px/1.6 var(--mono); white-space: pre; }
.image { max-width: 100%; max-height: 720px; margin: 14px; object-fit: contain; align-self: flex-start; }
.pdf { width: 100%; height: 720px; border: 0; }
.md { padding: 6px 20px 14px; max-height: 720px; overflow: auto; font-size: 13px; line-height: 1.7; }
.md :deep(table) { border-collapse: collapse; margin: 10px 0; font-size: 12.5px; }
.md :deep(th), .md :deep(td) { padding: 5px 9px; border: 1px solid #e5e5e5; vertical-align: top; }
.md :deep(th) { background: #fafafa; }
.md :deep(pre) { overflow-x: auto; }
.note { margin: 0; padding: 16px; color: #525252; font-size: 13px; }
.muted { color: #a3a3a3; }
.note-tag { color: #525252; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 760px) { .browser { flex-direction: column; } .tree { max-width: none; max-height: 420px; border-right: 0; border-bottom: 1px solid #e5e5e5; } }
</style>
