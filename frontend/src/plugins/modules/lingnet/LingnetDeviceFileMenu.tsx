import React, { useRef, useState } from 'react'

export function LingnetDeviceFileMenu({ reachable, peerName, sendFiles, sendPath }: {
  reachable: boolean
  peerName: string
  sendFiles: (files: File[]) => void
  sendPath: (path: string, local: boolean) => void
}) {
  const [open, setOpen] = useState(false)
  const [local, setLocal] = useState(true)
  const input = useRef<HTMLInputElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const pathInput = useRef<HTMLInputElement>(null)

  function openPath(onThisDevice: boolean) {
    setOpen(false)
    setLocal(onThisDevice)
    if (pathInput.current) pathInput.current.value = ''
    dialog.current?.showModal()
    pathInput.current?.focus()
  }

  return <div className="file-menu" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }} onKeyDown={event => {
    if (event.key === 'Escape' && open) { event.stopPropagation(); setOpen(false); toggle.current?.focus() }
  }}>
    <button type="button" ref={toggle} aria-expanded={open && reachable} disabled={!reachable}
      onClick={() => setOpen(value => !value)}>文件 <span aria-hidden="true">⌄</span></button>
    <input ref={input} type="file" multiple hidden tabIndex={-1} onChange={event => {
      sendFiles(Array.from(event.currentTarget.files ?? []))
      event.currentTarget.value = ''
    }} />
    {open && reachable && <div className="file-options" aria-label="文件操作">
      <button type="button" onClick={() => { setOpen(false); input.current?.click(); toggle.current?.focus() }}>选择文件发送…</button>
      <button type="button" onClick={() => openPath(true)}>发送本机路径…</button>
      <button type="button" onClick={() => openPath(false)}>从对方取回…</button>
    </div>}
    <dialog ref={dialog} aria-label={local ? '发送本机文件或目录' : `从 ${peerName} 取回`}>
      <form onSubmit={event => {
        event.preventDefault()
        const path = pathInput.current?.value.trim()
        if (!path || !reachable) return
        dialog.current?.close()
        sendPath(path, local)
      }}>
        <label>
          <strong>{local ? '发送本机文件或目录' : `从 ${peerName} 取回`}</strong>
          <input ref={pathInput} required aria-label="绝对路径"
            placeholder={local ? '本机绝对路径，目录会打包成 zip' : '对方设备上的绝对路径，目录会打包成 zip'} />
        </label>
        <div className="path-ops">
          <button type="button" onClick={() => dialog.current?.close()}>取消</button>
          <button type="submit" className="primary" disabled={!reachable}>确定</button>
        </div>
      </form>
    </dialog>
  </div>
}
