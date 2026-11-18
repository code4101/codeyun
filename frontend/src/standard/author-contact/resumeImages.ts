import { computed, onScopeDispose, reactive } from 'vue'
import api from '@/api'

const endpoint = '/admin/author-resume/images'
const privateImageUrl = /^\/api\/admin\/author-resume\/images\/[0-9a-f]{64}\.(?:jpeg|png|webp|gif)$/
const latexPageUrl = /^\/api\/admin\/author-resume\/latex\/(?:2015|2017|later)\/pages\/[1-9][0-9]*$/

export async function postResumeImage(form: FormData, signal: AbortSignal): Promise<string> {
  const { data } = await api.post<{ url: string }>(endpoint, form, { signal })
  return data.url
}

/** Markdown keeps persistent paths; the browser uses authenticated, temporary blob URLs. */
export function useResumeImages() {
  const urls = reactive(new Map<string, string>())
  const requests = new Map<string, AbortController>()
  onScopeDispose(() => {
    requests.forEach(request => request.abort())
    urls.forEach(url => URL.revokeObjectURL(url))
  })

  function rewrite(html: string, visit: (image: HTMLImageElement, src: string) => void): string {
    if (!html.includes('/api/admin/author-resume/')) return html
    const template = document.createElement('template')
    template.innerHTML = html
    for (const image of template.content.querySelectorAll('img')) {
      const src = image.getAttribute('src') ?? ''
      if (privateImageUrl.test(src) || latexPageUrl.test(src)) visit(image, src)
    }
    return template.innerHTML
  }

  function sync(html: string, loadLatex: boolean) {
    const paths = new Set<string>()
    rewrite(html, (_, path) => {
      if (loadLatex || !latexPageUrl.test(path)) paths.add(path)
    })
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
      const resource = path.slice('/api'.length)
      void api.get<Blob>(latexPageUrl.test(path) ? `${resource}?size=preview` : resource,
        { signal: request.signal, responseType: 'blob' })
        .then(({ data }) => {
          if (!request.signal.aborted) {
            urls.set(path, URL.createObjectURL(data))
          }
        })
        .catch(() => {})
        .finally(() => {
          if (requests.get(path) === request) requests.delete(path)
        })
    }
  }

  function display(html: string, interactive = true) {
    return rewrite(html, (image, path) => {
      const url = urls.get(path)
      image.removeAttribute('srcset')
      if (url) image.src = url
      else image.removeAttribute('src')
      if (latexPageUrl.test(path)) {
        image.classList.add('latex-thumbnail')
        image.decoding = 'async'
        if (interactive) {
          const button = document.createElement('button')
          button.type = 'button'
          button.className = 'latex-zoom'
          button.dataset.latexPage = path.slice('/api'.length)
          button.setAttribute('aria-label', `放大${image.alt || '简历截图'}`)
          image.replaceWith(button)
          button.append(image)
        }
      }
    })
  }

  return {
    sync, display, isLatexPage: (path: string) => latexPageUrl.test(`/api${path}`),
    previews: computed(() => Object.fromEntries(urls)),
  }
}
