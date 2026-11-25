import { defineComponent, type PropType } from 'vue'
import type { PdfOutlineEntry } from '@/api/pdfDocuments'
import { reactHost } from '../library/vueReaderNavigationHosts'
import { PdfBookSearch } from './PdfBookSearch'
import type { SearchScope, SearchTarget } from './usePdfBookSearch'

export default defineComponent({
  props: {
    pdfId: { type: Number, required: true },
    scope: { type: Object as PropType<SearchScope | null>, default: null },
    outline: Array as PropType<PdfOutlineEntry[]>,
  },
  emits: {
    navigate: (_hit: SearchTarget) => true,
    clearScope: () => true,
    selectEntry: (_id: string) => true,
  },
  setup(props, { emit }) {
    return reactHost(PdfBookSearch, () => ({
      pdfId: props.pdfId,
      scope: props.scope && { ...props.scope },
      outline: props.outline?.map(entry => ({ ...entry })),
      onNavigate: hit => emit('navigate', hit),
      onClearScope: () => emit('clearScope'),
      onSelectEntry: id => emit('selectEntry', id),
    }))
  },
})
