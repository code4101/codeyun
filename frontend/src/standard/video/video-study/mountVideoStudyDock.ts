import { createApp, defineAsyncComponent, h, ref, shallowRef, watch } from 'vue'
import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'
import { VueWorkspaceMenuHost } from '@/components/editor-workspace/VueWorkspaceMenuHost'
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { contextMenuDirective } from '@/directives/contextMenu'
import { isLocalStudy, type Keyframe, type VideoStudy } from './studyVideoTypes'
import type VideoResourcesComponent from './VideoResourcesTool.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/menu/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const VideoResources = defineAsyncComponent(() => import('./VideoResourcesTool.vue'))
const Transcript = defineAsyncComponent(() => import('./TranscriptTool.vue'))

export interface StudyDockSurfaces {
  player: HTMLElement | null
  comments: HTMLElement | null
}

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
  { id: 'resources', group: 'bilibili', title: 'B 站', icon: 'bilibili' },
  { id: 'chan-resources', group: 'chan', title: '禅课', icon: 'lotus' },
  { id: 'titan-resources', group: 'titan', title: '进击的巨人', icon: 'library' },
] as const

/** Keep the existing dock, resource trees and editable transcript until their shared controls are ported. */
export function mountVideoStudyDock(host: HTMLElement, owner: string, onSurfaces: (surfaces: StudyDockSurfaces) => void) {
  const model = shallowRef<StudyDockModel>()
  const player = ref<HTMLElement | null>(null)
  const comments = ref<HTMLElement | null>(null)
  const workspace = ref<InstanceType<typeof DockWorkspace>>()
  type ResourcePanel = InstanceType<typeof VideoResourcesComponent>
  const resourcePanels = resources.map(resource => ({ ...resource, panel: ref<ResourcePanel>() }))

  const app = createApp({
    setup() {
      const layoutKey = `codeyun.video-study.dock:${owner}`
      const dock = useDockLayout(layoutKey, [
        ...resources.map(resource => ({ ...resource, position: 'left' as const, open: true })),
        { id: 'subtitles', title: '字幕', icon: 'subtitles', position: 'right', open: true },
        { id: 'comments', title: '评论', icon: 'chat', position: 'bottom' },
      ])
      try { if (!localStorage.getItem(layoutKey)) dock.resize('right', 420) } catch { /* Layout remains available. */ }
      watch([player, comments], ([player, comments]) => onSurfaces({ player, comments }), { flush: 'post' })
      watch(() => model.value?.id, id => {
        if (!id) return
        if (isLocalStudy(id)) dock.close('comments')
        if (id.startsWith('titan-')) dock.open('titan-resources')
      }, { flush: 'post' })

      function items(current: StudyDockModel): WorkspaceMenuItem[] {
        const local = isLocalStudy(current.id)
        const localMedia = current.study?.media_url
        return [
          { id: 'file', label: '文件', children: [
            ...(!local ? [{ id: 'original', label: '在 B 站打开原视频' }] : []),
            ...(current.study && !local && !localMedia ? [{
              id: 'download', label: current.cacheBusy ? '后台下载中…' : '下载到本机', disabled: current.cacheBusy,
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
          { id: 'tools', label: '工具', children: dock.tools.filter(tool => !local || tool.id !== 'comments')
            .map(tool => ({ id: `tool:${tool.id}`, label: `${dock.visible(tool.id) ? '✓ ' : ''}${tool.title}` })) },
          { id: 'window', label: '窗口', children: dockWindowMenuItems(dock) },
        ]
      }

      function runCommand(command: string) {
        if (executeDockWindowCommand(dock, command)) return
        if (command.startsWith('tool:')) dock.open(command.slice(5))
        else model.value?.onCommand(command)
      }

      function findResources(event: KeyboardEvent) {
        if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey
          || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'f') return
        const target = event.target instanceof Element ? event.target : null
        if (target && target !== document.body && !host.closest('.study-workspace')?.contains(target)) return
        const toolId = target?.closest('[data-dock-tool]')?.getAttribute('data-dock-tool')
        const resource = resourcePanels.find(({ id, panel }) =>
          (!toolId || toolId === id) && panel.value && workspace.value?.isToolVisible(id))
        if (!resource?.panel.value) return
        event.preventDefault()
        void resource.panel.value.openSearch()
      }
      document.addEventListener('keydown', findResources)
      cleanup = () => document.removeEventListener('keydown', findResources)

      return () => {
        const current = model.value
        if (!current) return null
        const resourceSlots = Object.fromEntries(resourcePanels.map(({ id, group, panel }) => [id,
          () => h(VideoResources, { group, ref: panel, selectedId: current.id, ownerId: owner,
            positions: current.positions, onOpen: current.openResource }),
        ]))
        const bilibili = resourcePanels[0]?.panel.value
        return [
          h(VueWorkspaceMenuHost, { items: items(current), onSelect: runCommand }),
          h(DockWorkspace, { dock, ref: workspace, mobileTools: true }, {
            ...resourceSlots,
            'resources-title': () => h('span', { class: 'video-resources-heading' }, [
              'B 站',
              h('button', { type: 'button', class: 'video-resource-add', 'aria-label': '新视频', title: '新视频',
                disabled: !bilibili || bilibili.importing, onClick: () => { void bilibili?.add() } }, '+'),
            ]),
            default: () => h('div', { ref: player }),
            subtitles: ({ active }: { active: boolean }) => current.study?.subtitle_status === 'unavailable'
              ? h('p', { class: 'study-hint' }, '暂无独立字幕')
              : current.study && h(Transcript, { key: current.id, editable: true, videoId: current.id,
                segments: current.study.segments, subtitleStatus: current.study.subtitle_status,
                subtitleStage: current.study.subtitle_stage, currentSentence: current.activeSentence,
                currentFragment: current.activeFragment, active, frames: current.frames,
                onSeek: current.seek, onDeleteFrame: current.deleteFrame }),
            comments: () => h('div', { ref: comments, class: 'study-comments-surface' }),
          }),
        ]
      }
    },
  })
  let cleanup: (() => void) | undefined
  app.directive('context-menu', contextMenuDirective)
  app.mount(host)
  return {
    update(next: StudyDockModel) { model.value = next },
    dispose() { cleanup?.(); app.unmount() },
  }
}
