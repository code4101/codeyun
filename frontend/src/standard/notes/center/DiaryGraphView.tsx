import React, { useLayoutEffect, useRef, useState } from 'react'
import StarGraphCanvas from './StarGraphCanvas'
import { mountStarGraphController, type StarGraphControllerOptions } from './starGraphController'
import { createStarGraphViewState } from './starGraphOutlet'

export default function DiaryGraphView({ tabId, graphMode, targetNoteId, repository, details,
  notice, workspaceSignal, owner, token, active, filterTarget }: StarGraphControllerOptions) {
  const [view] = useState(createStarGraphViewState)
  const controller = useRef<ReturnType<typeof mountStarGraphController> | null>(null)
  const viewport = useRef({ active, filterTarget })
  viewport.current = { active, filterTarget }
  useLayoutEffect(() => {
    if (workspaceSignal.aborted) return
    const mounted = mountStarGraphController({ tabId, graphMode, targetNoteId, repository, details,
      notice, workspaceSignal, owner, token, ...viewport.current }, view)
    controller.current = mounted
    return () => { controller.current = null; mounted.dispose() }
  }, [tabId, graphMode, targetNoteId, repository, details, notice, workspaceSignal, owner, token, view])
  useLayoutEffect(() => controller.current?.setViewport({ active, filterTarget }), [active, filterTarget])
  return <div className="star-graph-host"><StarGraphCanvas view={view} /></div>
}
