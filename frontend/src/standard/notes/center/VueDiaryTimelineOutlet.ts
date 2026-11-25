import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { useNoteStore } from '@/api/notes'
import type { DiaryTimelineProps } from './DiaryTimelineView'
import type { NoteDetailsState } from './noteDetailsState'

export interface DiaryTimelineOutlet {
  target: HTMLElement
  props: DiaryTimelineProps
}

/** Supplies the timeline's DOM target and observes the existing Vue cache adapter. */
export const VueDiaryTimelineOutlet = defineComponent({
  props: {
    tabId: { type: String, required: true },
    details: { type: Object as PropType<NoteDetailsState>, required: true },
    lifecycleSignal: Object as PropType<AbortSignal>,
    publish: { type: Function as PropType<(id: string, outlet?: DiaryTimelineOutlet) => void>, required: true },
  },
  setup(props) {
    const repository = useNoteStore()
    const target = shallowRef<HTMLElement | null>(null)
    const saved = repository.getTabSession(props.tabId)?.viewState
    const initialAxisCount = saved?.timelineAxisCount === 2 || saved?.timelineAxisCount === 3 ? saved.timelineAxisCount : 1
    const initialGroupBy = saved?.timelineGroupBy === 'form' ? 'form' : 'category'
    watchEffect(() => {
      if (target.value && !props.lifecycleSignal?.aborted) props.publish(props.tabId, {
        target: target.value,
        props: {
          tabId: props.tabId, notes: repository.getTabNotes(props.tabId), details: props.details,
          signal: props.lifecycleSignal, repository, initialAxisCount, initialGroupBy,
        },
      })
    }, { flush: 'post' })
    onBeforeUnmount(() => props.publish(props.tabId))
    return () => h('div', { ref: target, class: 'diary-timeline-outlet' })
  },
})
