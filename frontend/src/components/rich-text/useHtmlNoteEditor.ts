import { useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { createEditor, createToolbar, DomEditor, SlateEditor, SlateElement, type IDomEditor } from '@wangeditor/editor'
import { decreaseExpandedSelectionIndent, registerWangEditorPlugins } from './wangEditorPlugins'
import { normalizeEditorInputHtml } from './htmlNoteContent'
import { buildAttachmentLinkHtml, uploadAttachmentFile, uploadEditorImage, type UploadedAttachmentData } from './htmlEditorUploads'
import type { HtmlEditorNotice } from './HtmlNoteEditor'

export interface HtmlNoteEditorHandle {
  focus(end?: boolean): void
  undo(): void
  redo(): void
}

interface Binding {
  content: RefObject<HTMLDivElement | null>
  menu: RefObject<HTMLDivElement | null>
  modelValue: string
  mode: string
  readOnly: boolean
  autoFocusOnEmpty: boolean
  richTools: boolean
  onChange?: (html: string) => void
  onNotice: (notice: HtmlEditorNotice) => void
  onMerge: (sources: string[]) => void
}

function selectedImages(editor: IDomEditor) {
  if (!editor.selection) return []
  const urls = new Set<string>()
  try {
    for (const [node] of SlateEditor.nodes(editor, {
      at: editor.selection,
      match: node => SlateElement.isElement(node) && 'type' in node && node.type === 'image',
    })) {
      const image = node as { src?: unknown; url?: unknown; href?: unknown }
      const url = image.src || image.url || image.href
      if (typeof url === 'string' && url) urls.add(url)
    }
  } catch { return [] }
  return [...urls]
}

function errorMessage(reason: unknown, fallback: string) {
  const error = reason as { response?: { data?: { detail?: unknown } }; message?: unknown } | null
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  return typeof error?.message === 'string' && error.message ? error.message : fallback
}

export function useHtmlNoteEditor(binding: Binding) {
  const current = useRef(binding)
  const instance = useRef<IDomEditor | null>(null)
  const lastHtml = useRef('')
  const sourceModel = useRef('')
  const applyingModel = useRef(false)
  const writes = useRef<AbortController | null>(null)
  const attachmentRequest = useRef<AbortSignal | null>(null)
  const [uploading, setUploading] = useState(false)
  useLayoutEffect(() => { current.current = binding })

  function publish(editor: IDomEditor) {
    if (instance.current !== editor || applyingModel.current || current.current.readOnly) return
    const html = editor.getHtml()
    if (html === lastHtml.current) return
    lastHtml.current = html
    current.current.onChange?.(html)
  }

  useLayoutEffect(() => {
    const { content, mode, readOnly, modelValue, autoFocusOnEmpty } = current.current
    const host = content.current
    if (!host) return
    registerWangEditorPlugins()
    const initialHtml = normalizeEditorInputHtml(modelValue)
    const editor = createEditor({ selector: host, mode, html: initialHtml, config: {
      placeholder: '', readOnly, autoFocus: false, onChange: publish,
      MENU_CONF: { uploadImage: {
        maxFileSize: 10 * 1024 * 1024, base64LimitSize: 5 * 1024,
        async customUpload(file: File, insert: (url: string, alt: string, href: string) => void) {
          const signal = writes.current?.signal
          if (!signal || signal.aborted) return
          try {
            const images = await uploadEditorImage(file, signal)
            if (signal.aborted || instance.current !== editor) return
            for (const image of images) insert(image.url!, image.alt || file.name, image.href || image.url!)
            queueMicrotask(() => publish(editor))
          } catch (reason) {
            if (signal.aborted) return
            current.current.onNotice({ kind: 'error', message: errorMessage(reason, '图片上传失败') })
            throw reason
          }
        },
      } },
      hoverbarKeys: {
        image: { menuKeys: ['imageWidth30', 'imageWidth50', 'imageWidth100', '|', 'image-merge-button', 'editImage', 'viewImageLink', 'deleteImage'] },
        text: { menuKeys: ['image-merge-button', '|', 'bold', 'underline', 'italic', 'through', 'color', 'bgColor', 'clearStyle'] },
      },
    } })
    instance.current = editor
    sourceModel.current = modelValue
    lastHtml.current = editor.getHtml()
    editor.on('image-merge-click', () => {
      if (instance.current !== editor || current.current.readOnly) return
      const sources = selectedImages(editor)
      current.current.onMerge(sources)
      if (!sources.length) current.current.onNotice({ kind: 'info', message: '请先在编辑器中框选包含图片的区域' })
    })
    function handleIndent(event: KeyboardEvent) {
      if (event.defaultPrevented || event.key !== 'Tab' || !event.shiftKey || current.current.readOnly) return
      if (!(event.target instanceof Element) || !event.target.closest('[data-slate-editor]')) return
      if (!decreaseExpandedSelectionIndent(editor)) return
      event.preventDefault()
      queueMicrotask(() => publish(editor))
    }
    host.addEventListener('keydown', handleIndent)
    const focusTimer = autoFocusOnEmpty && (!initialHtml || initialHtml === '<p><br></p>') ? window.setTimeout(() => {
      if (!current.current.readOnly && instance.current === editor) editor.focus()
    }, 100) : undefined
    return () => {
      window.clearTimeout(focusTimer)
      host.removeEventListener('keydown', handleIndent)
      instance.current = null
      // WangEditor registers its DOM listeners in microtasks after creation.
      queueMicrotask(() => editor.destroy())
    }
  }, [binding.mode])

  useLayoutEffect(() => {
    const editor = instance.current
    const next = current.current.modelValue
    if (!editor || next === sourceModel.current) return
    sourceModel.current = next
    if (next === lastHtml.current) return
    const html = normalizeEditorInputHtml(next)
    if (html === lastHtml.current) return
    // Save only user changes. setHtml may normalize markup and emit a delayed change.
    applyingModel.current = true
    try { editor.setHtml(html); lastHtml.current = editor.getHtml() }
    finally { applyingModel.current = false }
  }, [binding.modelValue, binding.mode])

  useLayoutEffect(() => {
    const editor = instance.current
    if (!editor) return
    setUploading(false)
    if (binding.readOnly) {
      editor.disable()
      return
    }
    editor.enable()
    const controller = new AbortController()
    writes.current = controller
    return () => {
      controller.abort()
      writes.current = null
      attachmentRequest.current = null
    }
  }, [binding.readOnly, binding.mode])

  useLayoutEffect(() => {
    const editor = instance.current
    const menu = binding.menu.current
    if (editor && menu && binding.richTools && !DomEditor.getToolbar(editor)) {
      createToolbar({ editor, selector: menu, mode: binding.mode, config: { modalAppendToBody: true } })
    }
  }, [binding.menu, binding.richTools, binding.mode])

  const handle = useMemo<HtmlNoteEditorHandle>(() => ({
    focus(end = true) { if (!current.current.readOnly) instance.current?.focus(end) },
    undo() { editHistory('undo') },
    redo() { editHistory('redo') },
  }), [])

  function editHistory(command: 'undo' | 'redo') {
    const editor = instance.current
    if (!editor || current.current.readOnly) return
    editor[command]?.()
    queueMicrotask(() => publish(editor))
    editor.focus()
  }

  async function uploadAttachments(files: File[]) {
    const editor = instance.current
    const signal = writes.current?.signal
    if (!files.length || !editor || !signal || signal.aborted || attachmentRequest.current) return
    attachmentRequest.current = signal
    setUploading(true)
    try {
      const uploaded: UploadedAttachmentData[] = []
      for (const file of files) uploaded.push(await uploadAttachmentFile(file, signal))
      if (signal.aborted || instance.current !== editor) return
      editor.focus()
      editor.dangerouslyInsertHtml(uploaded.map(buildAttachmentLinkHtml).join(''))
      publish(editor)
      current.current.onNotice({ kind: 'success', message: uploaded.length === 1 ? '已插入附件' : `已插入 ${uploaded.length} 个附件` })
    } catch (reason) {
      if (!signal.aborted) current.current.onNotice({ kind: 'error', message: errorMessage(reason, '附件上传失败') })
    } finally {
      if (attachmentRequest.current === signal) {
        attachmentRequest.current = null
        setUploading(false)
      }
    }
  }

  return {
    handle, uploading, uploadAttachments,
    focusIfInactive() {
      const editor = instance.current
      if (editor && !current.current.readOnly && !editor.isFocused()) editor.focus()
    },
    insertMergedImage(url: string) {
      const editor = instance.current
      if (!editor || current.current.readOnly) return
      editor.dangerouslyInsertHtml(`<p><br></p><img src="${url}" style="max-width:100%;" /><p><br></p>`)
      publish(editor)
      current.current.onNotice({ kind: 'success', message: '已插入拼接后的图片' })
    },
  }
}
