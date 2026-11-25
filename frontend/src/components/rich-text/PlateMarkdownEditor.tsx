import React, { forwardRef, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { isPlateFrameMessage, plateFrameTheme, plateFrameUrl, postPlateFrame, type PlateFrameWindow } from './plateFrame'
import { imageUploadFailureMessage } from './plateImageUpload'
import './plateMarkdownEditor.css'

interface Props {
  initialMarkdown: string
  imagePreviews: Record<string, string>
  uploadImage: (dataUrl: string) => Promise<string>
  onReady: (root: HTMLElement) => void
  onError: (message: string) => void
  onSave: () => void
  onCancel: () => void
}

export interface PlateMarkdownHandle { getMarkdown: () => string }
const loadId = 1

/** One editable Markdown draft per mount, using the same Plate runtime as PlateEditor.vue. */
export const PlateMarkdownEditor = forwardRef<PlateMarkdownHandle, Props>(function PlateMarkdownEditor(props, ref) {
  const latest = useRef(props)
  const frame = useRef<HTMLIFrameElement>(null)
  const [session] = useState(() => crypto.randomUUID())
  const [presented, setPresented] = useState(false)
  const ready = useRef(false)

  useImperativeHandle(ref, () => ({
    getMarkdown() {
      const source = frame.current?.contentWindow as PlateFrameWindow | null
      const snapshot = source?.codeyunPlateSnapshot?.(session)
      if (snapshot?.loadId !== loadId || typeof snapshot.markdown !== 'string') throw new Error('正文编辑器尚未就绪')
      return snapshot.markdown
    },
  }), [session])

  useLayoutEffect(() => { latest.current = props })
  useLayoutEffect(() => {
    if (ready.current) postPlateFrame(frame.current, session, 'image-previews', props.imagePreviews)
  }, [props.imagePreviews, session])

  useLayoutEffect(() => {
    const element = frame.current
    if (!element) return
    const lifetime = new AbortController()
    const post = (type: string, payload?: unknown, id?: string) => {
      if (!lifetime.signal.aborted) postPlateFrame(element, session, type, payload, id)
    }
    const syncTheme = () => { if (ready.current) post('theme', plateFrameTheme(element)) }
    const timeout = setTimeout(() => latest.current.onError('Plate 编辑器尚未就绪，请刷新重试'), 45000)

    async function onMessage(event: MessageEvent) {
      if (!isPlateFrameMessage(element, session, event)) return
      const message = event.data
      switch (message.type) {
        case 'ready':
          ready.current = true
          syncTheme()
          post('image-previews', latest.current.imagePreviews)
          post('load', { markdown: latest.current.initialMarkdown, loadId, hideToolbar: true, baseUrl: location.href })
          break
        case 'presented': {
          if (message.payload?.loadId !== loadId) break
          const root = element?.contentDocument?.querySelector<HTMLElement>('[data-slate-editor="true"]')
          if (!root) break
          clearTimeout(timeout)
          setPresented(true)
          latest.current.onReady(root)
          break
        }
        case 'save-markdown': latest.current.onSave(); break
        case 'cancel-markdown': latest.current.onCancel(); break
        case 'agent-capability-request': post('agent-capability', { canSubmit: false }); break
        case 'upload-image': {
          try {
            const url = await latest.current.uploadImage(String(message.payload?.dataUrl ?? ''))
            post('image-uploaded', { url }, message.id)
          } catch (reason) {
            post('image-uploaded', { error: reason instanceof Error ? reason.message : String(reason) }, message.id)
          }
          break
        }
        case 'image-upload-failed': latest.current.onError(imageUploadFailureMessage(message.payload?.reason)); break
        case 'error': clearTimeout(timeout); latest.current.onError(String(message.payload?.message)); break
      }
    }
    window.addEventListener('message', onMessage)
    const themeObserver = new MutationObserver(syncTheme)
    for (let ancestor: HTMLElement | null = element; ancestor; ancestor = ancestor.parentElement) {
      themeObserver.observe(ancestor, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
    }
    return () => {
      lifetime.abort()
      ready.current = false
      clearTimeout(timeout)
      themeObserver.disconnect()
      window.removeEventListener('message', onMessage)
    }
  }, [session])

  return <div className="plate-markdown-editor">
    <iframe title="Plate 正文编辑器" src={plateFrameUrl(session)} ref={frame} aria-busy={!presented}
      allow="clipboard-read; clipboard-write" />
  </div>
})
