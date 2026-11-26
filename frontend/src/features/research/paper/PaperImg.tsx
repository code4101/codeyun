import React, { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { http } from '@/api/httpErrors'
import { findPaperScroller } from './paperNavigation'
import './paperImg.css'

export interface ImgQuad { c: [number, number]; len: number; th: number; rot: number }
export interface ImgOcr {
  r: number
  v?: number
  lines: { b: [number, number, number, number]; lh: number; n?: number; zh: string; bg: string; q?: ImgQuad }[]
}
interface Props { src: string; ocr?: ImgOcr | null; big?: boolean; onClick?: () => void }

function ink(background: string) {
  const n = parseInt(background.slice(1), 16)
  return ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 < 140 ? '#fff' : '#111827'
}

/** 坐标按图片比例缩放，兼容旧行框和带方向的新 OCR 数据。 */
function labelGeometry(ocr: ImgOcr, line: ImgOcr['lines'][number], height: number): CSSProperties {
  const width = height / (ocr.r || 1)
  const textWidth = [...line.zh].reduce((total, char) => total + (char.charCodeAt(0) > 0x2e80 ? 1 : 0.55), 0)
  const color = { background: line.bg, color: ink(line.bg) }
  const quad = line.q
  if (quad) {
    const size = Math.min(line.lh * height, quad.th * height / 0.88, quad.len * width / textWidth * 0.92)
    return { left: `${quad.c[0] * 100}%`, top: `${quad.c[1] * 100}%`, width: `${quad.len * 100}%`, height: quad.th * height,
      transform: `translate(-50%, -50%) rotate(${quad.rot}deg)`, fontSize: Math.max(6, size), ...color }
  }
  const [left, top, boxWidth, boxHeight] = line.b
  const rows = line.n ?? 1
  const v2 = (ocr.v ?? 0) >= 2
  const size = Math.min(line.lh * height * (v2 ? 1 : 0.78),
    v2 && rows === 1 ? boxHeight * height / 0.88 : Infinity, boxWidth * width * rows / textWidth * 0.92)
  return { left: `${left * 100}%`, top: `${top * 100}%`, width: `${boxWidth * 100}%`, minHeight: `${boxHeight * 100}%`,
    fontSize: Math.max(6, size), ...color }
}

export default function PaperImg(props: Props) {
  return <Figure key={`${Number(Boolean(props.big))}:${props.src}`} {...props} />
}

function Figure({ src, ocr, big = false, onClick }: Props) {
  const host = useRef<HTMLSpanElement>(null)
  const image = useRef<HTMLImageElement>(null)
  const [visible, setVisible] = useState(big)
  const [attempt, setAttempt] = useState(0)
  const [url, setUrl] = useState('')
  const [failed, setFailed] = useState(false)
  const [height, setHeight] = useState(0)
  const [ratio, setRatio] = useState(0)

  useEffect(() => {
    const node = host.current
    if (big || !node) return
    // rootMargin needs the reading scroller as its root to include offscreen figures.
    const root = findPaperScroller(node)
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return
      observer.disconnect()
      setVisible(true)
    }, { root, rootMargin: '1200px 0px' })
    observer.observe(node)
    return () => observer.disconnect()
  }, [big])

  useEffect(() => {
    if (!visible) return
    const request = new AbortController()
    let objectUrl = ''
    let timer: ReturnType<typeof setTimeout> | undefined
    async function load(retry: number) {
      try {
        const response = await http.get<Blob>(src, { responseType: 'blob', timeout: 30_000,
          signal: request.signal, params: big ? { full: 1 } : undefined })
        if (!request.signal.aborted) {
          objectUrl = URL.createObjectURL(response.data)
          setUrl(objectUrl)
        }
      } catch (cause) {
        if (request.signal.aborted) return
        if (retry === 2 || (cause as { response?: { status?: number } }).response?.status === 404) setFailed(true)
        else timer = setTimeout(() => void load(retry + 1), 3000 * (retry + 1))
      }
    }
    void load(0)
    return () => {
      request.abort()
      clearTimeout(timer)
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [src, big, visible, attempt])

  useLayoutEffect(() => {
    const node = image.current
    if (!node) return
    const observer = new ResizeObserver(entries => setHeight(entries[0]?.contentRect.height ?? 0))
    observer.observe(node)
    return () => observer.disconnect()
  }, [url])

  return <span ref={host} className={`paper-figure-img img${big ? ' big' : ''}${url ? '' : ' pending'}`} onClick={onClick}
    role={onClick && !failed ? 'button' : undefined} tabIndex={onClick && !failed ? 0 : undefined}
    aria-label={onClick && !failed ? '查看大图' : undefined}
    onKeyDown={onClick && !failed ? event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onClick() }
    } : undefined}>
    {failed ? <button type="button" className="retry" onClick={event => { event.stopPropagation(); setFailed(false); setAttempt(n => n + 1) }}>
      加载失败，重试</button> : !url && <span className="loading" role="status">{visible ? '图片加载中…' : '图片待加载'}</span>}
    {url && <img ref={image} src={url} alt="" style={big && ratio ? {
      width: `min(calc(100vw - 64px), calc((100dvh - 64px) * ${ratio}))`,
    } : undefined} onLoad={event => setRatio(event.currentTarget.naturalWidth / (event.currentTarget.naturalHeight || 1))} />}
    {url && height > 0 && ocr?.lines.map((line, index) => <span key={index}
      className={`zh${!line.q && (line.n ?? 1) > 1 ? ' multi' : ''}`} style={labelGeometry(ocr, line, height)}>{line.zh}</span>)}
  </span>
}
