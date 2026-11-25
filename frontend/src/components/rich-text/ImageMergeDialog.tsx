import React, { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { mergeImagesToPngDataUrl } from '@/features/media/imageMerge'

export function ImageMergeDialog({ sources, onInsert, onClose }: {
  sources: readonly string[]
  onInsert: (url: string) => void
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [gap, setGap] = useState(0)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState('')
  const [error, setError] = useState('')

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  async function merge() {
    if (busy) return
    if (sources.length < 2) { setError('至少需要 2 张图片才能拼接'); return }
    setError('')
    setResult('')
    setBusy(true)
    try {
      const image = await mergeImagesToPngDataUrl([...sources], gap)
      if (image) setResult(image)
      else setError('拼接失败')
    } catch { setError('拼接失败，可能是跨域图片限制') }
    finally { setBusy(false) }
  }

  return createPortal(<dialog ref={dialog} aria-label="图片拼接" className="html-editor-merge" onCancel={event => {
    event.preventDefault()
    onClose()
  }}>
    <h2>图片拼接</h2>
    <p className="merge-alert">请先在编辑器里框选包含图片的区域，仅对选区内图片拼接。</p>
    <div className="merge-settings">
      <label>垂直间隙 (px) <input type="number" min={0} max={100} value={gap}
        onChange={event => setGap(Math.max(0, Math.min(100, Number(event.currentTarget.value) || 0)))} /></label>
      <button type="button" className="merge-button" disabled={busy} onClick={() => void merge()}>{busy ? '拼接中…' : '开始拼接'}</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {sources.length > 0 && <div className="image-preview-list">
      <p>检测到 {sources.length} 张图片</p>
      <div className="preview-scroll">{sources.map((src, index) => <img src={src} key={src} className="preview-thumb" alt={`选区图片 ${index + 1}`} />)}</div>
    </div>}
    {result && <div className="merge-result"><p>拼接结果预览</p>
      <div className="result-container"><img src={result} className="result-img" alt="拼接结果" /></div>
    </div>}
    <footer>
      <button type="button" onClick={onClose}>取消</button>
      <button type="button" disabled={!result || busy} onClick={() => onInsert(result)}>插入到编辑器</button>
    </footer>
  </dialog>, window.document.body)
}
