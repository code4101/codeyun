import { createApp, h, shallowRef } from 'vue'
import type { NoteNode } from '@/api/notes'
import { toFanxiuPayload } from '@/api/fanxiuNoteHelpers'
import SharedNoteEditor from '@/features/notes/components/SharedNoteEditor.vue'
import type { EditableNotePatch } from '@/features/notes/noteAutoSave'
import { putJsonKeepalive } from '@/utils/keepaliveRequest'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export interface FanxiuNoteEditorProps {
  keepalivePath: string
  keepalivePayload?: (patch: Partial<NoteNode>) => Partial<NoteNode>
  note: NoteNode
  readonly: boolean
  canSave: () => boolean
  save: (note: NoteNode, patch?: EditableNotePatch) => Promise<NoteNode>
  onChange: (note: NoteNode) => void
}

/** The common note editor owns document formats, draft recovery and the gallery. */
export function mountFanxiuNote(host: HTMLElement, initial: FanxiuNoteEditorProps) {
  const props = shallowRef(initial)
  const editor = shallowRef<InstanceType<typeof SharedNoteEditor> | null>(null)
  const app = createApp({ render: () => h(SharedNoteEditor, {
    ref: editor,
    modelValue: props.value.note,
    readonly: props.value.readonly,
    emptyText: '文档加载中...',
    editorLayout: 'flow',
    showPrivateToggle: false,
    lockTitle: true,
    lockNodeType: true,
    lockNoteForm: true,
    onSave: (note, patch) => props.value.save(note, patch),
    onSaveKeepalive: (note, patch) => {
      if (!props.value.canSave()) return
      const payload = patch && Object.keys(patch).length ? patch : note
      putJsonKeepalive(props.value.keepalivePath, toFanxiuPayload(props.value.keepalivePayload?.(payload) ?? payload))
    },
    onChange: note => props.value.onChange(note),
  }) })
  app.mount(host)
  return {
    update(next: FanxiuNoteEditorProps) { props.value = next },
    dispose() {
      // Flush pulls the latest Plate snapshot synchronously. Unmount then lets
      // the shared editor persist that draft and send its keepalive request.
      if (props.value.canSave()) void editor.value?.flush().catch(() => undefined)
      app.unmount()
    },
  }
}
