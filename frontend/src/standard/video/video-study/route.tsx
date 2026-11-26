import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { jwtDecode } from 'jwt-decode'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { VideoStudyDock, type StudyDockModel } from './VideoStudyDock'
import { StudyVideo } from './StudyVideo'
import { createVideoPlaybackPositions } from './videoTimeline'
import '@/features/reader/readerTheme.css'
import './subtitleStage.css'
import './videoStudy.css'

const defaultVideo = 'BV17C4P6CE5f'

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
  const [dockModel, setDockModel] = useState<StudyDockModel>()
  const [player, setPlayer] = useState<HTMLDivElement | null>(null)
  const [comments, setComments] = useState<HTMLDivElement | null>(null)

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
    <VideoStudyDock owner={owner} model={dockModel} onPlayer={setPlayer} onComments={setComments} />
    <StudyVideo key={id} id={id} owner={owner} updateDock={setDockModel} surfaces={{ player, comments }} positions={positions}
      savePosition={savePosition} openResource={openResource} />
  </main>
}
