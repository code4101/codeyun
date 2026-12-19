import React, { forwardRef, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { plateFrameUrl } from './plateFrame'
import { mountPlateFrame, plateEditorNotReady, type PlateEditorEvents, type PlateEditorHandle, type PlateEditorOptions } from './plateFrameController'
import { createUuid } from '@/utils/randomId'
import './plateEditor.css'

export type { PlateEditorHandle } from './plateFrameController'
export interface PlateEditorProps extends PlateEditorOptions, PlateEditorEvents {
  className?: string
}

/** The caller supplies document identity and saves; this surface owns the editor frame. */
export const PlateEditor = forwardRef<PlateEditorHandle, PlateEditorProps>(function PlateEditor(props, ref) {
  const latest = useRef(props)
  const frame = useRef<HTMLIFrameElement>(null)
  const controller = useRef<ReturnType<typeof mountPlateFrame> | null>(null)
  const focusPending = useRef(false)
  const [session] = useState(() => createUuid())
  const [presented, setPresented] = useState(false)
  const [error, setError] = useState('')
  const [imageError, setImageError] = useState('')

  useLayoutEffect(() => {
    latest.current = props
    controller.current?.update(props)
  })

  useLayoutEffect(() => {
    const element = frame.current
    if (!element) return
    const editor = mountPlateFrame(element, session, { ...latest.current, autoFocus: latest.current.autoFocus || focusPending.current }, {
      onModelValueChange: value => latest.current.onModelValueChange?.(value),
      onChange: value => latest.current.onChange?.(value),
      onScopedChange: (key, value) => latest.current.onScopedChange?.(key, value),
      onSave: () => latest.current.onSave?.(),
      onCancel: () => latest.current.onCancel?.(),
      onReady: root => { setPresented(true); latest.current.onReady?.(root) },
      onError: message => { setError(message); latest.current.onError?.(message) },
      onImageUploadError: message => {
        if (latest.current.onImageUploadError) latest.current.onImageUploadError(message)
        else setImageError(message)
      },
      onPendingImagesChange: count => {
        if (count) setImageError('')
        latest.current.onPendingImagesChange?.(count)
      },
    })
    controller.current = editor
    return () => { editor.dispose(); controller.current = null }
  }, [session])

  useImperativeHandle(ref, () => ({
    captureSnapshot() { controller.current?.captureSnapshot() },
    async flush() { await controller.current?.flush() },
    async organize() {
      if (!controller.current) throw new Error('请先打开可编辑的 Plate 正文')
      return controller.current.organize()
    },
    focus() {
      if (controller.current) controller.current.focus()
      else focusPending.current = true
    },
    getMarkdown() {
      if (!controller.current) throw new Error(plateEditorNotReady)
      return controller.current.getMarkdown()
    },
    snapshotMarkdown: () => controller.current?.snapshotMarkdown(),
    get pendingImages() { return controller.current?.pendingImages ?? 0 },
    async waitForImages() { await controller.current?.waitForImages() },
  }), [])

  const message = (props.onError ? '' : error) || imageError
  return <div className={props.className ? `plate-body-editor ${props.className}` : 'plate-body-editor'}>
    {message && <div role="alert" className="plate-error">{message}</div>}
    <iframe ref={frame} src={plateFrameUrl(session)} title="Plate 正文编辑器" className={error || !presented ? 'blocked' : undefined}
      aria-busy={!presented} allow="clipboard-read; clipboard-write" />
  </div>
})
