import { createElement, type ComponentProps } from 'react'
import { openAuthorContact } from '@/features/author-contact/useAuthorContact'
import { loadedReactRoute, type ReactRouteLoader, type ReactRouteLocation, type RouteNavigation } from '@/router/reactRoute'
import { resolveUiPresentation, withUiLevel, type UiPresentationOptions } from '@/router/uiPresentation'
import { AppFrame } from './AppFrame'

type FrameProps = ComponentProps<typeof AppFrame>
type ShellSessions = Pick<FrameProps['sidebar'], 'account' | 'permissions' | 'preferences'>
export interface MainFrameRoute extends ReactRouteLocation {
  name?: string | symbol | null
  meta: UiPresentationOptions & { reactRoute?: ReactRouteLoader; pageLayout?: 'workspace' | 'document' }
  menuPath?: string | null
}

/** The host renders the shell from a committed route. Legacy pages receive only the content target. */
export function createMainFrameRenderer(navigation: RouteNavigation, sessions: ShellSessions, setPageTarget: FrameProps['setPageTarget']) {
  const routeServices = {
    account: sessions.account,
    refreshFeatureAccess: () => sessions.permissions.loadContext(true),
    navigationPreferences: sessions.preferences,
    navigation,
  }

  function action(command: string) {
    if (command === 'contact-author') openAuthorContact()
    else if (command === 'settings') navigation.push('/system/my-account')
    else if (command === 'login') navigation.push('/login')
    else if (command === 'logout') {
      sessions.account.logout()
      navigation.push('/login')
    }
  }

  return (route: MainFrameRoute, loading: FrameProps['loading']) => {
    const { ui, showAppNavigation } = resolveUiPresentation(route.query, route.meta)
    const entryId = Array.isArray(route.query.entry_id) ? route.query.entry_id[0] : route.query.entry_id
    const loader = route.meta.reactRoute
    const menuLocation = (path: string) => path.startsWith('/cluster/') && entryId ? `${path}?${new URLSearchParams({ entry_id: entryId })}` : path
    return createElement(AppFrame, {
      sidebar: {
        ...sessions,
        matchedPath: route.menuPath ?? route.path,
        routePath: route.path,
        routeId: route.fullPath,
        visible: showAppNavigation,
        action,
        hideSidebar: () => navigation.replace(withUiLevel(route.fullPath, 1)),
        resolveHref: path => navigation.resolve(menuLocation(path)),
        navigate(path) {
          const target = menuLocation(path)
          if (route.fullPath !== navigation.resolve(target)) navigation.push(target)
        },
      },
      ui,
      workspace: route.meta.pageLayout === 'workspace',
      loading,
      setPageTarget,
      reactPage: loader ? { View: loadedReactRoute(loader), key: String(route.name ?? route.path), services: { ...routeServices, route } } : null,
    })
  }
}
