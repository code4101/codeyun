import { defineComponent, onBeforeUnmount, shallowRef, type PropType } from 'vue'
import { useUserStore } from '@/store/userStore'
import { reactHost } from '../library/vueReaderNavigationHosts'
import type { Dimensions } from './PdfRenderedPage'
import { PdfContinuousViewport, PdfFacingViewport, PdfSingleViewport } from './PdfViewports'
import type { PdfReaderDocument } from './pdfSegmentDocument'

const pageProps = {
  pdfId: { type: Number, required: true as const },
  page: { type: Number, required: true as const },
  revision: { type: String, required: true as const },
}
const textEvents = { 'text-ready': (_root: HTMLElement | null) => true }
const renderEvents = { ...textEvents, scale: (_percent: number) => true, 'load-error': (_reason: unknown) => true }

export const PdfContinuousReaderHost = defineComponent({
  props: {
    ...pageProps,
    document: { type: Object as PropType<PdfReaderDocument | null>, default: null },
    start: { type: Number, required: true },
    end: { type: Number, required: true },
    zoom: { type: String, required: true },
    cropEnabled: Boolean,
    pageSize: Object as PropType<Dimensions>,
  },
  emits: { ...renderEvents, page: (_page: number) => true },
  setup(props, { emit, expose }) {
    const user = useUserStore()
    const scrollRequest = shallowRef<{ page: number } | null>(null)
    expose({ scrollToPage: (page: number) => { scrollRequest.value = { page } } })
    return reactHost(PdfContinuousViewport, () => ({
      ...props, source: props.document, scrollRequest: scrollRequest.value, canPreview: Boolean(user.user?.id),
      ownerId: user.user?.id,
      onPage: page => emit('page', page),
      onTextReady: root => emit('text-ready', root),
      onScale: percent => emit('scale', percent),
      onLoadError: reason => emit('load-error', reason),
    }))
  },
})

export const PdfFacingPagesHost = defineComponent({
  props: { ...pageProps, document: { type: Object as PropType<PdfReaderDocument | null>, default: null },
    total: { type: Number, required: true }, cropEnabled: Boolean, canPreview: Boolean },
  emits: renderEvents,
  setup(props, { emit }) {
    const user = useUserStore()
    return reactHost(PdfFacingViewport, () => ({
      ...props, source: props.document, ownerId: user.user?.id,
      onTextReady: root => emit('text-ready', root), onScale: percent => emit('scale', percent),
      onLoadError: reason => emit('load-error', reason),
    }))
  },
})

export const PdfSinglePageHost = defineComponent({
  props: { ...pageProps, document: { type: Object as PropType<PdfReaderDocument | null>, default: null },
    cropEnabled: Boolean, canPreview: Boolean, preferOcr: Boolean },
  emits: { ...renderEvents, rendering: (_busy: boolean) => true, rendered: (_page: number) => true },
  setup(props, { emit }) {
    onBeforeUnmount(() => emit('rendering', false))
    const user = useUserStore()
    return reactHost(PdfSingleViewport, () => ({
      ...props, source: props.document, ownerId: user.user?.id,
      onTextReady: root => emit('text-ready', root), onScale: percent => emit('scale', percent),
      onLoadError: reason => emit('load-error', reason), onRendering: busy => emit('rendering', busy),
      onRendered: page => emit('rendered', page),
    }))
  },
})
