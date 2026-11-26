import './galleryMessage.css'

/** Use the active dialog so notifications stay visible in the browser's top layer. */
export function showGalleryMessage(type: 'error' | 'info' | 'success' | 'warning', message: string) {
  const target = document.querySelector('dialog[data-gallery-original-dialog][open]')
    ?? document.querySelector('dialog[data-gallery-preview-dialog][open]')
    ?? document.querySelector('dialog[data-gallery-message-target][open]')
    ?? document.body
  target.querySelector(':scope > .codeyun-gallery-message')?.remove()
  const notice = document.createElement('div')
  notice.className = 'codeyun-gallery-message'
  notice.dataset.tone = type
  notice.setAttribute('role', type === 'error' ? 'alert' : 'status')
  notice.textContent = message
  target.append(notice)
  window.setTimeout(() => notice.remove(), 3000)
}
