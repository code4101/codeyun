import React, { useLayoutEffect, useRef, type ComponentProps } from 'react'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import './readerDockLayout.css'

export interface ReaderDockTargets {
  header: HTMLElement
  shelf: HTMLElement
  settings: HTMLElement
}

interface CentralViews {
  active: boolean
  shelfActive: boolean
  settingsActive: boolean
  fontSize?: number
  onFontSize?: (value: number) => void
  register: (targets: ReaderDockTargets, fontSize?: number, onFontSize?: (value: number) => void) => () => void
}

/** The central destinations stay mounted when the user opens the shelf or settings. */
export function ReaderDockLayout({ central, ...dock }: ComponentProps<typeof WorkbenchDock> & { central?: CentralViews }) {
  const header = useRef<HTMLDivElement>(null)
  const shelf = useRef<HTMLDivElement>(null)
  const settings = useRef<HTMLDivElement>(null)
  const active = central?.active
  const register = central?.register
  const fontSize = central?.fontSize
  const onFontSize = central?.onFontSize
  useLayoutEffect(() => {
    if (active && register && header.current && shelf.current && settings.current) {
      return register({ header: header.current, shelf: shelf.current, settings: settings.current }, fontSize, onFontSize)
    }
  }, [active, register, fontSize, onFontSize])

  if (!central) return <WorkbenchDock {...dock} />
  return <WorkbenchDock {...dock} header={<div ref={header} style={{ display: dock.contentOnly ? 'none' : undefined }} />}>
    <div ref={shelf} className="reader-functional-content" style={{ display: central.shelfActive ? undefined : 'none' }} />
    <div ref={settings} className="reader-settings-content" style={{ display: central.settingsActive ? undefined : 'none' }} />
    <div className="reader-document-content" style={{ display: central.shelfActive || central.settingsActive ? 'none' : undefined }}>
      {dock.children}
    </div>
  </WorkbenchDock>
}
