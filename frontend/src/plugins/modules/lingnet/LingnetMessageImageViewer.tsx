import React from 'react'
import { LingnetImageGallery } from './LingnetImageGallery'

export default function LingnetMessageImageViewer({ images, first, copying, close, copy, download, menu }: {
  images: string[]
  first: number
  copying: boolean
  close(): void
  copy(index: number): void
  download(index: number): void
  menu(event: MouseEvent): void
}) {
  return <LingnetImageGallery images={images} first={first} alt="消息图片" close={close}
    message={{ copying, copy, download, menu }} />
}
