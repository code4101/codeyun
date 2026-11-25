import React, { useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { FanxiuNoteEditorProps, mountFanxiuNote } from './mountFanxiuNote'

export function FanxiuNotePane({
  className, ...props
}: FanxiuNoteEditorProps & { className?: string }) {
  const host = useRef<HTMLDivElement>(null)
  const latest = useRef(props)
  const mounted = useRef<ReturnType<typeof mountFanxiuNote> | null>(null)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')

  useLayoutEffect(() => {
    latest.current = props
    mounted.current?.update(props)
  }, [props])

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    let active = true
    void import('./mountFanxiuNote').then(({ mountFanxiuNote }) => {
      if (!active) return
      mounted.current = mountFanxiuNote(element, latest.current)
      setReady(true)
    }).catch(reason => {
      if (active) setError(errorMessage(reason))
    })
    return () => {
      active = false
      mounted.current?.dispose()
      mounted.current = null
    }
  }, [])

  return <div className={className} aria-busy={!ready && !error}>
    {error && <p role="alert">{error}</p>}
    {!ready && !error && <p role="status">文档加载中…</p>}
    <div ref={host} />
  </div>
}
