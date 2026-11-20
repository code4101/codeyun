<script setup lang="ts">
import { useUiPresentation } from '@/router/useUiPresentation'
const { showWorkbench } = useUiPresentation()
import { computed, defineAsyncComponent, provide, onMounted, ref, shallowRef, watch, useId } from 'vue'
import { useRouter } from 'vue-router'
import BookReaderSurface from './BookReaderSurface.vue'
import ReaderTabHost from './ReaderTabHost.vue'
import ReaderDockLayout from './ReaderDockLayout.vue'
import ReaderSettingsPanel from '../../../features/reader/ReaderSettingsPanel.vue'
import ReaderContextMenu from './ReaderContextMenu.vue'
import ReaderWorkspaceMenu from './ReaderWorkspaceMenu.vue'
const BookshelfView = defineAsyncComponent(() => import('./BookshelfView.vue').then(module => module.default))
import { readerCentralViewContext, readerSurfaceContext } from './readerWorkspaceContext'
import { useReaderWorkspace } from './useReaderWorkspace'
import { readerLocation } from './bookReaderRoute'
import { readerTabKey } from './readerWorkspaceState'
import { useReaderInstances } from './useReaderInstances'
import { libraryReaderThemeClass } from '@/features/reader/readerTheme'
import type { DockController } from '@/components/docking/useDockLayout'
import { useReaderImmersion } from './useReaderImmersion'

const props = defineProps<{ standalone?: boolean }>()
const immersionRoot = ref<HTMLElement | null>(null)
const immersion = useReaderImmersion(immersionRoot)
const immersionMenuId = useId()
const workspace = useReaderWorkspace()
const router = useRouter()
const contextMenu = ref<InstanceType<typeof ReaderContextMenu>>()
const shown = computed(() => workspace.visible || props.standalone !== false)
const mounted = useReaderInstances(computed(() => workspace.state.tabs.map(readerTabKey)), computed(() => workspace.state.active), shown)
const activeTab = computed(() => workspace.state.tabs.find(tab => readerTabKey(tab) === workspace.state.active))
const shelfTarget = shallowRef<HTMLElement | null>(null)
const activeDock = shallowRef<DockController | null>(null)
provide(readerCentralViewContext, { shelfActive: computed(() => workspace.shelfActive), target: shelfTarget, dock: activeDock })
const pageHref = computed(() => router.resolve(workspace.shelfActive ? { name: 'ReaderWorkspace', query: { view: 'bookshelf' } } : readerLocation(activeTab.value)).href)
provide(readerSurfaceContext, { pageHref })
watch(() => workspace.shelfActive ? '书架' : activeTab.value?.title, title => { if (props.standalone) document.title = `${title || '图书馆'} · CodeYun` })
onMounted(() => { void workspace.initialize() })
</script>
<template>
  <div ref="immersionRoot" class="reader-immersion-root library-reader-theme-dialog" :class="[libraryReaderThemeClass, { 'is-immersive': immersion.active.value, 'controls-expanded': immersion.controlsExpanded.value }]" @pointerdown.capture="immersion.dismiss" @wheel.capture="(activeTab?.kind === 'pdf' || activeTab?.kind === 'ebook') && immersion.wheel($event)">
  <BookReaderSurface headerless
    class="reader-workspace library-reader-theme-dialog" :class="libraryReaderThemeClass">
    <div class="workspace-body">
      <ReaderWorkspaceMenu v-show="showWorkbench && !immersion.active.value" />
      <div class="workspace-readers">
        <Teleport v-if="workspace.shelfOpen" :to="shelfTarget" :disabled="!shelfTarget">
          <div v-show="workspace.shelfActive && shelfTarget" class="workspace-shelf">
            <div class="workspace-shelf-content"><BookshelfView /></div>
          </div>
        </Teleport>
        <template v-for="tab in workspace.state.tabs" :key="readerTabKey(tab)">
          <ReaderTabHost v-if="mounted.has(readerTabKey(tab))" v-show="readerTabKey(tab) === workspace.state.active" :tab="tab" :active="shown && readerTabKey(tab) === workspace.state.active" />
        </template>
        <ReaderDockLayout v-if="!workspace.state.tabs.length" :dock="workspace.dock" @context-menu="contextMenu?.open($event)">
          <template #settings><ReaderSettingsPanel /></template>
          <button class="empty-open-shelf" @click="workspace.openShelf()">打开书架</button>
          <div class="workspace-empty">打开书架，选择一本书开始阅读。</div>
        </ReaderDockLayout>
      </div>
    </div>
    <ReaderContextMenu ref="contextMenu" />
  </BookReaderSurface>
  <template v-if="immersion.active.value">
    <button class="immersion-handle" :aria-expanded="immersion.controlsExpanded.value" :aria-controls="immersionMenuId"
      :aria-label="immersion.controlsExpanded.value ? '收起阅读菜单' : '展开阅读菜单'"
      :title="immersion.controlsExpanded.value ? '收起阅读菜单' : '展开阅读菜单'"
      @click="immersion.controlsExpanded.value = !immersion.controlsExpanded.value">
      <span aria-hidden="true">{{ immersion.controlsExpanded.value ? '›' : '‹' }}</span><span>阅读</span>
    </button>
    <div v-show="immersion.controlsExpanded.value" :id="immersionMenuId" class="immersion-controls" role="toolbar" aria-label="沉浸式阅读">
      <template v-if="activeTab?.kind !== 'skill' && immersion.turn.value">
        <div class="immersion-control-row">
          <button aria-label="上一页" @click="immersion.turn.value?.(-1)">‹</button>
          <span class="immersion-page-status" aria-live="polite">{{ immersion.status.value }}</span>
          <button aria-label="下一页" @click="immersion.turn.value?.(1)">›</button>
        </div>
        <div class="immersion-control-row">
          <button :aria-pressed="immersion.layout.value === 'single'" @click="immersion.layout.value = 'single'">单页</button>
          <button :aria-pressed="immersion.layout.value === 'double'" title="宽屏并排显示两页；窄屏自动显示单页" @click="immersion.layout.value = 'double'">双页</button>
        </div>
      </template>
      <button @click="immersion.exit">退出全屏 <kbd>Esc</kbd></button>
    </div>
  </template>
  </div>
