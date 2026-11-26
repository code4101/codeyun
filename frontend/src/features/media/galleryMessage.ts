import { ElMessage } from 'element-plus'

/** Keep feedback visible when the preview sits in the browser's top layer. */
export function showGalleryMessage(type: 'error' | 'info' | 'success', message: string) {
  const appendTo = document.querySelector<HTMLElement>('dialog[data-gallery-original-dialog][open]')
    ?? document.querySelector<HTMLElement>('dialog[data-gallery-preview-dialog][open]')
  ElMessage({ type, message, ...(appendTo ? { appendTo } : {}) })
}
