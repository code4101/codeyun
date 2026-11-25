import { defineComponent, type PropType } from 'vue'
import { useUserStore } from '@/store/userStore'
import ReaderNotesPanel from './ReaderNotesPanel'
import type { ReaderTreeItem } from './readerTree'
import { reactHost } from './vueReaderNavigationHosts'

export default defineComponent({
  props: {
    resourceType: { type: String, required: true }, resourceId: { type: String, required: true },
    bookTitle: { type: String, required: true }, chapterId: { type: String, required: true },
    items: { type: Array as PropType<ReaderTreeItem[]>, required: true }, active: { type: Boolean, default: true },
  },
  setup(props) {
    const user = useUserStore()
    return reactHost(ReaderNotesPanel, () => ({ ...props, owner: user.isAuthenticated ? user.user?.id : undefined,
      items: props.items.map(({ id, title, parentId }) => ({ id, title, parentId })) }))
  },
})
