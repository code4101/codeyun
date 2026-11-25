import { computed, defineComponent, type PropType } from 'vue'
import type { PdfOutlineEntry } from '@/api/pdfDocuments'
import { libraryReaderThemeClass } from '@/features/reader/readerTheme'
import { reactHost } from '../library/vueReaderNavigationHosts'
import { PdfOutlinePanel } from './PdfOutlinePanel'

export default defineComponent({
  props: {
    entries: { type: Array as PropType<PdfOutlineEntry[]>, required: true },
    currentPage: { type: Number, required: true },
    pageCount: { type: Number, required: true },
    outlineLevel: { type: Number, default: 0 },
    splitLevel: Number,
    canEdit: Boolean,
    busy: Boolean,
    error: { type: String, default: '' },
    save: { type: Function as PropType<(entries: PdfOutlineEntry[]) => Promise<void>>, required: true },
  },
  emits: {
    'update:outlineLevel': (_level: number) => true,
    'select-section': (_id: string) => true,
    'search-section': (_id: string) => true,
    reload: () => true,
  },
  setup(props, { emit }) {
    const entries = computed(() => props.entries.map(entry => ({ ...entry })))
    return reactHost(PdfOutlinePanel, () => ({
      ...props, entries: entries.value, themeClass: libraryReaderThemeClass.value,
      onSave: props.save, onLevel: level => emit('update:outlineLevel', level), onReload: () => emit('reload'),
      onSelect: id => emit('select-section', id), onSearch: id => emit('search-section', id),
    }))
  },
})
