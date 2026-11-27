import { createElement } from 'react'
import { defineComponent, h, onBeforeUnmount, ref, watchPostEffect } from 'vue'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import { LingnetTranscriptProcess } from './LingnetTranscriptProcess'

/** One root per conversation host keeps large transcripts from accumulating a root per turn. */
export function transcriptProcessView(signal: AbortSignal) {
  const headers = lingnetPortalBatch(signal)

  return defineComponent({
    props: { label: { type: String, required: true }, open: Boolean },
    emits: ['toggle'],
    setup(props, { emit, slots }) {
      const host = ref<HTMLElement>()
      const toggle = () => { if (!signal.aborted) emit('toggle') }
      watchPostEffect(() => {
        if (!host.value || signal.aborted) return
        headers.set(host.value, createElement(LingnetTranscriptProcess, { label: props.label, open: props.open, toggle }))
      })
      onBeforeUnmount(() => { if (host.value) headers.remove(host.value) })
      return () => h('div', { class: ['process', 'lingnet-transcript-process', { open: props.open }] }, [
        h('div', { ref: host, style: 'display: contents' }),
        props.open ? h('div', { class: 'process-body' }, slots.default?.()) : null,
      ])
    },
  })
}
