import React, { useLayoutEffect, useRef, useState, type RefObject } from 'react'
import type { NoteNode } from '@/api/noteModel'

type Item = { key: string; text: string; level: number; number?: string }
const numberingKey = 'codeyun.note-doc.outline-numbering.v1'
const bodySelector = ':is(.w-e-text-container [data-slate-editor], .source-html-preview, .rich-text-reader-shell)'
const headings = ':is(h1, h2, h3, h4)'

function headingList(elements: NodeListOf<HTMLElement>) {
  return [...elements].filter(element => element.textContent?.trim())
}

function toItem(element: HTMLElement, index: number): Item {
  return { key: `heading-${index}`, text: element.textContent!.replace(/\s+/g, ' ').trim(), level: Number(element.tagName[1]) }
}

function numbering(items: Item[]) {
  const first = Math.min(...items.map(item => item.level))
  const counters: number[] = []
  return items.map(item => {
    const depth = item.level - first
    for (let index = 0; index < depth; index += 1) if (!counters[index]) counters[index] = 1
    counters[depth] = (counters[depth] || 0) + 1
    counters.length = depth + 1
    return { ...item, number: counters.join('.') }
  })
}

export function useDocumentOutline(shell: RefObject<HTMLDivElement | null>, note: NoteNode | null) {
  const [items, setItems] = useState<Item[]>([])
  const [active, setActive] = useState('')
  const [numbered, setNumbered] = useState(() => {
    try { return localStorage.getItem(numberingKey) === '1' } catch { return false }
  })
  const elements = useRef<HTMLElement[]>([])
  const scroll = useRef<HTMLElement | null>(null)

  useLayoutEffect(() => {
    const root = shell.current
    if (!root) return
    let timer: ReturnType<typeof setTimeout> | undefined
    const initial = note?.format_type === 'plate' ? []
      : headingList(new DOMParser().parseFromString(note?.content || '', 'text/html').querySelectorAll<HTMLElement>(headings)).map(toItem)
    function updateActive() {
      const viewport = scroll.current
      if (!viewport || !elements.current.length) return
      const top = viewport.getBoundingClientRect().top
      let activeIndex = 0
      elements.current.forEach((element, index) => {
        if (element.getBoundingClientRect().top - top <= 72) activeIndex = index
      })
      setActive(`heading-${activeIndex}`)
    }
    function refresh() {
      if (!root) return
      // Prefer the rich-text editor's own scroll container to its surrounding frame.
      const viewport = root.querySelector<HTMLElement>('.w-e-text-container .w-e-scroll')
        ?? root.querySelector<HTMLElement>('.shared-note-editor')
      if (scroll.current !== viewport) {
        scroll.current?.removeEventListener('scroll', updateActive)
        scroll.current = viewport
        viewport?.addEventListener('scroll', updateActive, { passive: true })
      }
      elements.current = note ? headingList(root.querySelectorAll<HTMLElement>(`${bodySelector} ${headings}`)) : []
      setItems(root.querySelector(bodySelector) || !note ? elements.current.map(toItem) : initial)
      if (elements.current.length) updateActive()
      else setActive(initial[0]?.key ?? '')
    }
    const observe = new MutationObserver(() => {
      clearTimeout(timer)
      timer = setTimeout(refresh, 120)
    })
    observe.observe(root, { childList: true, subtree: true, characterData: true })
    refresh()
    return () => {
      observe.disconnect()
      clearTimeout(timer)
      scroll.current?.removeEventListener('scroll', updateActive)
      scroll.current = null
    }
  }, [shell, note?.id, note?.content, note?.format_type])

  return {
    items: numbered ? numbering(items) : items,
    active,
    numbered,
    setNumbered(value: boolean) {
      setNumbered(value)
      try { localStorage.setItem(numberingKey, value ? '1' : '0') } catch { /* Preference is optional. */ }
    },
    jump(index: number) {
      const element = elements.current[index]
      const container = scroll.current
      if (!element || !container) return
      container.scrollTo({ top: container.scrollTop + element.getBoundingClientRect().top - container.getBoundingClientRect().top - 20, behavior: 'smooth' })
      setActive(`heading-${index}`)
    },
  }
}

export function DocOutline({ items, active, numbered, setNumbered, jump }: ReturnType<typeof useDocumentOutline>) {
  return <aside className="doc-outline-panel">
    <div className="outline-toolbar">
      <span className="outline-title">目录</span>
      <label><input type="checkbox" checked={numbered} onChange={event => setNumbered(event.currentTarget.checked)} /> 自动编号</label>
    </div>
    <nav className="doc-outline" aria-label="文档目录">
      {items.map((item, index) => <button key={item.key} type="button" className={`doc-outline-item${item.key === active ? ' is-active' : ''}`}
        aria-current={item.key === active ? 'location' : undefined} style={{ paddingLeft: 8 + (item.level - 1) * 14 }}
        title={item.number ? `${item.number} ${item.text}` : item.text} onClick={() => jump(index)}>
        {item.number && <span className="doc-outline-number">{item.number}</span>}
        <span className="doc-outline-text">{item.text}</span>
      </button>)}
    </nav>
  </aside>
}
