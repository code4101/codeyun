import type { ReactRouteServices } from '@/router/reactRoute'
import { mountNoteSheetWorkspace } from '../../notes/components/mountNoteSheetWorkspace'
import type { NoteSheetNavigation } from '../../notes/components/noteSheetGridContract'

export interface SyncSheetProps {
  workbookId: number
  sheetId: number
  emptyText: string
}

/** Keep the grid runtime behind the first available workbook tab. */
export function mountSyncSheet(
  host: HTMLElement,
  props: SyncSheetProps,
  account: ReactRouteServices['account'],
  navigation: NoteSheetNavigation,
  signal: AbortSignal,
  onSettingsDenied: () => void,
) {
  signal.throwIfAborted()

  let loaded = false
  let pendingSettings = false
  const { controller, dispose } = mountNoteSheetWorkspace(host, {
    ...props, navigation, defaultHeightMode: 'content', showSheetMenu: false,
  }, account, {
    sheetSync() {
      loaded = true
      // Initial sheet detail can be applied synchronously during mounting.
      queueMicrotask(openPendingSettings)
    },
  }, 'eastmoney-sheet-workspace')
  function openPendingSettings() {
    if (!pendingSettings || !loaded || signal.aborted || controller.isLoading) return
    pendingSettings = false
    if (controller.canEditConfig) controller.openSheetSettings()
    else onSettingsDenied()
  }
  const stopWatching = controller.watchLoading(openPendingSettings)
  return {
    openSettings() {
      pendingSettings = true
      openPendingSettings()
    },
    dispose() {
      stopWatching()
      dispose()
    },
  }
}
