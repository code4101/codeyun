import { useCallback, useEffect, useRef, useState, type SyntheticEvent } from 'react'
import { KEYS, type TCodeBlockElement } from 'platejs'
import { PlateElement, useEditorReadOnly, type PlateElementProps } from 'platejs/react'
import MermaidCanvas from './mermaid/MermaidCanvas'
import { downloadMermaidSvg } from './mermaid/downloadMermaidSvg'
import './plateMermaidBlock.css'

type Mode = 'diagram' | 'code'

/** Read the plain source out of a Plate code block node. */
function codeBlockSource(element: TCodeBlockElement): string {
  return (element.children as Array<{ text?: string; children?: Array<{ text?: string }> }>).map(line => {
    if (typeof line.text === 'string') return line.text
    return (line.children ?? []).map(leaf => leaf.text ?? '').join('')
  }).join('\n')
}

async function copyText(text: string) {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // Fall through to the selection fallback for embedded browsers.
    }
  }
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', 'true')
  textarea.style.position = 'fixed'
  textarea.style.left = '-9999px'
  document.body.appendChild(textarea)
  const focused = document.activeElement
  let copied = false
  try {
    textarea.select()
    copied = document.execCommand('copy')
  } finally {
    textarea.remove()
    if (focused instanceof HTMLElement) focused.focus({ preventScroll: true })
  }
  if (!copied) throw new Error('复制失败')
}

/** Mermaid code block inside Plate's Markdown editor.
 *
 * Visual edits rewrite only the Slate code_block children; serialization stays
 * the upstream Markdown serializer's responsibility. Switching to source renders
 * upstream's normal code block so language switching and syntax highlighting
 * continue to work unchanged.
 */
export default function PlateMermaidBlock(props: PlateElementProps<TCodeBlockElement>) {
  const { editor, element } = props
  const readOnly = useEditorReadOnly()
  const [mode, setMode] = useState<Mode>('diagram')
  const [renderError, setRenderError] = useState('')
  const [engineReady, setEngineReady] = useState(false)
  const [copied, setCopied] = useState(false)
  const stage = useRef<HTMLDivElement>(null)
  const shell = useRef<HTMLDivElement>(null)
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const source = codeBlockSource(element)

  useEffect(() => () => clearTimeout(copyTimer.current), [])

  useEffect(() => {
    const element = shell.current
    if (mode !== 'diagram' || !element) return
    // Slate attaches native beforeinput on the editor root, and its editable
    // target check also accepts nested contenteditable labels. Stop these
    // events after Visimer's label handlers run so diagram edits never mutate
    // the surrounding Markdown document.
    const stopNative = (event: Event) => event.stopPropagation()
    const events = ['beforeinput', 'input', 'paste', 'cut', 'copy', 'compositionstart', 'compositionupdate', 'compositionend']
    for (const type of events) element.addEventListener(type, stopNative)
    return () => { for (const type of events) element.removeEventListener(type, stopNative) }
  }, [mode])

  const handleCodeChange = useCallback((next: string) => {
    const at = editor.api.findPath(element)
    if (!at || next === codeBlockSource(element)) return
    const codeLineType = editor.getType(KEYS.codeLine)
    const children = next.split('\n').map(line => ({ type: codeLineType, children: [{ text: line }] }))
    // Slate's setNodes skips children/text props, so replace the block children explicitly.
    editor.tf.replaceNodes(children, { at, children: true, select: false })
  }, [editor, element])

  async function copy() {
    try {
      await copyText(source)
      setCopied(true)
      clearTimeout(copyTimer.current)
      copyTimer.current = setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  function download() {
    downloadMermaidSvg(stage.current)
  }

  if (mode === 'code') {
    return <PlateElement {...props} className="codeyun-mermaid-block codeyun-mermaid-block-source">
      <div className="codeyun-mermaid-shell">
        <div className="codeyun-mermaid-toolbar" contentEditable={false} onMouseDown={event => event.preventDefault()}>
          <span className="codeyun-mermaid-lang">Mermaid</span>
          <span className="codeyun-mermaid-hint">源码模式</span>
          <div className="codeyun-mermaid-tabs" role="group" aria-label="Mermaid 显示方式">
            <button type="button" aria-pressed={false} onClick={() => setMode('diagram')}>图表</button>
            <button type="button" aria-pressed onClick={() => setMode('code')}>源码</button>
          </div>
          <div className="codeyun-mermaid-actions">
            <button type="button" onClick={() => void copy()} title="复制源码" aria-label="复制源码">{copied ? '已复制' : '复制'}</button>
          </div>
        </div>
        <pre className="codeyun-mermaid-source-pre"><code>{props.children}</code></pre>
      </div>
    </PlateElement>
  }

  const stopEditorEvent = (event: SyntheticEvent) => event.stopPropagation()
  return <PlateElement {...props} className="codeyun-mermaid-block"
    attributes={{ ...props.attributes, contentEditable: false }}>
    <div ref={shell} className="codeyun-mermaid-shell" contentEditable={false}
      onMouseDown={stopEditorEvent} onPointerDown={stopEditorEvent} onClick={stopEditorEvent}
      onDoubleClick={stopEditorEvent} onKeyDown={stopEditorEvent}>
      <div className="codeyun-mermaid-toolbar">
        <span className="codeyun-mermaid-lang">Mermaid</span>
        <span className="codeyun-mermaid-hint" title="双击节点或连线文字直接编辑；按住 Alt 从节点拖到另一节点可连线">双击文字编辑</span>
        <div className="codeyun-mermaid-tabs" role="group" aria-label="Mermaid 显示方式">
          <button type="button" aria-pressed onClick={() => setMode('diagram')}>图表</button>
          <button type="button" aria-pressed={false} onClick={() => setMode('code')}>源码</button>
        </div>
        <div className="codeyun-mermaid-actions">
          <button type="button" disabled={!engineReady} onClick={download} title="下载 SVG" aria-label="下载 SVG">下载</button>
          <button type="button" onClick={() => void copy()} title="复制源码" aria-label="复制源码">{copied ? '已复制' : '复制'}</button>
        </div>
      </div>
      {renderError && <p className="codeyun-mermaid-error" role="status" title={renderError}>{renderError}</p>}
      <div ref={stage} className="codeyun-mermaid-stage">
        <MermaidCanvas code={source} readOnly={readOnly} className="codeyun-mermaid-plate-canvas"
          onCodeChange={handleCodeChange} onRenderError={setRenderError} onReady={() => setEngineReady(true)} />
      </div>
    </div>
    <div hidden>{props.children}</div>
  </PlateElement>
}
