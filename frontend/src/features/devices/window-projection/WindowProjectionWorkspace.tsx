import React, { useLayoutEffect, useRef, useState, useSyncExternalStore, type RefObject } from 'react'
import { SingleToolDock } from '@/components/docking/SingleToolDock'
import { useDockState } from '@/components/docking/reactDockState'
import type { ReactRouteServices } from '@/router/reactRoute'
import { createWindowProjection, initialProjectionView } from './windowProjectionController'
import { ProjectionToolbar } from './ProjectionToolbar'
import { ProjectionTabs, WindowList } from './ProjectionWindows'
import '@/features/reader/readerTheme.css'
import './windowProjection.css'

export type ProjectionControl = RefObject<ReturnType<typeof createWindowProjection> | null>

export default function WindowProjectionRoute({ account }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <WindowProjectionWorkspace key={generation} />
}

export function WindowProjectionWorkspace() {
  const [view, setView] = useState(initialProjectionView)
  const workspace = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const typingInput = useRef<HTMLTextAreaElement>(null)
  const controller = useRef<ReturnType<typeof createWindowProjection> | null>(null)
  const dock = useDockState('codeyun.desktop-windows.dock.v1', {
    id: 'applications', title: '本机应用窗口', icon: 'library', position: 'left', open: window.innerWidth > 760,
  }, {})

  useLayoutEffect(() => {
    if (!workspace.current || !stage.current || !canvas.current || !typingInput.current) return
    const current = createWindowProjection({
      workspace: workspace.current, stage: stage.current, canvas: canvas.current, typingInput: typingInput.current,
    }, setView)
    controller.current = current
    return () => {
      controller.current = null
      current.dispose()
    }
  }, [])

  useLayoutEffect(() => {
    controller.current?.applyZoomFocus()
  }, [view])

  const { width, height } = view.displaySize
  const viewport = view.viewportSize
  return <div ref={workspace} className="projection library-reader-theme-dialog is-reader-theme-dark">
    <ProjectionToolbar view={view} controller={controller} dock={dock} />
    <SingleToolDock dock={dock} panel={<WindowList view={view} controller={controller} />}>
      <ProjectionTabs tabs={view.openWindows} active={view.selected} controller={controller} />
      {view.error && <p role="alert" className="error">{view.error}</p>}
      <div ref={stage} className="stage">
        <textarea ref={typingInput} className="typing-input" aria-label="远控键盘输入" tabIndex={-1}
          autoComplete="off" autoCapitalize="off" spellCheck={false} />
        <div className="canvas-surface" style={{ width: Math.max(viewport.width, width + 24), height: Math.max(viewport.height, height + 24) }}>
          <canvas ref={canvas} tabIndex={0} hidden={!view.selected}
            style={{ width, height, left: Math.max(12, (viewport.width - width) / 2), top: Math.max(12, (viewport.height - height) / 2) }}
            aria-label="远控窗口，支持直接打字、鼠标操作和 Ctrl+C、Ctrl+V 复制粘贴" />
        </div>
        {!view.selected && <p className="empty-stage">选择窗口后按需同步画面</p>}
      </div>
    </SingleToolDock>
  </div>
}
