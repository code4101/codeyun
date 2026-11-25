import React, { useEffect, useRef, useState } from 'react'
import { shrinkSideQuestionImage } from '@lingnet/chat/sideQuestionImages'

export function LingnetSideQuestionComposer({ codex, pending, resetting, submit }: {
  codex: boolean
  pending: boolean
  resetting: boolean
  submit: (question: string, images: string[]) => boolean
}) {
  const [draft, setDraft] = useState('')
  const [images, setImages] = useState<string[]>([])
  const live = useRef(true)
  useEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])

  async function paste(event: React.ClipboardEvent<HTMLTextAreaElement>) {
    const files = [...event.clipboardData.files].filter(file => file.type.startsWith('image/'))
    if (!files.length) return
    event.preventDefault()
    for (const file of files) {
      try {
        const image = await shrinkSideQuestionImage(file)
        if (!live.current) return
        setImages(previous => [...previous, image])
      } catch { /* A failed image does not block pasting the rest. */ }
    }
  }

  return <div className="lingnet-side-composer">
    {!!images.length && <div className="lingnet-side-thumbnails">
      {images.map((src, index) => <span key={index}>
        <img src={src} alt={`待发送图片 ${index + 1}`} />
        <button type="button" aria-label={`移除图片 ${index + 1}`}
          onClick={() => setImages(previous => previous.filter((_, i) => i !== index))}>×</button>
      </span>)}
    </div>}
    <textarea aria-label="旁问内容" rows={3} disabled={resetting} value={draft}
      onChange={event => setDraft(event.target.value)} onPaste={event => void paste(event)}
      placeholder={pending ? '正在回答，完成后可继续追问…'
        : codex ? '提问或继续追问（Enter 发送，可粘贴图片）' : '顺便问一句（Enter 发送，可粘贴图片）'}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
        event.preventDefault()
        if (!event.repeat && submit(draft.trim(), images)) { setDraft(''); setImages([]) }
      }} />
  </div>
}
