import { defineComponent, type PropType } from 'vue'
import type { QaSource, ReadingQuestion } from '@/api/libraryQa'
import { useUserStore } from '@/store/userStore'
import ReaderQaPanel from './ReaderQaPanel'
import { reactHost } from './vueReaderNavigationHosts'

/** Keep the Vue reader slots compatible while React owns the tool view and its session. */
export default defineComponent({
  props: {
    resourceType: { type: String as PropType<ReadingQuestion['resource_type']>, required: true },
    resourceId: { type: String, required: true }, bookTitle: { type: String, required: true },
    chapterId: String, chapterTitle: String, page: Number, bookshelfId: String,
  },
  emits: { navigate: (_source: QaSource) => true },
  setup(props, { emit }) {
    const user = useUserStore()
    const navigate = (source: QaSource) => emit('navigate', source)
    return reactHost(ReaderQaPanel, () => ({ ...props, owner: user.isAuthenticated ? user.user?.id : undefined, navigate }))
  },
})
