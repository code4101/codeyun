import DOMPurify from 'dompurify'
import { onScopeDispose, reactive } from 'vue'
import api from '@/api'

const endpoint = '/admin/author-resume/images'
const privateImageUrl = /^\/api\/admin\/author-resume\/images\/[0-9a-f]{64}\.(?:jpeg|png|webp|gif)$/

export async function uploadResumeImage(file: File, signal: AbortSignal): Promise<string> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await api.post<{ url: string }>(endpoint, form, { signal })
  return data.url
}

/** Markdown keeps persistent paths; the browser uses authenticated, temporary blob URLs. */
export function useResumeImages(onLoad: () => void) {
  const urls = reactive(new Map<string, string>())
  const requests = new Map<string, AbortController>()
  onScopeDispose(() => {
    requests.forEach(request => request.abort())
    urls.forEach(url => URL.revokeObjectURL(url))
  })

  function rewrite(html: string, visit: (image: HTMLImageElement, src: string) => void): string {
    if (!html.includes('/author-resume/images/')) return html
    const template = document.createElement('template')
    template.innerHTML = html
    for (const image of template.content.querySelectorAll('img')) {
      const src = image.getAttribute('src') ?? ''
      if (privateImageUrl.test(src)) visit(image, src)
    }
    return template.innerHTML
  }

  function sync(html: string, draftHtml: string) {
    const paths = new Set<string>()
    rewrite(html, (_, path) => paths.add(path))
    rewrite(draftHtml, (_, path) => paths.add(path))
    for (const [path, request] of requests) {
      if (paths.has(path)) continue
      request.abort()
      requests.delete(path)
    }
    for (const [path, url] of urls) {
      if (paths.has(path)) continue
      URL.revokeObjectURL(url)
      urls.delete(path)
    }
    for (const path of paths) {
      if (requests.has(path) || urls.has(path)) continue
      const request = new AbortController()
      requests.set(path, request)
      void api.get<Blob>(path.slice('/api'.length), { signal: request.signal, responseType: 'blob' })
        .then(({ data }) => {
          if (!request.signal.aborted) {
            urls.set(path, URL.createObjectURL(data))
            onLoad()
          }
        })
        .catch(() => {})
        .finally(() => {
          if (requests.get(path) === request) requests.delete(path)
        })
    }
  }

  function display(html: string) {
    return rewrite(html, (image, path) => {
      const url = urls.get(path)
      image.removeAttribute('srcset')
      if (url) image.src = url
      else image.removeAttribute('src')
    })
  }

  return { sync, display, preview: (html: string) => display(DOMPurify.sanitize(html)) }
}
