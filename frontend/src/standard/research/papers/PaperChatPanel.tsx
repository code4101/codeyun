import React, { useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import type { MessageAction, MessageActionRequest } from '@lingnet/chat/messageActions'
import { errorMessage } from '@/api/httpErrors'
import type { FaqDraft, FaqSource } from '@/features/research/paper/paperFaq'
import { splitQuotes } from '@/features/research/paper/paperThreads'
import { createLingnetBinding } from '@/plugins/modules/lingnet/lingnetBinding'
import type { ReactRouteServices } from '@/router/reactRoute'
import { createPaperChatDirectory, createPaperChatSession, readPaperChatWorkdir, type PaperChatSession } from './paperChatSession'
import type { PaperChatControls, PaperChatEvents } from './paperReadingTools'
import styles from './papers.module.css'

type Mounted = ReturnType<typeof import('./mountPaperReading')['mountPaperReading']>
interface Loaded {
  Picker: typeof import('./PaperSessionPicker')['PaperSessionPicker']
  session: PaperChatSession
  signal: AbortSignal
}
interface Props {
  paper: string
  canAttach: boolean
  target: HTMLDivElement
  source: FaqSource | null
  services: ReactRouteServices
  events: PaperChatEvents
  controls: React.RefObject<PaperChatControls | null>
}

export function PaperChatPanel(props: Props) {
  const { services, paper } = props
  const { account } = services
  const [loaded, setLoaded] = useState<Loaded>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const request = new AbortController()
    const { signal } = request
    const generation = account.getGeneration()
    const stop = account.subscribe(() => {
      if (account.getGeneration() === generation) return
      request.abort()
      setLoaded(undefined)
    })
    void readPaperChatWorkdir(paper, signal).catch(() => '').then(async cwd => {
      if (!cwd || signal.aborted) return
      const { PaperSessionPicker: Picker } = await import('./PaperSessionPicker')
      signal.throwIfAborted()
      const directory = createPaperChatDirectory(createLingnetBinding(account, signal))
      const session = createPaperChatSession(paper, directory, signal)
      setLoaded({ Picker, session, signal })
      void session.initialize(cwd)
    }).catch(reason => { if (!signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); request.abort() }
  }, [account, paper, attempt])

  const retry = () => { setError(''); setAttempt(previous => previous + 1) }
  if (error) return <ChatError error={error} retry={retry} />
  return loaded && <Conversation {...props} loaded={loaded} />
}

function ChatError({ error, retry }: { error: string; retry(): void }) {
  return <p className={styles.toolError} role="alert">加载阅读工具失败：{error} <button type="button" onClick={retry}>重试</button></p>
}

function Conversation({ loaded, target, source, events, controls, canAttach, services }: Props & { loaded: Loaded }) {
  const { session, Picker, signal } = loaded
  const { account } = services
  const state = useSyncExternalStore(session.subscribe, session.getSnapshot)
  const available = Boolean(state.cwd && state.info)
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<Mounted>(undefined)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const consumedSource = useRef<FaqSource | null>(null)
  const actions = useMemo<MessageAction[]>(() => [
    { id: 'paper-faq', label: '存入 FAQ', shortLabel: '存', description: '将这条问答收录到当前论文的 FAQ，可整理后保存。', inline: true },
    ...(canAttach ? [{ id: 'paper-attach', label: '附到正文', shortLabel: '附', description: '拖到正文段落即可关联；也可点击后选择段落。', inline: true, draggable: true }] : []),
  ], [canAttach])

  function messageDraft(request: MessageActionRequest): FaqDraft {
    const original = request.question?.text || ''
    const question = splitQuotes(original)?.question || original
    const selection = session.getSnapshot().selection
    return {
      question: question || request.item.text.split('\n')[0]?.slice(0, 120) || '讲解', answer: request.item.text, evidence: '',
      source: { ai: selection.ai, session: selection.id || '', message_id: request.item.mid || '', question_message_id: request.question?.mid || '' },
    }
  }

  const viewProps = {
    state, actions,
    onAction(request: MessageActionRequest) {
      if (request.action === 'paper-faq') events.onSaveFaq(messageDraft(request))
      else if (request.action === 'paper-attach') events.onAttachment({ draft: messageDraft(request), dragging: false })
    },
    onDrag(request: MessageActionRequest | null) {
      if (!request) events.onAttachmentDragEnd()
      else if (request.action === 'paper-attach') events.onAttachment({ draft: messageDraft(request), dragging: true })
    },
  }
  const latest = useRef(viewProps)
  latest.current = viewProps

  useEffect(() => {
    const element = host.current
    if (!available || !element) return
    let live = true
    void import('./mountPaperReading').then(({ mountPaperReading }) => {
      if (!live || signal.aborted) return
      mounted.current = mountPaperReading(element, account, session, latest.current, signal)
      setReady(true)
    }).catch(reason => { if (live && !signal.aborted) setError(errorMessage(reason)) })
    return () => {
      live = false
      mounted.current?.unmount()
      mounted.current = undefined
      setReady(false)
    }
  }, [account, available, target, session, signal, attempt])
  useLayoutEffect(() => { if (!signal.aborted) mounted.current?.update(viewProps) })
  const canQuote = available && ready
  useEffect(() => { events.onState({ available: canQuote, threads: state.threads }) }, [events, canQuote, state.threads])
  useEffect(() => () => events.onState({ available: false, threads: [] }), [events])
  useEffect(() => {
    if (!available || !source || source === consumedSource.current) return
    consumedSource.current = source
    session.pick(source.ai, source.session)
    events.onOpen(true)
  }, [available, events, source, session])

  const quoteFrames = useRef(new Set<number>())
  useEffect(() => () => { quoteFrames.current.forEach(cancelAnimationFrame); quoteFrames.current.clear() }, [])
  function quote(text: string, heading: string) {
    events.onOpen(true)
    const frame = requestAnimationFrame(() => {
      quoteFrames.current.delete(frame)
      if (!signal.aborted) mounted.current?.quote(text, heading)
    })
    quoteFrames.current.add(frame)
  }
  useImperativeHandle<PaperChatControls | null, PaperChatControls | null>(controls, () => available ? {
    quote: (text, element) => quote(text, sourceOf(element)),
    openThread(thread) { session.pick(thread.ai, thread.session); events.onOpen(true) },
  } : null)

  const [selection, clearSelection] = usePdfSelection(canQuote)
  const retry = () => { setError(''); setAttempt(previous => previous + 1) }
  return available && <>
    {createPortal(<aside className={styles.chatPanel}>
      <Picker state={state} pick={session.pick} startNew={session.startNew} />
      <div ref={host} className="paper-lingnet-conversation" />
    </aside>, target)}
    {error && <ChatError error={error} retry={retry} />}
    {selection && <button type="button" className={styles.quoteSelection} style={{ left: selection.x, top: selection.y }}
      onMouseDown={event => event.preventDefault()} onClick={() => {
        clearSelection()
        window.getSelection()?.removeAllRanges()
        quote(selection.text, selection.source)
      }}>引用</button>}
  </>
}

