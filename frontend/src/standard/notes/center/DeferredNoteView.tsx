import React, { useEffect, useState } from 'react'

export function DeferredNoteView<Props extends object>({ load, label, viewProps, stateClassName = 'detail-module-state' }: {
  load: () => Promise<{ default: React.ComponentType<Props> }>
  label: string
  viewProps: Props
  stateClassName?: string
}) {
  const [View, setView] = useState<React.ComponentType<Props>>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => setFailed(true), 30_000)
    void load().then(({ default: view }) => {
      if (active) setView(() => view)
    }).catch(() => { if (active) setFailed(true) }).finally(() => window.clearTimeout(timer))
    return () => { active = false; window.clearTimeout(timer) }
  }, [load])
  if (View) return <View {...viewProps} />
  return failed ? <div className={stateClassName} role="alert">{label}加载失败 <button type="button" onClick={() => window.location.reload()}>重新加载</button></div>
    : <div className={stateClassName} role="status">正在加载{label}…</div>
}
