import { defineComponent } from 'vue'
import { reactHost } from '../library/vueReaderNavigationHosts'
import { PdfBookOcrControl } from './PdfBookOcrControl'

export default defineComponent({
  props: {
    pdfId: { type: Number, required: true },
    revision: { type: String, required: true },
    active: Boolean,
    canControl: Boolean,
  },
  setup(props) {
    return reactHost(PdfBookOcrControl, () => ({ ...props }))
  },
})
