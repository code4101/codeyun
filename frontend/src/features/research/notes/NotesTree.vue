<script setup lang="ts">
import { Plus } from '@element-plus/icons-vue'
import type { Node as ElementTreeNode } from 'element-plus/es/components/tree/src/model/node'
import type { AllowDropType, NodeDropType } from 'element-plus/es/components/tree/src/tree.type'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

/** 笔记的树形目录：文件夹可多层嵌套，文件夹在前、文章在后。文件夹名、文件名可带「1-」这类序号前缀定顺序，文件夹显示时去掉前缀。可编辑时拖动文章或文件夹换位置，
 * 右键文件夹可新建文章、子文件夹、改名、删除（只删空的），右键文章可删除，右键空白处在根目录新建。具体操作由上层执行。 */
export interface TreeArticle { slug: string; group: string; title: string }
interface TreeNode { id: string; label: string; kind: 'folder' | 'article'; path: string; children?: TreeNode[] }

// hrefOf 给出文章地址时标题渲染成真链接：cmd/ctrl/shift 点、中键交给浏览器开新标签，普通点击仍走 select
// foldersEditable 关掉文件夹相关操作与拖动（如资料文档后端没有文件夹）；deletable 按篇决定能否删（默认 canEdit 即可删，如资料文档按 report.can_edit）
const props = withDefaults(defineProps<{
  articles: TreeArticle[]; folders: string[]; activeSlug: string; canEdit: boolean
  hrefOf?: (slug: string) => string; foldersEditable?: boolean; deletable?: (slug: string) => boolean
}>(), { foldersEditable: true })
const emit = defineEmits<{
  select: [slug: string]
  createArticle: [folder: string]
  createFolder: [parent: string]
  renameFolder: [path: string]
  deleteFolder: [path: string]
  deleteArticle: [slug: string]
  move: [kind: 'article' | 'folder', source: string, folder: string]
}>()

const parentOf = (path: string) => path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : ''
const nameOf = (path: string) => path.slice(path.lastIndexOf('/') + 1)
const folderLabel = (path: string) => nameOf(path).replace(/^\d+-(?=.)/, '')

const data = computed<TreeNode[]>(() => {
  const folders = new Set(props.folders)
  for (const a of props.articles) for (let g = a.group; g; g = parentOf(g)) folders.add(g)
  const article = (a: TreeArticle) => ({ id: a.slug, label: a.title, kind: 'article' as const, path: a.slug })
  const isFaq = (a: TreeArticle) => nameOf(a.slug) === 'faq'
  // 答疑（faq）放最前，其次文件夹，再是其他文章
  const build = (parent: string): TreeNode[] => [
    ...props.articles.filter(a => a.group === parent && isFaq(a)).map(article),
    ...[...folders].filter(f => parentOf(f) === parent).sort((a, b) => a.localeCompare(b, 'zh', { numeric: true }))
      .map(f => ({ id: `dir:${f}`, label: folderLabel(f), kind: 'folder' as const, path: f, children: build(f) })),
    ...props.articles.filter(a => a.group === parent && !isFaq(a)).map(article),
  ]
  return build('')
})

// 展开状态跨数据刷新保留：初次全部展开，当前文章所在的文件夹总是展开
const expanded = ref(new Set<string>())
let seeded = false
watch(data, () => {
  if (seeded || !props.folders.length && !props.articles.some(a => a.group)) return
  seeded = true
  const all = new Set<string>()
  const walk = (nodes: TreeNode[]) => nodes.forEach(n => { if (n.kind === 'folder') { all.add(n.id); walk(n.children ?? []) } })
  walk(data.value)
  expanded.value = all
}, { immediate: true })
watch(() => props.activeSlug, slug => {
  const next = new Set(expanded.value)
  for (let g = parentOf(slug); g; g = parentOf(g)) next.add(`dir:${g}`)
  expanded.value = next
}, { immediate: true })
const onExpand = (node: TreeNode) => { expanded.value = new Set(expanded.value).add(node.id) }
const onCollapse = (node: TreeNode) => { const next = new Set(expanded.value); next.delete(node.id); expanded.value = next }

const onClick = (node: TreeNode) => { if (node.kind === 'article') emit('select', node.path) }
const onLinkClick = (e: MouseEvent) => { if (e.metaKey || e.ctrlKey || e.shiftKey) e.stopPropagation(); else e.preventDefault() }

// 拖动：放进文件夹里，或放到某项前后（即那一项所在的文件夹）；同一文件夹内按名字排序，要调顺序就改序号前缀
const destination = (drop: ElementTreeNode, type: AllowDropType | NodeDropType): string | null => {
  const target = drop.data as TreeNode
  if (type === 'inner') return target.kind === 'folder' ? target.path : null
  return parentOf(target.path)
}
function allowDrop(dragging: ElementTreeNode, drop: ElementTreeNode, type: AllowDropType) {
  const source = dragging.data as TreeNode
  const folder = destination(drop, type)
  if (folder === null) return false
  if (source.kind === 'folder' && (folder === source.path || folder.startsWith(`${source.path}/`))) return false
  return true
}
function onDrop(dragging: ElementTreeNode, drop: ElementTreeNode, type: NodeDropType) {
  const source = dragging.data as TreeNode
  const folder = destination(drop, type)
  if (folder !== null) emit('move', source.kind, source.path, folder)
}

