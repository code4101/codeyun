<template>
  <div class="notes-center">
    <WorkspaceMenu :items="workspaceMenus" @select="selectMenu" />
    <NoteWorkspaceDock :dock="dock" :active-tab-id="activeTabId">
      <template #content-header>
        <EditorTabs :tabs="workspaceTabs" :active="activeTabId" label="日记视图"
          @activate="noteStore.setActiveTab" @close="noteStore.removeTab" @move="moveTab">
          <template #actions>
            <el-button class="filter-toggle" size="small" text :icon="Filter"
              :disabled="!activeTab || activeTab.type === 'timeline'" @click="dock.toggle('filters')">筛选</el-button>
          </template>
        </EditorTabs>
      </template>
      <template #views>
        <nav class="view-launcher" aria-label="打开视图">
          <button v-for="view in availableViews" :key="view.id" type="button"
            :title="`打开或切换到${view.label}`" @click="noteStore.setActiveTab(view.id)">{{ view.label }}</button>
        </nav>
      </template>
      <template #filters>
        <p v-if="!activeTab" class="tool-hint">打开视图后可在这里调整筛选。</p>
        <p v-else-if="activeTab.type === 'timeline'" class="tool-hint">时间轴的范围、密度和分组可在视图工具栏调整。</p>
        <div ref="filterTarget" class="calendar-filter-tool" />
      </template>
      <div v-for="tab in mountedTabs" v-show="activeTabId === tab.id" :key="tab.id"
        class="notes-view" role="tabpanel" :aria-label="tab.label">
        <component :is="getTabComponent(tab.type)" v-bind="getTabProps(tab)" />
      </div>
      <div v-if="!activeTab" class="empty-workspace">
        <el-empty description="暂无打开的视图"><el-button @click="dock.open('views')">打开视图</el-button></el-empty>
      </div>
    </NoteWorkspaceDock>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { storeToRefs } from 'pinia';
import { Filter } from '@element-plus/icons-vue';
import { useNoteStore, type NoteProgramRule, type TabState } from '@/api/notes';
import NoteWorkspaceDock from './NoteWorkspaceDock.vue';
import { useDockLayout } from '@/components/docking/useDockLayout';
import EditorTabs from '@/components/editor-workspace/EditorTabs.vue';
import WorkspaceMenu from '@/components/editor-workspace/WorkspaceMenu.vue';
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu';
import { useUserStore } from '@/store/userStore';
import { NOTE_VIEW_CATALOG, noteWorkspaceOwner, noteWorkspaceStorageKey } from '@/utils/noteWorkspaceTabs';
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf';

const StarNotes = defineAsyncComponent(() => import('./StarNotes.vue'));
const TimelineNotes = defineAsyncComponent(() => import('./TimelineNotes.vue'));
markBootPerf('notes-center.module');
const loadCalendarNotes = async () => {
  const perfEnabled = typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('perf');
  const startedAt = perfEnabled ? performance.now() : 0;
  const component = await import('./CalendarNotes.vue');
  if (perfEnabled) {
    const duration = performance.now() - startedAt;
    ((window as any).__codeyunCalendarPerfEvents ||= []).push({ label: 'CalendarNotes import', duration });
    document.documentElement.setAttribute(
      'data-codeyun-calendar-perf',
      JSON.stringify((window as any).__codeyunCalendarPerfEvents),
    );
    console.info(`[NotesCenter perf] CalendarNotes import: ${duration.toFixed(1)}ms`);
  }
  return component;
};
const CalendarNotes = defineAsyncComponent(loadCalendarNotes);
const ListNotes = defineAsyncComponent(() => markBootPerfAsync('notes-center.list.import', () => import('./ListNotes.vue')));

const route = useRoute();
const router = useRouter();
const noteStore = useNoteStore();
const userStore = useUserStore();
const workspaceOwner = noteWorkspaceOwner(userStore.user?.id, userStore.token);
noteStore.restoreWorkspace(noteWorkspaceStorageKey(workspaceOwner), typeof route.query.tab === 'string' ? route.query.tab : 'calendar');
const availableViews = NOTE_VIEW_CATALOG;
const { tabs, activeTabId } = storeToRefs(noteStore);
// This workspace replaces the old per-view split layouts. Start its reading
// tool at a usable width once; subsequent visits preserve user docking sizes.
const dockKey = `codeyun.notes-center.workspace.v2:${workspaceOwner}`;
let hasSavedLayout = false;
try { hasSavedLayout = Boolean(localStorage.getItem(dockKey)); } catch { /* Storage is optional. */ }
const dock = useDockLayout(dockKey, [
  { id: 'views', title: '打开视图', icon: 'calendar', position: 'left' },
  { id: 'filters', title: '筛选', icon: 'search', position: 'right' },
  { id: 'details', title: '节点正文', icon: 'document', position: 'right' },
]);
if (!hasSavedLayout) dock.resize('right', 460);
const filterTarget = ref<HTMLElement | null>(null);
const activeTab = computed(() => tabs.value.find(tab => tab.id === activeTabId.value));
const workspaceTabs = computed(() => tabs.value.map(tab => ({ id: tab.id, title: tab.label, closable: tab.closable })));
// 与旧 lazy 标签一致：首次激活后保留实例，切换视图不丢失选择、滚动和编辑状态。
const visitedTabs = ref(new Set<string>());
const mountedTabs = computed(() => tabs.value.filter(tab => visitedTabs.value.has(tab.id)));
const workspaceMenus = computed<WorkspaceMenuItem[]>(() => [
  { id: 'diary', label: '日记', children: [{ id: 'trash', label: '回收站' }] },
  { id: 'views', label: '视图', children: availableViews.map(view => ({ id: `view:${view.id}`, label: view.label })) },
  { id: 'window', label: '窗口', children: [
    { id: 'tool:views', label: '打开视图' },
    { id: 'tool:filters', label: '筛选' },
    { id: 'tool:details', label: '节点正文' },
    ...dockWindowMenuItems(dock),
  ] },
]);
function selectMenu(id: string) {
  if (executeDockWindowCommand(dock, id)) return;
  if (id === 'trash') void router.push('/notes/trash');
  else if (id.startsWith('view:')) noteStore.setActiveTab(id.slice(5));
  else if (id.startsWith('tool:')) dock.open(id.slice(5));
}
function moveTab(id: string, before: string) {
  if (id === before) return;
  const source = tabs.value.findIndex(tab => tab.id === id);
  if (source < 0 || !tabs.value.some(tab => tab.id === before)) return;
  const [tab] = tabs.value.splice(source, 1);
  tabs.value.splice(tabs.value.findIndex(tab => tab.id === before), 0, tab!);
}


