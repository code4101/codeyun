import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { mountSyncSheet, SyncSheetProps } from './mountSyncSheet'

type MountedSheet = ReturnType<typeof mountSyncSheet>

export function SyncSheet({ services, workbookId, sheetId, emptyText, settingsRequest }: SyncSheetProps & {
  services: ReactRouteServices
  settingsRequest: number
}) {
  const host = useRef<HTMLDivElement>(null)
  const route = useRef(services)
  const [sheet, setSheet] = useState<MountedSheet | null>(null)
  const [failure, setFailure] = useState('')
  const [settingsDenied, setSettingsDenied] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const lastSettings = useRef(0)

  useLayoutEffect(() => { route.current = services }, [services])
  useEffect(() => {
    const container = host.current
    if (!container) return
    const controller = new AbortController()
    let mounted: MountedSheet | undefined
    void import('./mountSyncSheet').then(({ mountSyncSheet }) => {
      if (controller.signal.aborted) return
      mounted = mountSyncSheet(container, { workbookId, sheetId, emptyText }, route.current.account, {
        currentPath: () => route.current.route.fullPath,
        push: path => { if (!controller.signal.aborted) route.current.navigation.push(path) },
      }, controller.signal, () => setSettingsDenied(true))
      if (controller.signal.aborted) mounted.dispose()
      else setSheet(mounted)
    }).catch(error => { if (!controller.signal.aborted) setFailure(errorMessage(error)) })
    return () => {
      controller.abort()
      mounted?.dispose()
    }
  }, [workbookId, sheetId, emptyText, attempt])

  useEffect(() => {
    if (sheet && settingsRequest > lastSettings.current) {
      lastSettings.current = settingsRequest
      setSettingsDenied(false)
      sheet.openSettings()
    }
  }, [sheet, settingsRequest])

  return <>
    {!sheet && (failure
      ? <p role="alert">{failure} <button type="button" onClick={() => { setFailure(''); setAttempt(value => value + 1) }}>重试</button></p>
      : <p role="status">正在加载工作表</p>)}
    {settingsDenied && <p role="status" className="sync-notice">只读权限不能执行此操作</p>}
    <div ref={host} data-eastmoney-sheet-host />
  </>
}
