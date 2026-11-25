import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import api from '@/api'
import { createResumeImageRequest } from './resumeImageRequest'

const endpoint = '/admin/author-resume/images'
const privateImageUrl = /^\/api\/admin\/author-resume\/images\/[0-9a-f]{64}\.(?:jpeg|png|webp|gif)$/
const latexPageUrl = /^\/api\/admin\/author-resume\/latex\/(?:2015|2017|later)\/pages\/[1-9][0-9]*$/

export async function postResumeImage(form: FormData, signal: AbortSignal): Promise<string> {
  const { data } = await api.post<{ url: string }>(endpoint, form, { signal })
  return data.url
}

export const isLatexPage = (path: string) => latexPageUrl.test(`/api${path}`)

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

/** Markdown keeps persistent paths; the browser uses authenticated, temporary blob URLs. */
export function useResumeImages(html: string, loadLatex: boolean) {
  const requests = useRef(new Map<string, ReturnType<typeof createResumeImageRequest>>())
  const [urls, setUrls] = useState<Record<string, string>>({})

  useLayoutEffect(() => {
    const active = requests.current
    return () => {
      active.forEach(request => request.dispose())
      active.clear()
    }
  }, [])

  useLayoutEffect(() => {
    const paths = new Set<string>()
    rewrite(html, (_, path) => {
      if (loadLatex || !latexPageUrl.test(path)) paths.add(path)
    })
    const active = requests.current
    const removed = new Set<string>()
    for (const [path, request] of active) {
      if (paths.has(path)) continue
      request.dispose()
      active.delete(path)
      removed.add(path)
    }
    if (removed.size) setUrls(current => Object.fromEntries(Object.entries(current).filter(([path]) => !removed.has(path))))
    for (const path of paths) {
      if (active.has(path)) continue
      const request = createResumeImageRequest()
      active.set(path, request)
      const resource = path.slice('/api'.length)
      void request.read(latexPageUrl.test(path) ? `${resource}?size=preview` : resource)
        .then(url => { if (url && !request.signal.aborted) setUrls(current => ({ ...current, [path]: url })) })
        .catch(() => { if (active.get(path) === request) active.delete(path) })
    }
  }, [html, loadLatex])

  return useMemo(() => ({ previews: urls, display: (content: string) => displayResumeImages(content, urls) }), [urls])
}

function displayResumeImages(html: string, urls: Record<string, string>) {
  return rewrite(html, (image, path) => {
    const url = urls[path]
    image.removeAttribute('srcset')
    if (url) image.src = url
    else image.removeAttribute('src')
    if (!latexPageUrl.test(path)) return
    image.classList.add('latex-thumbnail')
    image.decoding = 'async'
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'latex-zoom'
    button.dataset.latexPage = path.slice('/api'.length)
    button.setAttribute('aria-label', `放大${image.alt || '简历截图'}`)
    image.replaceWith(button)
    button.append(image)
  })
}
