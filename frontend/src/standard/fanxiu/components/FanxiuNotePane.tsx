import React, { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { FanxiuNoteEditorProps, FanxiuNoteEditor } from './FanxiuNoteEditor'

export function FanxiuNotePane(props: FanxiuNoteEditorProps & { className?: string }) {
  const [Editor, setEditor] = useState<typeof FanxiuNoteEditor>()
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    void import('./FanxiuNoteEditor').then(({ FanxiuNoteEditor }) => {
      if (active) setEditor(() => FanxiuNoteEditor)
    }).catch(reason => {
      if (active) setError(errorMessage(reason))
    })
    return () => { active = false }
  }, [])

  return <div className={props.className} aria-busy={!Editor && !error}>
    {error && <p role="alert">{error}</p>}
    {!Editor && !error && <p role="status">文档加载中…</p>}
    {Editor && <Editor {...props} />}
  </div>
}
