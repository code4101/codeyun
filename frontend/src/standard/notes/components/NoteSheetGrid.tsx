import React, { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { mountNoteSheetGrid } from './mountNoteSheetGrid'
import type { NoteSheetGridEvents, NoteSheetGridHandle, NoteSheetGridProps } from './noteSheetGridContract'

type MountedGrid = Awaited<ReturnType<typeof mountNoteSheetGrid>>

type GridProps = NoteSheetGridProps & Partial<NoteSheetGridEvents> & {
  services: ReactRouteServices
  ref: Ref<NoteSheetGridHandle>
  onNavigate?: (path: string) => void
}

export function NoteSheetGrid({ ref, services, onNavigate, onMissing, onLoadError, onSheetSync, ...props }: GridProps) {
  const host = useRef<HTMLDivElement>(null)
  const grid = useRef<MountedGrid | null>(null)
  const latest = useRef({ props, services, onNavigate, onMissing, onLoadError, onSheetSync })
  const [stage, setStage] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [failure, setFailure] = useState('')
  const [attempt, setAttempt] = useState(0)
  const { sheetId, workbookId, workbookTitle, accessCapabilities, initialDetail, initialWorkspaceView, showSheetMenu,
    independentAttendance, showBackButton, showUserIdentity, backTo, backLabel } = props
  const fullPath = services.route.fullPath
  useLayoutEffect(() => { latest.current = { props, services, onNavigate, onMissing, onLoadError, onSheetSync } })
  useEffect(() => {
    const element = host.current
    if (!element) return
    const controller = new AbortController()
    const signal = controller.signal
    let mounted: MountedGrid | undefined
    void import('./mountNoteSheetGrid').then(async ({ mountNoteSheetGrid }) => {
      signal.throwIfAborted()
      const current = latest.current
      mounted = await mountNoteSheetGrid(element, current.props, {
        onMissing: id => { if (!signal.aborted) latest.current.onMissing?.(id) },
        onLoadError: error => { if (!signal.aborted) latest.current.onLoadError?.(error) },
        onSheetSync: sheet => { if (!signal.aborted) latest.current.onSheetSync?.(sheet) },
      }, current.services, path => {
        const live = latest.current
        if (!signal.aborted) (live.onNavigate ?? live.services.navigation.push)(path)
      }, signal)
      if (signal.aborted) mounted.dispose()
      else {
        grid.current = mounted
        mounted.update(latest.current.props, latest.current.services.route.fullPath)
        setStage('ready')
      }
    }).catch(error => {
      if (signal.aborted) return
      setFailure(errorMessage(error) || '加载工作表编辑器失败')
      setStage('failed')
    })
    return () => {
      controller.abort()
      if (mounted && grid.current === mounted) {
        grid.current = null
        mounted.dispose()
      }
    }
  }, [attempt])
  useLayoutEffect(() => {
    grid.current?.update({ sheetId, workbookId, workbookTitle, accessCapabilities, initialDetail, initialWorkspaceView, showSheetMenu,
      independentAttendance, showBackButton, showUserIdentity, backTo, backLabel }, fullPath)
  }, [sheetId, workbookId, workbookTitle, accessCapabilities, initialDetail, initialWorkspaceView, showSheetMenu,
    independentAttendance, showBackButton, showUserIdentity, backTo, backLabel, fullPath])
  useImperativeHandle(ref, () => ({
    async flush() { await grid.current?.flush() },
    async rename(title) {
      if (!grid.current) throw new Error('工作表正在加载，请稍后重试')
      await grid.current.rename(title)
    },
    configure() { grid.current?.configure() },
    definedNames() { grid.current?.definedNames() },
    hideEmptyColumns() { grid.current?.hideEmptyColumns() },
    detectOptionFilters() { grid.current?.detectOptionFilters() },
  }), [])
  return <>
    {stage === 'loading' && <p role="status">正在加载工作表编辑器…</p>}
    {stage === 'failed' && <p role="alert">{failure} <button type="button" onClick={() => {
      setStage('loading')
      setAttempt(value => value + 1)
    }}>重试</button></p>}
    <div ref={host} className="react-note-sheet-grid" />
  </>
}
