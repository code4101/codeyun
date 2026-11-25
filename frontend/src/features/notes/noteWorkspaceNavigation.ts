import type { InjectionKey } from 'vue'
import type { RouteNavigation } from '@/router/reactRoute'

interface NoteWorkspaceNavigation {
  openLogin: () => void
  documentHref: (id: string) => string
}

export const noteWorkspaceNavigationKey: InjectionKey<NoteWorkspaceNavigation> = Symbol('note-workspace-navigation')

export function noteWorkspaceNavigation(navigation: RouteNavigation, currentPath: () => string, signal: AbortSignal): NoteWorkspaceNavigation {
  return {
    openLogin() {
      if (!signal.aborted) navigation.push(`/login?${new URLSearchParams({ redirect: currentPath() })}`)
    },
    documentHref: id => navigation.resolve(`/doc/${encodeURIComponent(id)}`),
  }
}
