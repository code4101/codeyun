import React, { forwardRef, useState } from 'react'
import { PlateEditor, type PlateEditorHandle } from './PlateEditor'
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

export type PlateMarkdownHandle = Pick<PlateEditorHandle, 'getMarkdown'>

/** The resume card owns one editable Markdown draft per mount. */
export const PlateMarkdownEditor = forwardRef<PlateMarkdownHandle, Props>(function PlateMarkdownEditor(props, ref) {
  const [initialMarkdown] = useState(() => props.initialMarkdown)
  return <PlateEditor ref={ref} className="plate-markdown-editor" modelValue={initialMarkdown} markdown hideToolbar
    imagePreviews={props.imagePreviews} imageUploader={props.uploadImage} onReady={props.onReady}
    onError={props.onError} onImageUploadError={props.onError} onSave={props.onSave} onCancel={props.onCancel} />
})
