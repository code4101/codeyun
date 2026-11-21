<template>
  <div class="notes-center">
    <WorkspaceMenu :items="workspaceMenus" @select="selectMenu" />
    <NoteWorkspaceDock :dock="dock" :active-tab-id="activeTabId">
      <template #content-header>
        <EditorTabs :tabs="workspaceTabs" :active="activeTabId" label="日记视图"
          @activate="noteStore.setActiveTab" @close="noteStore.removeTab" @move="moveTab" />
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
      <template #diary-settings>
        <label class="diary-setting">
          <span>月历每日行数上限</span>
          <input type="number" :value="compactDayRows" min="1" :max="MAX_COMPACT_DAY_ROWS" step="1"
            @change="setCompactDayRows" @keydown.enter="($event.target as HTMLInputElement).blur()" />
        </label>
        <div class="diary-setting" role="group" aria-label="日历节点样式">
          <span>节点样式</span>
          <label v-for="item in calendarStyleOptions" :key="item.key" class="diary-style-option">
            <input v-model="calendarNodeStyles[item.key]" type="checkbox" />{{ item.label }}
          </label>
        </div>
        <div class="diary-setting weight-style-starts" role="group" aria-label="显示权重扣减">
          <span title="原权重减去此值，显示最低为 -1；不影响排序和加载优先级">显示权重扣减</span>
          <label v-for="view in calendarWeightStyleViews" :key="view.value" class="diary-style-option">
            {{ view.label }}
            <input type="number" min="0" step="1" :aria-label="`${view.label}视图显示权重扣减`"
              :value="weightStyleStarts[view.value]" @change="setWeightStyleStart(view.value, $event)"
              @keydown.enter="($event.target as HTMLInputElement).blur()" />
          </label>
        </div>
        <div class="day-sort" role="group" aria-label="月历每日排序">
          <div class="day-sort-title">每日排序</div>
          <div v-for="(rule, index) in daySortRules" :key="rule.field" class="day-sort-rule"
            @dragover.prevent @drop.prevent="dropDaySortRule(index)">
            <button v-if="daySortRules.length > 1" class="day-sort-grip" type="button" draggable="true"
              :aria-label="`调整${index + 1}号排序规则的优先级`" title="拖动调整优先级，也可用方向键"
              @dragstart="startDaySortDrag($event, index)" @dragend="draggedDaySortRule = null"
              @keydown.up.prevent="moveDaySortRule(index, index - 1)"
              @keydown.down.prevent="moveDaySortRule(index, index + 1)">⠿</button>
            <select v-model="rule.field" :aria-label="`排序字段 ${index + 1}`">
              <option v-for="option in calendarDaySortFields" :key="option.field" :value="option.field"
                :disabled="daySortRules.some(other => other !== rule && other.field === option.field)">{{ option.label }}</option>
            </select>
            <select v-model="rule.direction" :aria-label="`排序方向 ${index + 1}`">
              <option value="asc">升序</option>
              <option value="desc">降序</option>
            </select>
            <button v-if="daySortRules.length > 1" type="button" :aria-label="`移除排序规则 ${index + 1}`"
              @click="daySortRules.splice(index, 1)">×</button>
          </div>
          <div class="day-sort-actions">
            <button v-if="daySortRules.length < calendarDaySortFields.length" type="button" @click="addDaySortRule">＋ 添加规则</button>
            <button type="button" @click="daySortRules = defaultCalendarDaySort()">恢复默认</button>
          </div>
        </div>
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
import { computed, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { storeToRefs } from 'pinia';
import { useNoteStore, type NoteProgramRule, type TabState } from '@/api/notes';
import NoteWorkspaceDock from './NoteWorkspaceDock.vue';
import { useDockLayout } from '@/components/docking/useDockLayout';
import EditorTabs from '@/components/editor-workspace/EditorTabs.vue';
import WorkspaceMenu from '@/components/editor-workspace/WorkspaceMenu.vue';
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu';
import { useUserStore } from '@/store/userStore';
import { NOTE_VIEW_CATALOG, noteWorkspaceOwner, noteWorkspaceStorageKey } from '@/features/notes/noteWorkspaceTabs';
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf';
import { asyncWorkspaceComponent } from './asyncWorkspaceComponent';
import { DEFAULT_COMPACT_DAY_ROWS, MAX_COMPACT_DAY_ROWS, normalizeCompactDayRows } from './compactCalendarLayout';
import { calendarWeightStyleViews, normalizeCalendarWeightStyleStarts, type CalendarScale } from './calendarWeightStyle';
import { calendarDaySortFields, defaultCalendarDaySort, normalizeCalendarDaySort } from './calendarDaySort';

const StarNotes = asyncWorkspaceComponent(() => import('./StarNotes.vue'), '星系视图');
const TimelineNotes = asyncWorkspaceComponent(() => import('./TimelineNotes.vue'), '时间轴视图');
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
const CalendarNotes = asyncWorkspaceComponent(loadCalendarNotes, '日历视图');
const ListNotes = asyncWorkspaceComponent(() => markBootPerfAsync('notes-center.list.import', () => import('./ListNotes.vue')), '列表视图');

const route = useRoute();
const router = useRouter();
const noteStore = useNoteStore();
const userStore = useUserStore();
const workspaceOwner = noteWorkspaceOwner(userStore.user?.id, userStore.token);
const compactDayRowsKey = `codeyun.notes-center.compact-day-rows.v1:${workspaceOwner}`;
const compactDayRows = ref(DEFAULT_COMPACT_DAY_ROWS);
try {
  const saved = localStorage.getItem(compactDayRowsKey);
  if (saved?.trim()) compactDayRows.value = normalizeCompactDayRows(Number(saved));
} catch { /* Storage is optional. */ }

function setCompactDayRows(event: Event) {
  const input = event.target as HTMLInputElement;
  if (Number.isFinite(input.valueAsNumber)) compactDayRows.value = normalizeCompactDayRows(input.valueAsNumber);
  input.value = String(compactDayRows.value);
  try { localStorage.setItem(compactDayRowsKey, input.value); } catch { /* Storage is optional. */ }
}

const calendarStyleOptions = [
  { key: 'category', label: '分类' },
  { key: 'form', label: '形态' },
  { key: 'progress', label: '进度' },
] as const;
const calendarNodeStylesKey = `codeyun.notes-center.node-styles.v1:${workspaceOwner}`;
const calendarNodeStyles = ref({ category: true, form: true, progress: true });
try {
  const saved = JSON.parse(localStorage.getItem(calendarNodeStylesKey) ?? 'null');
  for (const { key } of calendarStyleOptions) calendarNodeStyles.value[key] = saved?.[key] !== false;
} catch { /* Storage is optional. */ }
watch(calendarNodeStyles, styles => {
  try { localStorage.setItem(calendarNodeStylesKey, JSON.stringify(styles)); } catch { /* Storage is optional. */ }
}, { deep: true });

const weightStyleStartsKey = `codeyun.notes-center.weight-style-starts.v1:${workspaceOwner}`;
const weightStyleStarts = ref(normalizeCalendarWeightStyleStarts());
try { weightStyleStarts.value = normalizeCalendarWeightStyleStarts(JSON.parse(localStorage.getItem(weightStyleStartsKey) ?? 'null')); }
catch { /* Storage is optional. */ }
function setWeightStyleStart(view: CalendarScale, event: Event) {
  const input = event.target as HTMLInputElement;
  const value = input.valueAsNumber;
  if (Number.isSafeInteger(value) && value >= 0) {
    weightStyleStarts.value[view] = value;
    try { localStorage.setItem(weightStyleStartsKey, JSON.stringify(weightStyleStarts.value)); } catch { /* Storage is optional. */ }
  }
  input.value = String(weightStyleStarts.value[view]);
}

const daySortKey = `codeyun.notes-center.day-sort.v1:${workspaceOwner}`;
const daySortRules = ref(defaultCalendarDaySort());
try { daySortRules.value = normalizeCalendarDaySort(JSON.parse(localStorage.getItem(daySortKey) ?? 'null')); }
catch { /* Storage is optional. */ }
watch(daySortRules, rules => {
  try { localStorage.setItem(daySortKey, JSON.stringify(rules)); } catch { /* Storage is optional. */ }
}, { deep: true });

const draggedDaySortRule = ref<number | null>(null);
function addDaySortRule() {
  const option = calendarDaySortFields.find(({ field }) => !daySortRules.value.some(rule => rule.field === field));
  if (option) daySortRules.value.push({ field: option.field, direction: 'asc' });
}
function moveDaySortRule(from: number, to: number) {
  const rules = daySortRules.value;
  if (from === to || !rules[from] || !rules[to]) return;
  const [rule] = rules.splice(from, 1);
  rules.splice(to, 0, rule!);
}
function startDaySortDrag(event: DragEvent, index: number) {
  draggedDaySortRule.value = index;
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', String(index));
  }
}
function dropDaySortRule(index: number) {
  if (draggedDaySortRule.value !== null) moveDaySortRule(draggedDaySortRule.value, index);
  draggedDaySortRule.value = null;
}

