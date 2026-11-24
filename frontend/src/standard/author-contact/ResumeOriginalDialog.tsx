import React, { useLayoutEffect, useRef, useState } from 'react'
import { createResumeImageRequest } from './resumeImageRequest'
import './resumeImageDialog.css'

export interface ResumeImage {
  path: string
  preview: string
  description: string
}

export function ResumeOriginalDialog({ image, onClose }: { image: ResumeImage; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [original, setOriginal] = useState('')
  const [failed, setFailed] = useState(false)

  useLayoutEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    const request = createResumeImageRequest()
    dialog.showModal()
    void request.read(image.path, true).then(url => {
      if (!request.signal.aborted) setOriginal(url)
    }, () => {
      if (!request.signal.aborted) setFailed(true)
    })
    return () => { request.dispose(); dialog.close() }
  }, [image.path])

  return <dialog ref={dialogRef} className="original-dialog" aria-label="高清原图"
    onCancel={event => { event.preventDefault(); onClose() }}>
    <div className="original-toolbar">
      {failed ? <span role="alert">高清图加载失败</span> : <span role="status">{!original && '正在加载高清图…'}</span>}
      <button type="button" className="original-close" autoFocus onClick={onClose}>关闭</button>
    </div>
    <div className="original-scroll" tabIndex={0} aria-label="简历图片">
      <img src={original || image.preview} alt={image.description} decoding="async" />
    </div>
  </dialog>
}