const getTabComponent = (type: TabState['type']) => {
  if (type === 'timeline') return TimelineNotes;
  if (type === 'calendar') return CalendarNotes;
  if (type === 'list') return ListNotes;
  return StarNotes;
};

const excludeWechatDailyRules: NoteProgramRule[] = [
  {
    action: 'exclude',
    matcher: {
      kind: 'field',
      field: 'custom_fields.wechat_daily_source',
      op: 'eq',
      value: 'mf:v4_db_storage',
    },
  },
];

const getTabProps = (tab: TabState) => {
  const baseProps = {
    tabId: tab.id,
    filterTarget: filterTarget.value,
    active: activeTabId.value === tab.id
  };

  if (tab.type === 'calendar') {
    return {
      ...baseProps,
      workbench: true,
      filterTarget: filterTarget.value,
      dataFilterRules: excludeWechatDailyRules,
      fixedViewFilterRules: excludeWechatDailyRules,
    };
  }

  if (tab.type === 'planet') {
    return {
      ...baseProps,
      targetNoteId: tab.data?.noteId,
      graphMode: tab.data?.mode || 'planetary',
    };
  }
  return baseProps;
};

watch(
  () => route.query.tab,
  (tab) => {
    if (typeof tab === 'string' && tab) noteStore.setActiveTab(tab);
  },
  { immediate: true },
);
watch(activeTabId, id => { visitedTabs.value.add(id); }, { immediate: true });
watch(activeTabId, id => {
  const tab = id || undefined;
  if (route.query.tab !== tab) void router.replace({ query: { ...route.query, tab } });
}, { immediate: true });
</script>

<style scoped>
.notes-center {
  /* 日记工作台统一密度；独立文档页继续使用阅读版式。 */
  --el-font-size-base: 12px;
  --el-component-size: 26px;
  --diary-body-font-size: 13px;
  --diary-body-line-height: 1.5;
  --diary-paragraph-gap: 0.4em;
  --reader-panel: var(--el-fill-color-light);
  --reader-content: var(--el-bg-color);
  --reader-text: var(--el-text-color-primary);
  --reader-border: var(--el-border-color-light);
  --reader-active-text: var(--el-color-primary);
  --reader-hover: var(--el-fill-color);
  display: flex; flex-direction: column; height: 100%; min-height: 0; min-width: 0;
  overflow: hidden; background: var(--reader-content);
}
.notes-view { display: flex; flex-direction: column; flex: 1; height: 100%; min-height: 0; min-width: 0; overflow: hidden; }
.filter-toggle { margin: 2px 6px; }
.notes-center :deep(.workspace-menu) { --el-menu-horizontal-height: 26px; }
.notes-center :deep(.workspace-menu .el-sub-menu__title),
.notes-center :deep(.workspace-menu .el-menu-item) { height: 26px; line-height: 26px; font-size: 12px; }
.notes-center :deep(.editor-tab [role=tab]) { padding: 5px 8px; }
.notes-center :deep(.backend-filter-controls .el-button) { height: 24px; padding: 0 8px; font-size: 12px; }
.notes-center :deep(.backend-filter-controls .el-button.is-circle) { width: 24px; padding: 0; }
/* 覆盖分栏组件的 fill / flow 边距，避免其异步加载后恢复为 20px。 */
.notes-center .notes-view :deep(.note-editor-pane .note-editor-content) { padding: 8px; }
.notes-center :deep(.editor-header) { gap: 6px; margin-bottom: 8px; padding-bottom: 6px; }
.notes-center :deep(.header-row) { gap: 6px; }
.notes-center :deep(.title-input) { font-size: 15px; }
.notes-center :deep(.readonly-title) { font-size: 18px; }
.notes-center :deep(.meta-group),
.notes-center :deep(.meta-actions-slot),
.notes-center :deep(.inline-control),
.notes-center :deep(.time-tag) { gap: 4px; }
.notes-center :deep(.meta-actions-slot .el-button + .el-button) { margin-left: 0; }
.notes-center :deep(.custom-fields-row) { margin-top: 0; }
.notes-center :deep(.year-event),
.notes-center :deep(.year-more) { height: 20px; font-size: 11px; }
.calendar-filter-tool { padding: 8px; min-width: 0; }
.view-launcher { display: flex; flex-direction: column; gap: 4px; padding: 8px; }
.view-launcher > button { text-align: left; padding: 8px 12px; border: 0; border-radius: 4px; background: transparent; color: var(--reader-text); font: inherit; cursor: pointer; }
.view-launcher > button:hover { background: var(--reader-hover); color: var(--reader-active-text); }
.empty-workspace { display: grid; place-items: center; flex: 1; min-height: 0; }
.tool-hint { padding: 12px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
</style>
