import { defineComponent, nextTick, onBeforeUnmount, type PropType } from 'vue'
import type { PdfOutlineEntry } from '@/api/pdfDocuments'
import { reactHost } from '../library/vueReaderNavigationHosts'
import { PdfSectionReader } from './PdfSectionReader'
import type { PdfSectionReaderHandle } from './pdfSectionReaderController'

export default defineComponent({
  props: {
    pdfId: { type: Number, required: true },
    page: { type: Number, required: true },
    total: { type: Number, required: true },
    entries: { type: Array as PropType<PdfOutlineEntry[]>, required: true },
    outlineIds: { type: Array as PropType<string[]>, required: true },
    scopeId: { type: String, required: true },
    active: Boolean,
    revision: { type: String, required: true },
    continuous: Boolean,
  },
  emits: {
    source: (_page: number) => true,
    location: (_id: string, _page: number) => true,
    'text-ready': (_root: HTMLElement | null) => true,
  },
  setup(props, { emit, expose }) {
    let handle: PdfSectionReaderHandle | undefined
    let requested = 0
    let committed = -1
    let disposed = false
    let finish = () => {}
    let ready = new Promise<void>(resolve => { finish = resolve })

    async function connected() {
      // A Vue tick only installs the React props. Wait for React to commit them before navigating.
      await nextTick()
      while (!disposed && committed !== requested) await ready
      return disposed ? undefined : handle
    }

    const commands: PdfSectionReaderHandle = {
      async scrollToPage(page, title) { await (await connected())?.scrollToPage(page, title) },
      async scrollToSection(id) { await (await connected())?.scrollToSection(id) },
      scrollByLine(direction) { void connected().then(reader => reader?.scrollByLine(direction)) },
    }
    expose(commands)
    onBeforeUnmount(() => { disposed = true; finish() })

    return reactHost(PdfSectionReader, () => {
      const version = ++requested
      finish()
      ready = new Promise<void>(resolve => { finish = resolve })
      return {
        ...props,
        entries: props.entries.map(entry => ({ ...entry })),
        outlineIds: [...props.outlineIds],
        onSource: page => emit('source', page),
        onLocation: (id, page) => emit('location', id, page),
        onTextReady: root => emit('text-ready', root),
        onReady: reader => {
          if (disposed || version !== requested) return
          handle = reader
          committed = version
          finish()
        },
      }
    })
  },
})
