import { computed, inject, shallowRef, type InjectionKey } from 'vue'
import type { DockController } from '@/components/docking/useDockLayout'
import { isDockToolVisible, locateTool } from '@/components/docking/dockLayout'
import type { ReaderWorkspaceController } from './createReaderWorkspace'

/** Vue document plugins observe the same controller and dock as the React workspace. */
export function createReaderWorkspaceVueView(workspace: ReaderWorkspaceController) {
  const { dock } = workspace
  const snapshot = shallowRef(workspace.getSnapshot())
  const dockSnapshot = shallowRef(dock.getSnapshot())
  const stopWorkspace = workspace.subscribe(() => { snapshot.value = workspace.getSnapshot() })
  const stopDock = dock.subscribe(() => { dockSnapshot.value = dock.getSnapshot() })
  const dockView: DockController = {
    ...dock,
    state: computed(() => dockSnapshot.value.layout),
    toolRequest: computed({ get: () => dockSnapshot.value.request, set: dock.requestTool }),
    tool: id => dock.tools.find(tool => tool.id === id),
    visible: id => isDockToolVisible(dockSnapshot.value.layout, id),
    position: id => locateTool(dockSnapshot.value.layout, id),
    regionOpen: side => {
      const region = dockSnapshot.value.layout.regions[side]
      return region.visible && region.active.length > 0
    },
    open: (id, options) => dock.open(id, options?.exclusive),
    importLegacy() {},
  }
  return {
    open: workspace.open, openShelf: workspace.openShelf, command: workspace.command, dock: dockView,
    get state() { return snapshot.value.state },
    get shelfOpen() { return snapshot.value.shelfOpen },
    get shelfActive() { return snapshot.value.shelfActive },
    get settingsActive() { return snapshot.value.settingsActive },
    dispose() { stopWorkspace(); stopDock() },
  }
}

type ReaderWorkspaceVueView = ReturnType<typeof createReaderWorkspaceVueView>
export const readerWorkspaceKey: InjectionKey<ReaderWorkspaceVueView> = Symbol('reader-workspace')

export function useReaderWorkspace() {
  const workspace = inject(readerWorkspaceKey)
  if (!workspace) throw new Error('Reader workspace provider is missing')
  return workspace
}
