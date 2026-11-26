import React, { type CSSProperties, useLayoutEffect, useRef } from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import './sheetRichTextEditor.css'

export interface SheetRichTextEditorProps {
  style: CSSProperties
  segments: readonly { text: string; style: Record<string, string> }[]
  input: () => void
  keydown: (event: KeyboardEvent) => void
  select: () => void
  paste: (event: ClipboardEvent) => void
}

function textOffset(editor: HTMLDivElement, node: Node, offset: number) {
  const range = editor.ownerDocument.createRange()
  range.selectNodeContents(editor)
  range.setEnd(node, offset)
  return range.toString().length
}

function textPoint(editor: HTMLDivElement, requested: number, length: number) {
  let offset = Math.max(0, Math.min(requested, length))
  if (offset === length && editor.lastChild instanceof HTMLBRElement && editor.lastChild.hasAttribute('data-sheet-caret-tail')) {
    return { node: editor, offset: editor.childNodes.length - 1 }
  }
  const walker = editor.ownerDocument.createTreeWalker(editor, NodeFilter.SHOW_TEXT)
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const length = node.textContent?.length ?? 0
    if (offset <= length) return { node, offset }
    offset -= length
  }
  return { node: editor, offset: editor.childNodes.length }
}

function Editor({ props, editor }: { props: SheetRichTextEditorProps; editor: React.RefObject<HTMLDivElement | null> }) {
  const composing = useRef(false)
  useLayoutEffect(() => {
    if (!editor.current || composing.current) return
    // The browser edits this subtree. Keep it outside React's child reconciliation.
    const document = editor.current.ownerDocument
    const nodes = props.segments.map(segment => {
      const span = document.createElement('span')
      span.className = 'sheet-rich-text-segment'
      span.textContent = segment.text
      Object.assign(span.style, segment.style)
      return span
    })
    const tail = !nodes.length || props.segments[props.segments.length - 1]?.text.endsWith('\n')
    editor.current.replaceChildren(...nodes)
    if (tail) {
      // Chromium needs a final break to place the caret beyond a trailing newline.
      const placeholder = document.createElement('br')
      placeholder.dataset.sheetCaretTail = ''
      editor.current.append(placeholder)
    }
  }, [editor, props.segments])

  return <div ref={editor} role="textbox" aria-label="富文本单元格" aria-multiline="true"
    className="sheet-rich-text-cell-editor" style={props.style} contentEditable suppressContentEditableWarning spellCheck={false}
    onMouseDown={event => event.stopPropagation()} onClick={event => event.stopPropagation()}
    onContextMenu={event => event.stopPropagation()}
    onCompositionStart={() => { composing.current = true }}
    onCompositionEnd={() => { composing.current = false; props.input() }}
    onInput={event => {
      if (!composing.current && !(event.nativeEvent as InputEvent).isComposing) props.input()
    }}
    onKeyDown={event => {
      event.stopPropagation()
      if (!composing.current && !event.nativeEvent.isComposing) props.keydown(event.nativeEvent)
    }}
    onKeyUp={props.select} onMouseUp={props.select}
    onPaste={event => props.paste(event.nativeEvent)} />
}

export function mountSheetRichTextEditor() {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const editor = React.createRef<HTMLDivElement>()
  return {
    element: () => editor.current,
    text() {
      const element = editor.current
      if (!element) return null
      const text = element.innerText.replace(/\r\n/g, '\n')
      return element.lastChild instanceof HTMLBRElement && element.lastChild.hasAttribute('data-sheet-caret-tail') && text.endsWith('\n')
        ? text.slice(0, -1)
        : text
    },
    selection(length: number) {
      const element = editor.current
      const selection = element?.ownerDocument.getSelection()
      if (!element || !selection?.rangeCount) return null
      const range = selection.getRangeAt(0)
      if (!element.contains(range.startContainer) || !element.contains(range.endContainer)) return null
      return {
        selectionStart: Math.min(length, textOffset(element, range.startContainer, range.startOffset)),
        selectionEnd: Math.min(length, textOffset(element, range.endContainer, range.endOffset)),
      }
    },
    focus(start: number, end: number, length: number) {
      const element = editor.current
      if (!element) return
      element.focus({ preventScroll: true })
      const from = textPoint(element, start, length)
      const to = textPoint(element, end, length)
      const range = element.ownerDocument.createRange()
      range.setStart(from.node, from.offset)
      range.setEnd(to.node, to.offset)
      const selection = element.ownerDocument.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
    },
    render(props: SheetRichTextEditorProps | null) {
      // The sheet controller restores the caret after this render returns.
      flushSync(() => root.render(props ? <Editor props={props} editor={editor} /> : null))
    },
    dispose() { root.unmount(); host.remove() },
  }
}
