import { useVueNoteTypePalette } from '@/features/notes/useVueNoteTypePalette'
import { createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { computed, defineAsyncComponent, defineComponent, h, inject, onBeforeUnmount, onMounted, ref,
  Teleport, watch, watchEffect, type PropType } from 'vue';
import { ElButton, ElMessage } from 'element-plus';
import {
  useNoteStore,
  type NoteNode,
  type NoteProgramChannel,
  type NoteProgramRequest,
  applyNoteProgramChannelLocally,
  buildScanNoteProgramRequest,
  createDefaultRecentMonthProgram,
  createIncludeAllProgram,
  noteProgramChannelNeedsCustomFieldsLocally,
  noteKey,
  normalizeNoteProgramChannel
} from '@/api/notes';
import { useNoteDetailsSource } from './noteDetailsWorkspace';
import { ensureNoteTypePaletteLoaded, getNodeTheme, getNodeTypeConfig, getNoteFormConfig } from '@/features/notes/nodeConfig';
import { formatNoteProgress, parseNoteProgress } from '@/features/notes/noteProgress';
import { accountSessionKey } from '@/store/userStore';
import { isBootPerfEnabled, markBootPerf } from '@/utils/bootPerf';
import { formatNoteDateTime } from '@/utils/dateFormat';
import { getStableBadgeStyle } from '@/utils/stableVisualColor';
import { freshListQueryCacheAge, listNoteQueryCache } from './listNoteQueryCache';
import { ListNotes, type NoteListRow } from './ListNotes';
import styles from './listNotes.module.css';
import 'element-plus/es/components/button/style/css';

markBootPerf('notes-list.module');
const NoteProgramBar = defineAsyncComponent(() => import('@/features/notes/components/VueNoteProgramBarHost'));
const BatchNoteEditDialog = defineAsyncComponent(() => import('@/features/notes/components/BatchNoteEditDialog.vue'));

function buildListRow(note: NoteNode): NoteListRow {
  const theme = getNodeTheme(note.primary_category ?? note.node_type, note.color, note.note_categories ?? note.note_types);
  const date = new Date(note.start_at);
  const month = note.start_at ? `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}` : '';
  return {
    ...note,
    key: noteKey(note.id),
    displayColor: theme.baseColor,
    categoryLabel: note.primary_category ? getNodeTypeConfig(note.primary_category).label : '-',
    noteFormLabel: getNoteFormConfig(note.note_form).label,
    progressLabel: formatNoteProgress(note.completion_progress_expr, parseNoteProgress(note.completion_progress_expr)),
    startAtBadgeStyle: getStableBadgeStyle(month),
    formattedStartAt: formatNoteDateTime(note.start_at),
  };
}

/** Keeps the diary's Pinia and Tool Panel context while React renders the list. */
export default defineComponent({
  props: {
    tabId: { type: String, required: true },
    owner: { type: String, required: true },
    active: { type: Boolean, default: true },
    lifecycleSignal: Object as PropType<AbortSignal>,
    filterTarget: Object as PropType<HTMLElement | null>,
  },
  setup(props) {
    const palette = useVueNoteTypePalette();
    const noteStore = useNoteStore();
    const account = inject(accountSessionKey);
    const cache = listNoteQueryCache(props.tabId, props.owner, account?.getSnapshot().token ?? null);
    const tabLifetime = new AbortController();
    const signal = props.lifecycleSignal ? AbortSignal.any([tabLifetime.signal, props.lifecycleSignal]) : tabLifetime.signal;
    const session = computed(() => noteStore.getTabSession(props.tabId));
    const listPerfEnabled = isBootPerfEnabled();
    const getPerfNow = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());
    let lastFilteredNotesPerfVersion = '';
    let lastVisibleRowsPerfVersion = '';
    let initialRowsMarked = false;
    const getAppliedDataProgram = () => normalizeNoteProgramChannel(
      session.value?.viewState.dataProgram ?? createDefaultRecentMonthProgram('start_at')
    );
    const getViewProgram = () => normalizeNoteProgramChannel(
      session.value?.viewState.viewProgram ?? createIncludeAllProgram()
    );
    const isIncludeAllProgram = (channel: NoteProgramChannel) => {
      const normalized = normalizeNoteProgramChannel(channel);
      return normalized.default === false
        && normalized.rules.length === 1
        && normalized.rules[0]?.action === 'include'
        && normalized.rules[0]?.matcher.kind === 'all';
    };

    // State
    const dataProgram = ref(normalizeNoteProgramChannel(
      getAppliedDataProgram()
    ));
    const viewProgram = ref(normalizeNoteProgramChannel(
      getViewProgram()
    ));
    const backendFilterExpanded = ref(false);
    const frontFilterExpanded = ref(!isIncludeAllProgram(getViewProgram()));
    const currentNoteId = ref('');
    const loading = ref(false);
    let queryVersion = 0;
    const selectedNoteIds = ref<string[]>([]);
    const batchEditVisible = ref(false);
    const currentPage = ref(1);
    const pageSize = ref(50);
    const isActive = computed(() => props.active !== false);
    const listViewNeedsCustomFields = computed(() => noteProgramChannelNeedsCustomFieldsLocally(viewProgram.value));
    const frontFilterSummary = computed(() => (
      isIncludeAllProgram(viewProgram.value)
        ? '默认显示当前已加载的全部节点。'
        : `已配置 ${normalizeNoteProgramChannel(viewProgram.value).rules.length} 条规则。`
    ));
    const dataProgramSummary = computed(() => {
      const normalized = normalizeNoteProgramChannel(dataProgram.value);
      const rules = normalized.rules.length;
      if (rules === 0) {
        return normalized.default ? '当前默认加载全部节点。' : '当前默认不加载节点。';
      }

      const defaultRecentMonth = JSON.stringify(normalized) === JSON.stringify(createDefaultRecentMonthProgram('start_at'));
      if (defaultRecentMonth) {
        return '当前默认加载最近 1 个月到未来 1 个月的节点。';
      }

      return `已配置 ${rules} 条规则；点击“编辑规则”可调整加载范围。`;
    });

    const buildListQueryRequest = (program = getAppliedDataProgram()) => buildScanNoteProgramRequest(program, {
      limit: 1000,
      include_custom_fields: listViewNeedsCustomFields.value,
      include_edges: false
    });

    const hydrateListQueryCache = (request: NoteProgramRequest) => {
      const cached = cache.read(request);
      if (!cached) {
        return null;
      }
      noteStore.applyQueryResponseToTab(props.tabId, cached.request, cached.data);
      if (listPerfEnabled) {
        markBootPerf('notes-list.cacheHydrated', {
          noteCount: cached.data.nodes.length,
          ageMs: Date.now() - cached.savedAt,
        });
      }
      return cached;
    };

    // Computed
    const filteredNotes = computed(() => {
      const startedAt = listPerfEnabled ? getPerfNow() : 0;
      const result = applyNoteProgramChannelLocally(noteStore.getTabNotes(props.tabId), viewProgram.value);
      const sorted = [...result].sort((a, b) => b.updated_at - a.updated_at);
      if (listPerfEnabled) {
        const perfVersion = `${session.value?.noteDataVersion ?? 0}:${noteStore.noteRevision}`;
        if (perfVersion !== lastFilteredNotesPerfVersion) {
          lastFilteredNotesPerfVersion = perfVersion;
          markBootPerf('notes-list.filteredNotes.ready', {
            count: sorted.length,
            duration: Math.round((getPerfNow() - startedAt) * 10) / 10,
          });
        }
      }
      return sorted;
    });
    const visiblePageNotes = computed(() => {
      const start = (currentPage.value - 1) * pageSize.value;
      return filteredNotes.value.slice(start, start + pageSize.value);
    });
    const visiblePageRows = computed(() => {
      void palette.value;
      const startedAt = listPerfEnabled ? getPerfNow() : 0;
      const rows = visiblePageNotes.value.map(buildListRow);
      if (listPerfEnabled) {
        const perfVersion = `${session.value?.noteDataVersion ?? 0}:${currentPage.value}:${pageSize.value}`;
        if (perfVersion !== lastVisibleRowsPerfVersion) {
          lastVisibleRowsPerfVersion = perfVersion;
          markBootPerf('notes-list.visibleRows.ready', {
            count: rows.length,
            duration: Math.round((getPerfNow() - startedAt) * 10) / 10,
          });
        }
      }
      return rows;
    });
    const filteredNotesVersion = computed(() => JSON.stringify([
      session.value?.noteDataVersion ?? 0,
      noteStore.noteRevision,
      normalizeNoteProgramChannel(viewProgram.value),
    ]));

    // Actions
    const runDataProgram = async (
      program = getAppliedDataProgram(),
      persist: boolean = false,
      options: { silent?: boolean } = {}
    ) => {
      const version = ++queryVersion;
      loading.value = !options.silent;
      try {
        const normalizedProgram = normalizeNoteProgramChannel(program);
        const request = buildListQueryRequest(normalizedProgram);
        const startedAt = listPerfEnabled ? getPerfNow() : 0;
        const result = await noteStore.queryNoteProgramForTab(props.tabId, request, {
          suppressErrorToast: Boolean(options.silent),
          signal,
        });
        if (result?.data) {
          cache.write(request, result.data);
        }
        if (listPerfEnabled) {
          markBootPerf('notes-list.runDataProgram.ready', {
            persist,
            silent: Boolean(options.silent),
            duration: Math.round((getPerfNow() - startedAt) * 10) / 10,
            noteCount: noteStore.getTabNotes(props.tabId).length,
          });
        }
        if (persist && result) {
          noteStore.updateTabViewState(props.tabId, {
            dataProgram: normalizedProgram
          });
        }
        return Boolean(result);
      } finally {
        if (version === queryVersion) loading.value = false;
      }
    };

    const applyDataProgram = async () => {
      if (await runDataProgram(dataProgram.value, true)) backendFilterExpanded.value = false;
    };

    const refreshData = async () => {
      await runDataProgram(getAppliedDataProgram(), false);
    };

    const resetDataProgram = () => {
      dataProgram.value = createDefaultRecentMonthProgram('start_at');
      backendFilterExpanded.value = false;
    };

    const expandFrontFilter = () => {
      frontFilterExpanded.value = true;
    };

    const expandBackendFilter = () => {
      backendFilterExpanded.value = true;
    };

    const applyViewProgram = () => { frontFilterExpanded.value = true; };

    const resetViewProgram = () => {
      viewProgram.value = createIncludeAllProgram();
      frontFilterExpanded.value = false;
    };

    const createNewNote = async (format: 'html' | 'plate' = 'html') => {
      const now = new Date();
      const pad = (part: number) => String(part).padStart(2, '0');
      const title = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}`;
      const newNote = await noteStore.createDocument({ title: title, format });
      if (newNote && !signal.aborted) {
        noteStore.addNoteToTab(props.tabId, newNote.id);
        currentNoteId.value = noteKey(newNote.id);
        ElMessage.success('创建成功');
      }
    };

    const handleCurrentChange = (id: string) => {
      currentNoteId.value = id;
      detailsTool.open();
    };

    const selectPage = (selected: boolean) => {
      const next = new Set(selectedNoteIds.value);
      for (const note of visiblePageNotes.value) {
        if (selected) next.add(noteKey(note.id));
        else next.delete(noteKey(note.id));
      }
      selectedNoteIds.value = [...next];
    };

    const toggleSelected = (id: string, selected: boolean) => {
      const next = new Set(selectedNoteIds.value);
      if (selected) next.add(id);
      else next.delete(id);
      selectedNoteIds.value = [...next];
    };

    const clearSelection = () => { selectedNoteIds.value = []; };

    const handleBatchEditSaved = (result: { updated_count: number }) => {
      clearSelection();
      if (result.updated_count > 0) {
        ElMessage.success(`已更新 ${result.updated_count} 个节点`);
      } else {
        ElMessage.info('没有需要更新的节点');
      }
    };

    const handleNoteDelete = (id: string) => {
      if (currentNoteId.value === id) {
        currentNoteId.value = '';
      }
    };

    const handleNoteCreate = (note: NoteNode) => {
      noteStore.addNoteToTab(props.tabId, note.id);
      currentNoteId.value = noteKey(note.id);
    };

    const detailsTool = useNoteDetailsSource(props.tabId, {
      noteId: currentNoteId, remove: handleNoteDelete, create: handleNoteCreate,
    });

    const currentListQueryIncludesCustomFields = () => {
      const lastQuery = session.value?.lastQuery as { result?: { include_custom_fields?: boolean } } | null | undefined;
      return Boolean(lastQuery?.result?.include_custom_fields);
    };

    onMounted(() => {
      const hasCachedNotes = noteStore.getTabNotes(props.tabId).length > 0;
      const queryRequest = buildListQueryRequest();
      const hydratedCache = !hasCachedNotes ? hydrateListQueryCache(queryRequest) : null;
      const hydratedFromCache = hydratedCache !== null;
      const cacheAgeMs = hydratedCache ? Math.max(0, Date.now() - hydratedCache.savedAt) : null;
      const skipImmediateRefresh = hydratedFromCache
        && cacheAgeMs !== null
        && cacheAgeMs <= freshListQueryCacheAge;
      if (listPerfEnabled) {
        markBootPerf('notes-list.mounted', {
          hasCachedNotes,
          hydratedFromCache,
          skipImmediateRefresh,
          cacheAgeMs,
          needsCustomFields: listViewNeedsCustomFields.value,
        });
      }
      const paletteStartedAt = listPerfEnabled ? getPerfNow() : 0;
      ensureNoteTypePaletteLoaded().catch(error => {
        console.warn('Failed to load note category palette:', error);
      }).finally(() => {
        if (listPerfEnabled) {
          markBootPerf('notes-list.palette.ready', {
            duration: Math.round((getPerfNow() - paletteStartedAt) * 10) / 10,
          });
        }
      });
      if (skipImmediateRefresh) {
        if (listPerfEnabled) {
          markBootPerf('notes-list.refresh.skipped', {
            cacheAgeMs,
            freshThresholdMs: freshListQueryCacheAge,
          });
        }
        return;
      }
      if (!hasCachedNotes || (listViewNeedsCustomFields.value && !currentListQueryIncludesCustomFields())) {
        void runDataProgram(getAppliedDataProgram(), false, {
          silent: hydratedFromCache,
        });
      }
    });

    watch(viewProgram, (value) => {
      if (!isIncludeAllProgram(value)) {
        frontFilterExpanded.value = true;
      }
      noteStore.updateTabViewState(props.tabId, {
        viewProgram: normalizeNoteProgramChannel(value)
      });
      if (isActive.value && listViewNeedsCustomFields.value && !currentListQueryIncludesCustomFields()) {
        void refreshData();
      }
    }, { deep: true });

    const clampCurrentPage = () => {
      const maxPage = Math.max(1, Math.ceil(filteredNotes.value.length / pageSize.value));
      if (currentPage.value > maxPage) {
        currentPage.value = maxPage;
      }
    };

    const pruneSelectionToVisibleNotes = () => {
      if (!isActive.value) return;
      if (selectedNoteIds.value.length === 0) return;
      const visibleNoteIds = new Set(filteredNotes.value.map(note => noteKey(note.id)));
      const nextSelectedIds = selectedNoteIds.value.filter(id => visibleNoteIds.has(id));
      if (nextSelectedIds.length === selectedNoteIds.value.length) return;
      selectedNoteIds.value = nextSelectedIds;
    };

    watch([filteredNotesVersion, pageSize], () => {
      if (!isActive.value) return;
      clampCurrentPage();
    });

    watch(filteredNotesVersion, pruneSelectionToVisibleNotes);

    const markRowsPainted = () => {
      if (!listPerfEnabled || initialRowsMarked || loading.value || !visiblePageRows.value.length) return;
      initialRowsMarked = true;
      markBootPerf('notes-list.initialRows.painted', { count: visiblePageRows.value.length });
    };

    watch(isActive, async (active) => {
      if (!active) return;
      if (listViewNeedsCustomFields.value && !currentListQueryIncludesCustomFields()) {
        await refreshData();
      }
      clampCurrentPage();
      pruneSelectionToVisibleNotes();
    });
    const target = ref<HTMLElement | null>(null);
    let root: Root | undefined;
    watchEffect(() => {
      if (!target.value) return;
      root ??= createRoot(target.value);
      root.render(createElement(ListNotes, {
        rows: visiblePageRows.value, total: filteredNotes.value.length,
        page: currentPage.value, pageSize: pageSize.value, loading: loading.value,
        currentNoteId: currentNoteId.value, selectedIds: selectedNoteIds.value, active: isActive.value,
        onPageChange: value => { currentPage.value = value; },
        onPageSizeChange: value => { pageSize.value = value; },
        onActivate: handleCurrentChange, onToggleSelection: toggleSelected, onSelectPage: selectPage,
        onClearSelection: clearSelection, onBatchEdit: () => { batchEditVisible.value = true; },
        onCreate: createNewNote, onRefresh: refreshData, onRowsPainted: markRowsPainted,
      }));
    }, { flush: 'post' });
    onBeforeUnmount(() => {
      tabLifetime.abort();
      // The outer React route may be committing when its Vue workbench is removed.
      queueMicrotask(() => root?.unmount());
    });

    function collapsedFilter(title: string, summary: string, actions: ReturnType<typeof h>[]) {
      return h('div', { class: styles.collapsedFilter }, [
        h('div', [h('div', { class: styles.filterTitle }, title), h('div', { class: styles.filterSummary }, summary)]),
        h('div', { class: styles.filterActions }, actions),
      ]);
    }

    function renderFilters() {
      if (!props.filterTarget) return null;
      return h(Teleport, { to: props.filterTarget }, h('div', { hidden: !isActive.value }, [
        h('div', { class: styles.filterSection }, backendFilterExpanded.value
          ? h(NoteProgramBar, {
            modelValue: dataProgram.value, 'onUpdate:modelValue': value => { dataProgram.value = value; },
            title: '后端筛选', hintText: '', applyText: '执行', resetText: '恢复默认', enableFullText: true,
            helpText: '决定从后端加载哪些节点，点击“执行”后生效并保存；规则按顺序执行，后面的添加/移除/筛选可以覆盖前面的结果。',
            loading: loading.value, onApply: applyDataProgram, onReset: resetDataProgram,
          }) : collapsedFilter('后端筛选', dataProgramSummary.value, [
            h(ElButton, { size: 'small', onClick: expandBackendFilter }, () => '编辑规则'),
            h(ElButton, { size: 'small', type: 'primary', loading: loading.value, onClick: applyDataProgram }, () => '执行'),
          ])),
        h('div', { class: [styles.filterSection, styles.frontFilterSection] }, frontFilterExpanded.value
          ? h(NoteProgramBar, {
            modelValue: viewProgram.value, 'onUpdate:modelValue': value => { viewProgram.value = value; },
            title: '前端筛选', hintText: '', applyText: '即时生效', resetText: '恢复默认',
            helpText: '基于后端筛选的数据源实时筛选并渲染，修改后立即生效并保存。',
            onApply: applyViewProgram, onReset: resetViewProgram,
          }) : collapsedFilter('前端筛选', frontFilterSummary.value, [
            h(ElButton, { size: 'small', onClick: expandFrontFilter }, () => '编辑规则'),
          ])),
      ]));
    }

    return () => h('div', { class: styles.host }, [
      h('div', { ref: target, class: styles.host }),
      renderFilters(),
      batchEditVisible.value ? h(BatchNoteEditDialog, {
        modelValue: true, 'onUpdate:modelValue': value => { batchEditVisible.value = value; },
        noteIds: selectedNoteIds.value, onSaved: handleBatchEditSaved,
      }) : null,
    ]);
  },
});