</template>
<style scoped>
.reader-immersion-root { display: flex; flex: 1; flex-direction: column; width: 100%; height: 100%; min-width: 0; min-height: 0; }
.reader-immersion-root.is-immersive { position: fixed; inset: 0; z-index: 5000; background: var(--reader-content, #fff); }
.reader-immersion-root.is-immersive :deep(.book-reader-page) { height: 100%; }
.is-immersive :deep(.pdf-content-toolbar), .is-immersive :deep(.reader-view-tabs), .is-immersive :deep(.book-page-controls) { display: none; }
.immersion-handle { position: absolute; right: 0; top: 50%; transform: translateY(-50%); z-index: 11; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; width: 26px; height: 72px; padding: 4px; border: 1px solid var(--reader-border, #8885); border-right: 0; border-radius: 7px 0 0 7px; background: var(--reader-surface, #fff); color: var(--reader-muted, #667085); cursor: pointer; font-size: 12px; }
.immersion-handle > span:last-child { writing-mode: vertical-rl; letter-spacing: 2px; }
.immersion-handle:hover, .immersion-handle:focus-visible { color: var(--reader-text, #222); box-shadow: 0 2px 10px #0002; }
.immersion-controls { position: absolute; right: 34px; top: 50%; transform: translateY(-50%); display: flex; flex-direction: column; width: max-content; max-width: calc(100% - 48px); gap: 5px; padding: 6px; border: 1px solid #8885; border-radius: 8px; background: var(--reader-surface, #fff); box-shadow: 0 2px 14px #0002; z-index: 10; }
.immersion-control-row { display: flex; align-items: center; justify-content: center; gap: 5px; }
.immersion-controls button { border: 0; padding: 7px 12px; border-radius: 5px; background: transparent; color: var(--reader-text, #222); cursor: pointer; white-space: nowrap; }
.immersion-controls button[aria-pressed="true"] { background: #2563eb; color: #fff; }
.immersion-controls kbd { font-size: 11px; opacity: .65; }
.immersion-page-status { align-self: center; font-size: 12px; color: var(--reader-text, #222); font-variant-numeric: tabular-nums; white-space: nowrap; }
@media (max-width: 480px) {
  .immersion-controls { gap: 0; padding: 3px; }
  .immersion-controls button { padding: 6px 7px; font-size: 12px; }
  .immersion-controls kbd { display: none; }
  .immersion-page-status { font-size: 11px; }
}
.workspace-shelf { display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.workspace-shelf-content { flex: 1; min-width: 0; min-height: 0; overflow: auto; }
.empty-open-shelf { align-self: flex-start; margin: 24px 32px 0; cursor: pointer; }
.workspace-body { display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.workspace-readers { display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.workspace-readers > .reader-tab-host { flex: 1; }
.workspace-empty { padding: 32px; color: var(--reader-muted); }
</style>
