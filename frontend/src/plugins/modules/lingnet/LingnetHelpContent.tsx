import React, { useMemo } from 'react'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import '@lingnet/chat/markdown.css'

export default function LingnetHelpContent({ text }: { text: string }) {
  const html = useMemo(() => {
    const body = text.replace(/^(?:\uFEFF)?---[ \t]*\r?\n(?:[^\n]*\n)*?---[ \t]*(?:\r?\n|$)/, '')
    return DOMPurify.sanitize(marked.parse(body, { async: false }))
  }, [text])
  return <div className="x-md-renderer lingnet-markdown" dangerouslySetInnerHTML={{ __html: html }} />
}
