import { defineComponent, type PropType } from 'vue'
import { reactHost } from '../library/vueReaderNavigationHosts'
import { PdfPageFind, type PageFindRequest } from './PdfPageFind'

export default defineComponent({
  props: {
    surface: { type: Object as PropType<{ root: HTMLElement } | null>, default: null },
    enabled: Boolean,
    active: Boolean,
    continuous: Boolean,
    request: { type: Object as PropType<PageFindRequest | null>, default: null },
  },
  setup(props) {
    return reactHost(PdfPageFind, () => ({ ...props }))
  },
})
