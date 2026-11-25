import { defineComponent, h, onBeforeUnmount, onMounted, ref, watch, type PropType } from 'vue'
import type { LibraryAnnotation } from '@/api/libraryAnnotations'
import type { RichTextDocument, RichTextSelection } from '@/components/rich-text/document'
import { mountRichTextDocumentReader } from './mountRichTextDocumentReader'

/** Bridge for the remaining Vue workspaces. The document and selection UI are owned by the DOM reader. */
export default defineComponent({
  props: {
    document: { type: [Object, null] as PropType<RichTextDocument | null>, required: true },
    annotations: { type: Array as PropType<LibraryAnnotation[]>, default: () => [] },
    anchorText: { type: String, default: '' },
    editable: { type: Boolean, default: false },
  },
  emits: {
    'link-activate': (_payload: { href: string; event: MouseEvent }) => true,
    'annotation-create': (_payload: { selection: RichTextSelection; withComment: boolean }) => true,
    'annotation-activate': (_annotation: LibraryAnnotation) => true,
    'annotation-delete': (_annotation: LibraryAnnotation) => true,
    'content-change': (_html: string) => true,
  },
  setup(props, { emit }) {
    const host = ref<HTMLElement | null>(null)
    let reader: ReturnType<typeof mountRichTextDocumentReader> | undefined
    onMounted(() => {
      if (!host.value) return
      reader = mountRichTextDocumentReader(host.value, {
        linkActivate: payload => emit('link-activate', payload),
        annotationCreate: payload => emit('annotation-create', payload),
        annotationActivate: annotation => emit('annotation-activate', annotation),
        annotationDelete: annotation => emit('annotation-delete', annotation),
        contentChange: html => emit('content-change', html),
      })
      reader.update(props)
    })
    watch(props, () => reader?.update(props), { deep: true, flush: 'post' })
    onBeforeUnmount(() => { reader?.dispose(); reader = undefined })
    return () => h('div', { ref: host, class: 'rich-text-reader-shell' })
  },
})
