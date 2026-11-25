import { useVueNoteTypePalette } from '@/features/notes/useVueNoteTypePalette'
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { computed, defineComponent, h, onBeforeUnmount, onMounted, ref, shallowRef, watchEffect, type PropType } from 'vue'
import { buildScanNoteProgramRequest, createIncludeAllProgram, useNoteStore } from '@/api/notes'
import { ensureNoteTypePaletteLoaded, getNodeTheme, getNodeTypeConfig, getNoteFormConfig } from '@/features/notes/nodeConfig'
import { useNoteDetailsSource } from './noteDetailsWorkspace'
import { TimelineNotes, type TimelineAxisCount, type TimelineGroupBy, type TimelinePresentation } from './TimelineNotes'
import styles from './timelineNotes.module.css'

/** Keeps the shared diary session and details tool attached to one React timeline. */
export default defineComponent({
  inheritAttrs: false,
  props: {
    tabId: { type: String, required: true },
    active: { type: Boolean, default: true },
    lifecycleSignal: Object as PropType<AbortSignal>,
  },
  setup(props) {
    const palette = useVueNoteTypePalette()
    const store = useNoteStore()
    const tabLifetime = new AbortController()
    const signal = props.lifecycleSignal ? AbortSignal.any([tabLifetime.signal, props.lifecycleSignal]) : tabLifetime.signal
    const target = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    const selected = ref('')
    const loading = ref(false)
    const failed = ref(false)
    const ready = ref(false)
    const total = ref(0)
    const saved = store.getTabSession(props.tabId)?.viewState
    const axisCount = ref<TimelineAxisCount>(saved?.timelineAxisCount === 2 || saved?.timelineAxisCount === 3 ? saved.timelineAxisCount : 1)
    const groupBy = ref<TimelineGroupBy>(saved?.timelineGroupBy === 'form' ? 'form' : 'category')
    const detailsTool = useNoteDetailsSource(props.tabId, { noteId: selected, remove: () => { selected.value = '' } })
    const notes = computed(() => store.getTabNotes(props.tabId).filter(note => Number.isFinite(note.start_at)))

    function selectNote(id: string) {
      if (!props.active || signal.aborted) return
      selected.value = id
      detailsTool.open()
    }
    function setPreferences(count: TimelineAxisCount, group: TimelineGroupBy) {
      axisCount.value = count
      groupBy.value = group
      store.updateTabViewState(props.tabId, { timelineAxisCount: count, timelineGroupBy: group })
    }

    async function reload() {
      if (loading.value || signal.aborted) return
      loading.value = true
      failed.value = false
      try {
        const result = await store.queryNoteProgramForTab(props.tabId, buildScanNoteProgramRequest(createIncludeAllProgram(), {
          limit: 50000, order_by: 'start_at', order_desc: true, include_edges: false, include_custom_fields: false,
        }), { signal })
        if (signal.aborted) return
        if (!result) { failed.value = true; return }
        total.value = result.data.total_nodes
        ready.value = true
      } catch {
        if (!signal.aborted) failed.value = true
      } finally {
        if (!signal.aborted) loading.value = false
      }
    }

    const presentation: TimelinePresentation = {
      color: note => getNodeTheme(note.node_type, note.color, note.note_types).baseColor,
      groupLabel: (group, key) => group === 'form' ? getNoteFormConfig(key).label : getNodeTypeConfig(key).label,
    }
    watchEffect(() => {
      if (!target.value || signal.aborted) return
      // Refresh colors after palette changes, while resolving only visible cards.
      void palette.value
      root ??= createRoot(target.value)
      root.render(createElement(TimelineNotes, {
        notes: notes.value, selected: selected.value, loading: loading.value,
        failed: failed.value, ready: ready.value, total: total.value,
        axisCount: axisCount.value, groupBy: groupBy.value, presentation,
        onPreferences: setPreferences, onSelect: selectNote, onReload: reload,
      }))
    }, { flush: 'post' })
    onMounted(() => {
      if (signal.aborted) return
      void ensureNoteTypePaletteLoaded().catch(() => {})
      void reload()
    })
    onBeforeUnmount(() => { tabLifetime.abort(); root?.unmount() })
    return () => h('div', { ref: target, class: styles.host })
  },
})
