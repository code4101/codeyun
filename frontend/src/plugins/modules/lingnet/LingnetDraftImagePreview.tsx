import React, { useEffect, useState } from 'react'
import { LingnetImageGallery } from './LingnetImageGallery'
import './lingnetDraftImagePreview.css'

interface Preview { images: string[]; first: number; alt: string }

export default function LingnetDraftImagePreview({ src, images, alt, active, signal }: {
  src: string; images?: string[]; alt: string; active: boolean; signal: AbortSignal
}) {
  const [preview, setPreview] = useState<Preview>()
  useEffect(() => { if (!active) setPreview(undefined) }, [active])
  return <>
    <button type="button" className="draft-image-preview lingnet-draft-preview" aria-label="查看原图" title="查看原图"
      disabled={!src} onClick={event => {
        event.stopPropagation()
        if (!active || !src || signal.aborted) return
        const available = images?.filter(Boolean) ?? []
        if (!available.includes(src)) available.push(src)
        setPreview({ images: available, first: available.indexOf(src), alt })
      }}>{src && <img src={src} alt={alt} />}</button>
    {active && preview && !signal.aborted && <LingnetImageGallery {...preview} close={() => setPreview(undefined)} />}
  </>
}
