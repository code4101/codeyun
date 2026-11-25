import React, { useEffect, useState } from 'react'
import { encyclopediaLinks, loadCountrySummary, type CountrySummary } from './countryEncyclopedia'
import './encyclopedia.css'

export function EncyclopediaSummary({ title }: { title: string }) {
  const [result, setResult] = useState<{ title: string; summary: CountrySummary | null } | null>(null)
  const links = encyclopediaLinks(title)
  const current = result?.title === title ? result : null
  const summary = current?.summary
  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 8000)
    let active = true
    void loadCountrySummary(title, controller.signal).then(data => {
      if (active) setResult({ title, summary: data })
    }, () => { if (active) setResult({ title, summary: null }) }).finally(() => window.clearTimeout(timer))
    return () => { active = false; controller.abort(); window.clearTimeout(timer) }
  }, [title])
  return <section className="encyclopedia" aria-label="百科简介" aria-live="polite" aria-busy={!current}>
    {summary ? <p className="extract">{summary.text}</p> :
      <p className="muted">{current ? '百科简介暂不可用，可通过下方链接查看。' : '正在加载百科简介…'}</p>}
    <div className="encyclopedia-links"><a href={links.wikipedia} target="_blank" rel="noopener noreferrer">维基百科 ↗</a>
      <a href={links.baidu} target="_blank" rel="noopener noreferrer">百度百科 ↗</a></div>
    {summary && <p className="muted">简介摘自维基百科（<a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener noreferrer">CC BY-SA</a>）。</p>}
  </section>
}
