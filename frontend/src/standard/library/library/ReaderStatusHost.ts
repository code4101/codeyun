import { defineComponent } from 'vue'
import { ReaderStatus } from './ReaderStatus'
import { reactHost } from './vueReaderNavigationHosts'

export default defineComponent({
  props: { message: { type: String, required: true }, error: Boolean, retry: Boolean },
  emits: { retry: () => true },
  setup(props, { emit }) {
    const retry = () => emit('retry')
    return reactHost(ReaderStatus, () => ({ message: props.message, error: props.error, onRetry: props.retry ? retry : undefined }))
  },
})