/** 章节、图表号和 PDF 页码用于引用的出处。 */
function sourceOf(element: Element) {
  const block = element.closest('article > *')
  if (!block) {
    const page = element.closest('[data-n]')?.getAttribute('data-n')
    return page ? `第 ${Number(page) + 1} 页` : ''
  }
  let heading = block.classList.contains('h') ? block : block.previousElementSibling
  while (heading && !heading.classList.contains('h') && !heading.classList.contains('title')) heading = heading.previousElementSibling
  const title = heading?.classList.contains('h')
    ? (heading.querySelector<HTMLElement>('.zh') ?? heading as HTMLElement).innerText.trim().split('\n')[0] : ''
  const tag = block.tagName === 'FIGURE' ? block.querySelector('figcaption b')?.textContent?.trim() : ''
  return [title, tag].filter(Boolean).join(' · ')
}

function usePdfSelection(available: boolean) {
  const [selection, setSelection] = useState<{ text: string; source: string; x: number; y: number } | null>(null)
  const clear = () => setSelection(null)
  useEffect(() => {
    if (!available) return
    let timer: number | undefined
    function checkSelection() {
      const current = window.getSelection()
      const text = current?.toString().trim() ?? ''
      const range = current?.rangeCount ? current.getRangeAt(0) : undefined
      const node = range?.commonAncestorContainer
      const element = node instanceof Element ? node : node?.parentElement
      // The HTML article owns its selection toolbar. Here only PDF selection is handled.
      if (!range || text.length < 2 || !element?.closest('.paper-src') || element.closest('.paper')) return clear()
      const bounds = range.getBoundingClientRect()
      setSelection({ text, source: sourceOf(element), x: Math.max(8, Math.min(bounds.right, window.innerWidth - 80)),
        y: Math.min(bounds.bottom + 6, window.innerHeight - 44) })
    }
    function schedule(delay: number) { clearTimeout(timer); timer = window.setTimeout(checkSelection, delay) }
    function mouseUp(event: MouseEvent) { if (!(event.target as Element)?.closest?.(`.${styles.quoteSelection}`)) schedule(0) }
    function selectionChange() { if (window.matchMedia('(hover: none)').matches) schedule(400) }
    document.addEventListener('mouseup', mouseUp)
    document.addEventListener('selectionchange', selectionChange)
    document.addEventListener('scroll', clear, { capture: true, passive: true })
    return () => {
      clearTimeout(timer)
      document.removeEventListener('mouseup', mouseUp)
      document.removeEventListener('selectionchange', selectionChange)
      document.removeEventListener('scroll', clear, true)
    }
  }, [available])
  return [available ? selection : null, clear] as const
}
