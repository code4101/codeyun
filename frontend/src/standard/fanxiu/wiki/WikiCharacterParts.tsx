import React, { useState, type ReactNode } from 'react'
import { getFanxiuResourceIconUrl } from '@/api/fanxiu/catalogCommon'

export function CharacterIcon({ name, icon, className, alt = name, lazy }: {
  name?: string; icon?: string; className: string; alt?: string; lazy?: boolean
}) {
  const [image, setImage] = useState<{ src: string; loaded: boolean }>()
  const src = getFanxiuResourceIconUrl(icon)
  const loaded = image?.src === src && image?.loaded
  const broken = image?.src === src && image?.loaded === false
  const initial = Array.from(String(name || '').replace(/[【】\s]/g, '') || '凡')[0]
  return <span className={`${className}${loaded ? ' icon-loaded' : ''}`}>
    <span className="icon-fallback" aria-hidden={loaded || undefined}>{initial}</span>
    {src && !broken && <img src={src} alt={alt} loading={lazy ? 'lazy' : undefined}
      onLoad={() => setImage({ src, loaded: true })} onError={() => setImage({ src, loaded: false })} />}
  </span>
}

export function CharacterSection({ title, count, children }: { title: string; count: string; children: ReactNode }) {
  return <section className="object-section"><div className="section-row"><h4>{title}</h4><span className="section-count">{count}</span></div>
    {children}
  </section>
}
