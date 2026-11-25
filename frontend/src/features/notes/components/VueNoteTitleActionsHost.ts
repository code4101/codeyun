import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect } from 'vue'
import { NoteTitleActions } from './NoteTitleActions'

export const VueNoteTitleActionsHost = defineComponent({
  props: {
    readonly: Boolean,
    compact: Boolean,
    docHref: String,
    showDocLink: { type: Boolean, default: true },
    showShare: { type: Boolean, default: true },
    canShare: { type: Boolean, default: true },
    showCopy: { type: Boolean, default: true },
    canCopy: { type: Boolean, default: true },
    showDelete: { type: Boolean, default: true },
    canDelete: { type: Boolean, default: true },
  },
  emits: ['share', 'copy', 'delete'],
  setup(props, { emit }) {
    const host = shallowRef<HTMLDivElement | null>(null)
    let root: Root | undefined
    const onShare = () => { emit('share') }
    const onCopy = () => { emit('copy') }
    const onDelete = () => { emit('delete') }

    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(NoteTitleActions, { ...props, onShare, onCopy, onDelete }))
    }, { flush: 'post' })
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
