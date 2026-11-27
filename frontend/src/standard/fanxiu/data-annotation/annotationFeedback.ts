type NoticeKind = 'success' | 'warning' | 'info' | 'error'
type Dismissal = 'cancel' | 'close'

export interface HelpSection {
  title: string
  lines: string[]
}

type DialogOptions = {
  warning?: boolean
  danger?: boolean
  confirmText?: string
  cancelText?: string
}

type DialogRequest =
  | ({ kind: 'confirm'; title: string; message: string } & DialogOptions)
  | ({ kind: 'prompt'; title: string; message: string; initialValue: string; validate?: (value: string) => string } & DialogOptions)
  | { kind: 'help'; title: string; sections: HelpSection[]; confirmText: string }

type PendingDialog = {
  id: number
  request: DialogRequest
  accept(value?: string): void
  dismiss(reason: Dismissal): void
}

export interface AnnotationFeedbackSnapshot {
  dialog: PendingDialog | null
  notices: ReadonlyArray<{ id: number; kind: NoticeKind; text: string; target?: HTMLElement }>
}

export function createAnnotationFeedback(signal: AbortSignal, publish: (snapshot: AnnotationFeedbackSnapshot | null) => void) {
  let nextId = 0
  const dialogs: PendingDialog[] = []
  let notices: AnnotationFeedbackSnapshot['notices'] = []
  const timers = new Map<number, ReturnType<typeof setTimeout>>()

  const update = () => publish(dialogs.length || notices.length ? { dialog: dialogs[0] ?? null, notices } : null)

  function showNotice(kind: NoticeKind, text: string, target?: HTMLElement) {
    if (signal.aborted) return
    const id = ++nextId
    notices = [...notices, { id, kind, text, target }]
    timers.set(id, setTimeout(() => {
      timers.delete(id)
      notices = notices.filter(item => item.id !== id)
      update()
    }, 3000))
    update()
  }

  function showDialog(request: DialogRequest) {
    return new Promise<string>((resolve, reject) => {
      signal.throwIfAborted()
      const id = ++nextId
      function finish(action: () => void) {
        if (dialogs[0]?.id !== id) return
        dialogs.shift()
        action()
        if (!signal.aborted) update()
      }
      dialogs.push({
        id, request,
        accept: (value = '') => finish(() => resolve(value)),
        dismiss: reason => finish(() => reject(reason)),
      })
      update()
    }).then(value => {
      signal.throwIfAborted()
      return value
    })
  }

  signal.addEventListener('abort', () => {
    for (const timer of timers.values()) clearTimeout(timer)
    timers.clear()
    notices = []
    while (dialogs.length) dialogs[0].dismiss('close')
  }, { once: true })

  return {
    notice: {
      error: (text: string, target?: HTMLElement) => showNotice('error', text, target),
      warning: (text: string, target?: HTMLElement) => showNotice('warning', text, target),
      info: (text: string, target?: HTMLElement) => showNotice('info', text, target),
      success: (text: string, target?: HTMLElement) => showNotice('success', text, target),
    },
    dialog: {
      confirm: (message: string, title: string, options: DialogOptions = {}) =>
        showDialog({ kind: 'confirm', message, title, ...options }),
      prompt: (message: string, title: string, options: DialogOptions & {
        initialValue: string; validate?: (value: string) => string
      }) => showDialog({ kind: 'prompt', message, title, ...options }),
      help: (title: string, sections: HelpSection[]) =>
        showDialog({ kind: 'help', title, sections, confirmText: '知道了' }),
    },
  }
}

export type AnnotationFeedback = ReturnType<typeof createAnnotationFeedback>
