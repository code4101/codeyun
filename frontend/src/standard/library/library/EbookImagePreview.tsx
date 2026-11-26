import React from 'react'
import { BookshelfDialog } from './BookshelfDialog'
import './ebookImagePreview.css'

export function EbookImagePreview({ url, onClose }: { url: string; onClose: () => void }) {
  return <BookshelfDialog title="图片预览" width={1280} onClose={onClose} actions={<>
    <button type="button" onClick={onClose}>关闭</button>
    <button type="button" onClick={() => window.open(url, '_blank', 'noopener,noreferrer')}>新窗口打开原图</button>
  </>}>
    <div className="book-image-preview"><img src={url} alt="正文图片预览" /></div>
  </BookshelfDialog>
}
