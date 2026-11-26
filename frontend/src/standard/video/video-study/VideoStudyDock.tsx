import React, { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import { isDockToolVisible, type DockTool } from '@/components/docking/dockLayout'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import { dockWindowLayoutItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import { isLocalStudy, type Keyframe, type VideoStudy } from './studyVideoTypes'
import type { StudyResourceHandle } from './VideoResourcesTool'

const VideoResources = lazy(() => import('./VideoResourcesTool'))
const Transcript = lazy(() => import('./TranscriptTool'))

export interface StudyDockModel {
  id: string
  positions: Readonly<Record<string, number>>
  study?: VideoStudy
  cacheBusy: boolean
  activeSentence: number
  activeFragment: number
  frames: Keyframe[]
  onCommand: (command: string) => void
  openResource: (id: string) => void
  seek: (seconds: number) => void
  deleteFrame: (frame: Keyframe) => void
}

const resources = [
  { id: 'resources', group: 'bilibili', title: 'B 站', icon: 'bilibili', position: 'left', open: true },
  { id: 'chan-resources', group: 'chan', title: '禅课', icon: 'lotus', position: 'left', open: true },
  { id: 'titan-resources', group: 'titan', title: '进击的巨人', icon: 'library', position: 'left', open: true },
] as const satisfies readonly (DockTool & { group: string })[]

const tools: readonly DockTool[] = [
  ...resources,
  { id: 'subtitles', title: '字幕', icon: 'subtitles', position: 'right', open: true },
  { id: 'comments', title: '评论', icon: 'chat', position: 'bottom' },
]

export function VideoStudyDock({ owner, model, onPlayer, onComments }: {
  owner: string
  model?: StudyDockModel
  onPlayer: (node: HTMLDivElement | null) => void
  onComments: (node: HTMLDivElement | null) => void
}) {
  const [dock] = useState(() => createWorkbenchDockState(`codeyun.video-study.dock:${owner}`, tools, { right: 420 }))
  const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const host = useRef<HTMLDivElement>(null)
  const panels = useRef<Partial<Record<string, StudyResourceHandle>>>({})
  const [bilibili, setBilibili] = useState<StudyResourceHandle | null>(null)
  const [importing, setImporting] = useState(false)
  const bindResource = useCallback((id: string, panel: StudyResourceHandle | null) => {
    if (panel) panels.current[id] = panel
    else delete panels.current[id]
    if (id === 'resources') setBilibili(panel)
  }, [])

  const id = model?.id
  useEffect(() => {
    if (!id) return
    if (isLocalStudy(id)) dock.close('comments')
    if (id.startsWith('titan-')) dock.open('titan-resources')
  }, [id, dock])

  useEffect(() => {
    function findResources(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey
        || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'f') return
      const target = event.target instanceof Element ? event.target : null
      if (target && target !== document.body && !host.current?.contains(target)) return
      const toolId = target?.closest('[data-dock-tool]')?.getAttribute('data-dock-tool')
      const match = resources.find(({ id }) => (!toolId || toolId === id) && panels.current[id]?.visible())
      if (!match) return
      event.preventDefault()
      void panels.current[match.id]?.openSearch()
    }
    document.addEventListener('keydown', findResources)
    return () => document.removeEventListener('keydown', findResources)
  }, [])

  if (!model) return null
  const local = isLocalStudy(model.id)
  const localMedia = model.study?.media_url
  const items: WorkspaceMenuItem[] = [
    { id: 'file', label: '文件', children: [
      ...(!local ? [{ id: 'original', label: '在 B 站打开原视频' }] : []),
      ...(model.study && !local && !localMedia ? [{
        id: 'download', label: model.cacheBusy ? '后台下载中…' : '下载到本机', disabled: model.cacheBusy,
      }] : []),
      { id: 'export', label: '导出字幕 VTT' },
    ] },
    { id: 'playback', label: '播放', children: [
      { id: 'play', label: '播放 / 暂停' },
      ...(!local ? [
        { id: 'online', label: 'B 站直连' },
        ...(localMedia ? [{ id: 'local', label: '本地视频' }] : []),
        { id: 'reconnect', label: '重新连接 B 站' },
      ] : []),
    ] },
    { id: 'tools', label: '工具', children: tools.filter(tool => !local || tool.id !== 'comments').map(tool => ({
      id: `tool:${tool.id}`, label: `${isDockToolVisible(layout, tool.id) ? '✓ ' : ''}${tool.title}`,
    })) },
    { id: 'window', label: '窗口', children: dockWindowLayoutItems(layout) },
  ]

  const current = model
  function tool(toolId: string, active: boolean) {
    const resource = resources.find(item => item.id === toolId)
    if (resource) return <Suspense fallback={null}>
      <VideoResources id={resource.id} group={resource.group} ownerId={owner} selectedId={current.id}
        positions={current.positions} onOpen={current.openResource} onPanel={bindResource}
        onImporting={resource.id === 'resources' ? setImporting : undefined} />
    </Suspense>
    if (toolId === 'comments') return <div ref={onComments} className="study-comments-surface" />
    if (current.study?.subtitle_status === 'unavailable') return <p className="study-hint">暂无独立字幕</p>
    return current.study && <Suspense fallback={null}>
      <Transcript key={current.id} editable videoId={current.id} segments={current.study.segments}
        subtitleStatus={current.study.subtitle_status} subtitleStage={current.study.subtitle_stage}
        currentSentence={current.activeSentence} currentFragment={current.activeFragment} active={active}
        frames={current.frames} onSeek={current.seek} onDeleteFrame={current.deleteFrame} />
    </Suspense>
  }

  return <div ref={host} className="study-dock-host">
    <WorkspaceMenuView items={items} onSelect={command => {
      if (executeDockWindowCommand(dock, command)) return
      if (command.startsWith('tool:')) dock.open(command.slice(5))
      else model.onCommand(command)
    }} />
    <WorkbenchDock layout={layout} request={request} tools={tools} actions={dock} contentScroll="auto" nestedMoveMenu
      renderTool={tool} renderActions={() => null} renderTitle={id => id === 'resources' && <span className="video-resources-heading">
        B 站 <button type="button" className="video-resource-add" aria-label="新视频" title="新视频"
          disabled={!bilibili || importing} onClick={() => { void bilibili?.add() }}>+</button>
      </span>}>
      <div ref={onPlayer} className="study-player-surface" />
    </WorkbenchDock>
  </div>
}
