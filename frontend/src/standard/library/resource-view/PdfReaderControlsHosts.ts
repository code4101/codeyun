import { defineComponent, type PropType } from 'vue'
import { reactHost } from '../library/vueReaderNavigationHosts'
import { PdfReaderToolbar, type PdfToolbarActions, type PdfToolbarState } from './PdfReaderToolbar'
import { PdfShareDialog } from './PdfShareDialog'

export const PdfReaderToolbarHost = defineComponent({
  props: {
    state: { type: Object as PropType<PdfToolbarState>, required: true },
    actions: { type: Object as PropType<PdfToolbarActions>, required: true },
  },
  setup(props) {
    return reactHost(PdfReaderToolbar, () => ({ state: props.state, actions: props.actions }))
  },
})

export const PdfShareDialogHost = defineComponent({
  props: { documentId: { type: Number, required: true } },
  emits: { close: () => true },
  setup(props, { emit }) {
    return reactHost(PdfShareDialog, () => ({ documentId: props.documentId, onClose: () => emit('close') }))
  },
})
