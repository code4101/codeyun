import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { jwtDecode } from 'jwt-decode'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import type { StudyDockSurfaces, mountVideoStudyDock } from './mountVideoStudyDock'
import { StudyVideo } from './StudyVideo'
import { createVideoPlaybackPositions } from './videoTimeline'
import '@/features/reader/readerTheme.css'
import './subtitleStage.css'
import './videoStudy.css'

const defaultVideo = 'BV17C4P6CE5f'
const emptySurfaces: StudyDockSurfaces = { player: null, comments: null }
type StudyDock = ReturnType<typeof mountVideoStudyDock>

export default function VideoStudyRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <VideoWorkspace key={generation} {...services} />
}

function VideoWorkspace({ route, navigation, account }: ReactRouteServices) {
  const [owner] = useState(() => {
    const { token, user } = account.getSnapshot()
    let subject: string | undefined
    try { if (token) subject = jwtDecode(token).sub } catch { /* Non-JWT sessions can use the profile ID. */ }
    return String(subject || user?.id || 'owner')
  })
  const id = String(route.query.id || defaultVideo)
  const [bookmarks] = useState(() => createVideoPlaybackPositions(owner))
  const [positions, setPositions] = useState(bookmarks.readAll)
  const [dock, setDock] = useState<StudyDock>()
  const [surfaces, setSurfaces] = useState(emptySurfaces)
  const [loadError, setLoadError] = useState(false)
  const [attempt, retry] = useState(0)
  const host = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let alive = true
    let instance: StudyDock | undefined
    void import('./mountVideoStudyDock').then(({ mountVideoStudyDock }) => {
      if (!alive || !host.current) return
      instance = mountVideoStudyDock(host.current, owner, next => { if (alive) setSurfaces(next) })
      setDock(instance)
    }).catch(() => { if (alive) setLoadError(true) })
    return () => { alive = false; instance?.dispose() }
  }, [owner, attempt])

  useEffect(() => {
    function syncPosition(event: StorageEvent) {
      if (event.storageArea === localStorage && (event.key === null || event.key.startsWith(bookmarks.prefix))) {
        setPositions(bookmarks.readAll())
      }
    }
    window.addEventListener('storage', syncPosition)
    return () => window.removeEventListener('storage', syncPosition)
  }, [bookmarks])

  const positionsRef = useRef(positions)
  positionsRef.current = positions
  const savePosition = useCallback((videoId: string, seconds: number) => {
    if (positionsRef.current[videoId] === seconds) return
    const next = { ...positionsRef.current, [videoId]: seconds }
    positionsRef.current = next
    bookmarks.save(videoId, seconds)
    setPositions(next)
  }, [bookmarks])

  function openResource(videoId: string) {
    navigation.push(compatibilityHref({ path: route.path, query: { ...route.query, id: videoId }, hash: route.hash }))
  }

  return <main className="study-workspace library-reader-theme-dialog is-reader-theme-standard">
    {loadError ? <p role="alert" className="study-error">视频学习工作区加载失败。 <button type="button" onClick={() => {
      setLoadError(false)
      retry(value => value + 1)
    }}>重试</button></p> : !dock && <p role="status" className="study-status">正在加载视频学习工作区…</p>}
    <div className="study-dock-host" ref={host} />
    <StudyVideo key={id} id={id} owner={owner} dock={dock} surfaces={surfaces} positions={positions}
      savePosition={savePosition} openResource={openResource} />
  </main>
}