noteStore.restoreWorkspace(noteWorkspaceStorageKey(workspaceOwner), typeof route.query.tab === 'string' ? route.query.tab : 'calendar');
const availableViews = NOTE_VIEW_CATALOG;
const { tabs, activeTabId } = storeToRefs(noteStore);
// This workspace replaces the old per-view split layouts. Start its reading
// tool at a usable width once; subsequent visits preserve user docking sizes.
const dockKey = `codeyun.notes-center.workspace.v2:${workspaceOwner}`;
let hasSavedLayout = false;
try { hasSavedLayout = Boolean(localStorage.getItem(dockKey)); } catch { /* Storage is optional. */ }
const dock = useDockLayout(dockKey, [
  { id: 'views', title: '打开视图', icon: 'view-grid', position: 'left' },
  { id: 'filters', title: '筛选', icon: 'filter', position: 'right' },
  { id: 'details', title: '节点正文', icon: 'document', position: 'right' },
  { id: 'node-tools', title: '节点工具', icon: 'wrench', position: 'right' },
  { id: 'diary-settings', title: '星图日记设置', icon: 'settings', position: 'right' },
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
    { id: 'tool:node-tools', label: '节点工具' },
    { id: 'tool:diary-settings', label: '星图日记设置' },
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
      compactDayRows: compactDayRows.value,
      nodeStyles: calendarNodeStyles.value,
      weightStyleStarts: weightStyleStarts.value,
      daySortRules: daySortRules.value,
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
.notes-center :deep(.workspace-menu) { --el-menu-horizontal-height: 26px; }
.notes-center :deep(.workspace-menu .el-sub-menu__title),
.notes-center :deep(.workspace-menu .el-menu-item) { height: 26px; line-height: 26px; font-size: 12px; }
.notes-center :deep(.editor-tab [role=tab]) { padding: 5px 8px; }
.notes-center :deep(.backend-filter-controls .el-button) { height: 24px; padding: 0 8px; font-size: 12px; }
.notes-center :deep(.backend-filter-controls .el-button.is-circle) { width: 24px; padding: 0; }
/* 覆盖分栏组件的 fill / flow 边距，避免其异步加载后恢复为 20px。 */
.notes-center .notes-view :deep(.note-editor-pane .note-editor-content) { padding: 8px; }
/* 正文属性区的间距与字段布局由 SharedNoteEditor 统一维护。 */
.notes-center :deep(.year-event),
.notes-center :deep(.year-more) { height: 22px; min-height: 22px; line-height: 1.4; font-size: 11px; }
.calendar-filter-tool { padding: 8px; min-width: 0; }
.diary-setting { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px; font-size: 12px; }
.diary-setting > input, .weight-style-starts input { box-sizing: border-box; width: 4em; padding: 4px 6px; border: 1px solid var(--reader-border); border-radius: 4px; background: var(--reader-content); color: var(--reader-text); font: inherit; appearance: textfield; }
.diary-style-option { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
.diary-style-option > input { margin: 0; }
.day-sort { margin: 0 8px; padding: 8px 0; border-top: 1px solid var(--reader-border); font-size: 12px; }
.day-sort-title { font-weight: 600; margin-bottom: 6px; }
.day-sort-rule, .day-sort-actions { display: flex; align-items: center; gap: 4px; margin-bottom: 4px; }
.day-sort select, .day-sort button { padding: 2px 4px; border: 1px solid var(--reader-border); border-radius: 4px; background: var(--reader-content); color: var(--reader-text); font: inherit; }
.day-sort select { min-width: 0; }
.day-sort button { cursor: pointer; }
.day-sort .day-sort-grip { cursor: grab; }
.weight-style-starts input { width: 3.2em; }
.diary-setting > input::-webkit-inner-spin-button, .weight-style-starts input::-webkit-inner-spin-button { appearance: none; }
.view-launcher { display: flex; flex-direction: column; gap: 4px; padding: 8px; }
.view-launcher > button { text-align: left; padding: 8px 12px; border: 0; border-radius: 4px; background: transparent; color: var(--reader-text); font: inherit; cursor: pointer; }
.view-launcher > button:hover { background: var(--reader-hover); color: var(--reader-active-text); }
.empty-workspace { display: grid; place-items: center; flex: 1; min-height: 0; }
.tool-hint { padding: 12px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
</style>
