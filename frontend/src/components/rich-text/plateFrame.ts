const channel = 'codeyun.plate'
const version = 1

export const plateFrameUrl = (session: string) => `/plugins/project-graph/plate.html?session=${encodeURIComponent(session)}`

export function isPlateFrameMessage(frame: HTMLIFrameElement | null | undefined, session: string, event: MessageEvent) {
  const message = event.data
  return !!frame && event.source === frame.contentWindow && event.origin === location.origin
    && message?.channel === channel && message.version === version && message.session === session
}

export function postPlateFrame(frame: HTMLIFrameElement | null | undefined, session: string, type: string, payload?: unknown, id?: string) {
  frame?.contentWindow?.postMessage({ channel, version, session, type, payload, id }, location.origin)
}

export function plateFrameTheme(frame: HTMLIFrameElement | null | undefined) {
  const style = getComputedStyle(frame ?? document.documentElement)
  const read = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback
  return {
    background: read('--reader-content', read('--el-bg-color', '#fff')),
    panel: read('--reader-panel', read('--el-fill-color-light', '#f5f7fa')),
    text: read('--reader-text', read('--el-text-color-primary', '#303133')),
    border: read('--reader-border', read('--el-border-color', '#dcdfe6')),
    dark: !!frame?.closest('.is-reader-theme-dark, .dark'),
  }
}

export type PlateFrameSnapshot = { value?: unknown; contentKey?: string; loadId?: number; markdown?: string }
export type PlateFrameWindow = Window & {
  codeyunPlateSnapshot?: (session: string) => PlateFrameSnapshot | null
  codeyunPlateWaitForImages?: (session: string) => Promise<void>
}