// 右键菜单
const menu = ref<{ node: TreeNode | null; x: number; y: number } | null>(null)
const isEmptyFolder = (node: TreeNode) => !props.articles.some(a => a.group === node.path || a.group.startsWith(`${node.path}/`))
function onNodeContextMenu(event: Event, node: TreeNode) {
  if (event instanceof MouseEvent) openMenu(event, node)
}
function openMenu(event: MouseEvent, node: TreeNode | null) {
  if (!props.canEdit) return
  event.preventDefault()
  event.stopPropagation()
  menu.value = { node, x: event.clientX, y: event.clientY }
}
const closeMenu = () => { menu.value = null }
function run(action: () => void) {
  closeMenu()
  action()
}
function onPointerOutside(event: PointerEvent) {
  if (menu.value && !(event.target as Element | null)?.closest?.('.tree-menu')) closeMenu()
}
const onKeydown = (event: KeyboardEvent) => { if (event.key === 'Escape') closeMenu() }
onMounted(() => {
  document.addEventListener('pointerdown', onPointerOutside, { capture: true })
  document.addEventListener('keydown', onKeydown)
  window.addEventListener('blur', closeMenu)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onPointerOutside, { capture: true })
  document.removeEventListener('keydown', onKeydown)
  window.removeEventListener('blur', closeMenu)
})
</script>

<template>
  <nav class="notes-tree" aria-label="文章" @contextmenu="openMenu($event, null)">
    <div class="head">
      <span>文章</span>
      <el-dropdown v-if="canEdit && foldersEditable" trigger="click" @command="(c: string) => c === 'folder' ? emit('createFolder', '') : emit('createArticle', '')">
        <el-button size="small" text :icon="Plus" class="add" title="新建" aria-label="新建" />
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="article">新建文章</el-dropdown-item>
            <el-dropdown-item command="folder">新建文件夹</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
      <el-button v-else-if="canEdit" size="small" text :icon="Plus" class="add" title="新建文章" aria-label="新建文章" @click="emit('createArticle', '')" />
    </div>
    <p v-if="!data.length" class="empty">还没有文章。</p>
    <el-tree
      v-else :data="data" node-key="id" :props="{ label: 'label', children: 'children' }" :current-node-key="activeSlug"
      :default-expanded-keys="[...expanded]" highlight-current :expand-on-click-node="true" :indent="12"
      :draggable="canEdit && foldersEditable" :allow-drop="allowDrop" @node-drop="onDrop" @node-click="onClick"
      @node-expand="onExpand" @node-collapse="onCollapse" @node-contextmenu="onNodeContextMenu"
    >
      <template #default="{ data: node }">
        <a v-if="node.kind === 'article' && hrefOf" class="label article" :href="hrefOf(node.path)" draggable="false" v-overflow-title="node.label" @click="onLinkClick"><slot name="nodeSuffix" :slug="node.path" />{{ node.label }}</a>
        <span v-else class="label" :class="node.kind" v-overflow-title="node.label"><slot v-if="node.kind === 'article'" name="nodeSuffix" :slug="node.path" />{{ node.label }}</span>
      </template>
    </el-tree>
    <ul v-if="menu" class="tree-menu" role="menu" :style="{ left: `${menu.x}px`, top: `${menu.y}px` }" @contextmenu.prevent>
      <template v-if="!menu.node || menu.node.kind === 'folder'">
        <li role="menuitem" @click="run(() => emit('createArticle', menu?.node?.path ?? ''))">新建文章</li>
        <li v-if="foldersEditable" role="menuitem" @click="run(() => emit('createFolder', menu?.node?.path ?? ''))">新建文件夹</li>
      </template>
      <template v-if="foldersEditable && menu.node?.kind === 'folder'">
        <li role="menuitem" @click="run(() => emit('renameFolder', menu!.node!.path))">改名…</li>
        <li v-if="isEmptyFolder(menu.node)" role="menuitem" class="danger" @click="run(() => emit('deleteFolder', menu!.node!.path))">删除…</li>
      </template>
      <template v-if="menu.node?.kind === 'article'">
        <slot name="articleMenu" :slug="menu.node.path" :close="closeMenu" />
        <li v-if="!deletable || deletable(menu.node.path)" role="menuitem" class="danger" @click="run(() => emit('deleteArticle', menu!.node!.path))">删除…</li>
      </template>
    </ul>
  </nav>
</template>

<style scoped>
.notes-tree { box-sizing: border-box; max-height: calc(100vh - 120px); overflow: auto; padding: 8px 6px; background: #fff; border: 1px solid #e3e9f0; border-radius: 6px; }
.head { display: flex; align-items: center; justify-content: space-between; padding: 2px 6px 6px; font-size: 12px; font-weight: 600; color: #708196; }
.head .add { width: 22px; height: 22px; padding: 0; color: #8a97a8; font-size: 14px; }
.head .add:hover { color: var(--el-color-primary, #409eff); background: #f0f5ff; }
.empty { margin: 4px 6px; font-size: 12px; color: #708196; }
.notes-tree :deep(.el-tree) { --el-tree-node-hover-bg-color: #f2f5f8; background: transparent; color: #26384d; font-size: 13px; }
.notes-tree :deep(.el-tree-node__content) { height: 28px; border-radius: 4px; }
.notes-tree :deep(.el-tree-node.is-current > .el-tree-node__content) { background: #e8f2ff; color: #1767c7; font-weight: 700; }
.label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
a.label { color: inherit; text-decoration: none; }
.label.folder { font-weight: 600; color: #173454; }
.tree-menu { position: fixed; z-index: 3000; min-width: 120px; margin: 0; padding: 4px 0; list-style: none; background: #fff; border: 1px solid #e3e9f0; border-radius: 6px; box-shadow: 0 6px 20px rgba(23, 52, 84, .14); font-size: 13px; }
.tree-menu li { padding: 7px 14px; color: #26384d; cursor: pointer; }
.tree-menu li:hover { background: #f2f5f8; }
.tree-menu li.danger { color: #d03050; }
</style>
