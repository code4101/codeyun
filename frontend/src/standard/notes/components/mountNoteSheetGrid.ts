import type { ReactRouteServices } from '@/router/reactRoute'
import { mountNoteSheetWorkspace } from './mountNoteSheetWorkspace'
import type { NoteSheetGridEvents, NoteSheetGridHandle, NoteSheetGridProps, NoteSheetNavigation } from './noteSheetGridContract'

/** The shared grid owns cell edits, drafts, undo and acknowledged server saves. */
export function mountNoteSheetGrid(
  host: HTMLElement,
  props: NoteSheetGridProps,
  events: NoteSheetGridEvents,
  account: ReactRouteServices['account'],
  navigation: NoteSheetNavigation,
  signal: AbortSignal,
) {
  signal.throwIfAborted()
  const workspaceProps = (sheet: NoteSheetGridProps) => ({
    ...sheet, navigation, defaultHeightMode: 'fill' as const, runtimeHeightMode: 'fill' as const,
  })
  const { controller, dispose } = mountNoteSheetWorkspace(host, workspaceProps(props), account, {
    missing: events.onMissing,
    loadError: events.onLoadError,
    sheetSync: events.onSheetSync,
  })
  const handle: NoteSheetGridHandle = {
    flush: controller.flush,
    async rename(title) {
      if (controller.isLoading) throw new Error('工作表正在加载，请稍后重试')
      await controller.renameWorksheetTitle(title)
    },
    configure() { if (controller.canEditConfig) controller.openSheetSettings() },
    definedNames() { if (controller.canEditConfig) void controller.openDefinedNamesDialog() },
    hideEmptyColumns() { if (controller.canEditConfig) controller.hideEmptyColumns() },
    detectOptionFilters() { if (controller.canEditConfig) controller.detectAndSetOptionFilters() },
  }
  return {
    ...handle,
    update(next: NoteSheetGridProps) { controller.update(workspaceProps(next)) },
    dispose,
  }
}
