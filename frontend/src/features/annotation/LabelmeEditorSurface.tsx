import React, { useLayoutEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { LabelmeEditorBinding, MountedLabelmeEditor } from './labelmeEditorContract'

export function LabelmeEditorSurface({ account, binding, mounted }: {
  account: AccountSession
  binding: Omit<LabelmeEditorBinding, 'signal'>
  mounted: RefObject<MountedLabelmeEditor | null>
}) {
  const host = useRef<HTMLDivElement>(null)
  const latest = useRef(binding)
  latest.current = binding
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const generation = account.getGeneration()
    const controller = new AbortController()
    const { signal } = controller
    const dispose = () => {
      controller.abort()
      const editor = mounted.current
      mounted.current = null
      editor?.unmount()
    }
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) dispose() })
    setReady(false)
    setError('')
    void import('./mountLabelmeEditor').then(({ mountLabelmeEditor }) => {
      if (signal.aborted) return
      mounted.current = mountLabelmeEditor(element, {
        state: latest.current.state,
        signal,
        onBrowse: offset => { if (!signal.aborted) latest.current.onBrowse(offset) },
        onCache: (item, value) => { if (!signal.aborted) latest.current.onCache(item, value) },
        onRename: path => { if (!signal.aborted) latest.current.onRename(path) },
        onModeChange: mode => { if (!signal.aborted) latest.current.onModeChange(mode) },
      })
      setReady(true)
    }).catch(reason => { if (!signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); dispose() }
  }, [account, attempt, mounted])

  useLayoutEffect(() => { mounted.current?.update(binding.state) }, [binding.state, mounted])
  return <>
    {error ? <p role="alert">{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试编辑器</button></p>
      : !ready && <p role="status">正在加载标注编辑器…</p>}
    <div ref={host} className="labelme-editor" />
  </>
}
