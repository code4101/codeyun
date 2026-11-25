import React from 'react'
import { fileType } from './fileType'

const symbols = {
  ebook: <><path d="M10 4C7 2 4 2 2 3v13c3-1 5-1 8 1 3-2 5-2 8-1V3c-2-1-5-1-8 1zm0 0v13" /><path d="m4 6 3 1m-3 3 3 1m6-4 3-1m-3 5 3-1" /></>,
  html: <path d="m6 5-5 5 5 5m8-10 5 5-5 5M12 3 8 17" />,
  markdown: <><rect x="1" y="3" width="18" height="14" rx="2" /><path d="M4 13V7l3 3 3-3v6m5-6v6m-2-2 2 2 2-2" /></>,
  image: <><rect x="2" y="2" width="16" height="16" rx="1" /><circle cx="7" cy="7" r="2" /><path d="m3 16 5-5 3 2 3-5 4 8" /></>,
}

export function ResourceFileIcon({ name }: { name: string }) {
  const type = fileType(name)
  if (type === 'prg') {
    return <img className="resource-file-icon" src="/plugins/project-graph/icon.png" alt="" aria-hidden="true" data-file-type="prg" />
  }
  const symbol = type in symbols ? symbols[type as keyof typeof symbols] : <>
    <path d="M4 1.5h8l4 4v13H4zM12 1.5v4h4" />
    {type === 'pdf' ? <text x="10" y="13.5" textAnchor="middle" stroke="none" fill="currentColor" fontSize="5.5" fontWeight="700" fontFamily="sans-serif">PDF</text>
      : <path d="M7 8h6M7 11h6M7 14h4" />}
  </>
  return <svg className={`resource-file-icon ${type}`} data-file-type={type} viewBox="0 0 20 20" aria-hidden="true">{symbol}</svg>
}
