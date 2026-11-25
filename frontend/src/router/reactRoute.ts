import type { ComponentType } from 'react'
import type { AuthMode, AuthValues } from '@/standard/account/AuthScreen'
import type { AccountSession } from '@/features/account/accountSession'
import type { NavigationPreferences } from '@/features/account/navigationPreferences'
import type { BrowserQuery } from './resolveCompatibility'

export interface ReactRouteLocation {
  path: string
  fullPath: string
  query: BrowserQuery
  params: Record<string, string | string[]>
  hash: string
}

export interface RouteNavigation {
  push: (path: string) => void
  replace: (path: string) => void
  /** Normalize the committed location only while it remains the active destination. */
  replaceCurrent?: (from: string, path: string) => void
  resolve: (path: string) => string
  /** Return false to retain the current view and address. */
  beforeLeave?: (guard: (destination: string) => boolean | Promise<boolean>) => () => void
}

export interface ReactRouteServices {
  account: AccountSession
  refreshFeatureAccess: () => Promise<unknown>
  navigationPreferences: NavigationPreferences
  route: ReactRouteLocation
  navigation: RouteNavigation
}

export type ReactRouteView = ComponentType<ReactRouteServices>
export interface RootReactRouteServices {
  isAuthenticated: boolean
  goBack: () => void
  goToAccountEntry: () => void
  navigate: (path: string) => void
  authenticate: (mode: AuthMode, values: AuthValues) => Promise<string | null>
}

export type ReactRouteLoader<Props = ReactRouteServices> = () => Promise<{ default: ComponentType<Props> }>

declare module 'vue-router' {
  interface RouteMeta {
    reactRoute?: ReactRouteLoader
    reactRootRoute?: ReactRouteLoader<RootReactRouteServices>
  }
}

type Load<Props> = { promise: Promise<ComponentType<Props>>; view?: ComponentType<Props> }
// Each key fixes its props, even though the cache stores both kinds of route.
const loads = new WeakMap<object, unknown>()

export function loadReactRoute<Props>(loader: ReactRouteLoader<Props>): Promise<ComponentType<Props>> {
  const previous = loads.get(loader) as Load<Props> | undefined
  if (previous) return previous.promise
  const current: Load<Props> = {
    promise: Promise.resolve().then(loader).then(({ default: view }) => {
      if (!view) throw new Error('React 路由缺少页面组件')
      current.view = view
      return view
    }).catch(error => {
      loads.delete(loader)
      throw error
    }),
  }
  loads.set(loader, current)
  return current.promise
}

export function loadedReactRoute<Props>(loader: ReactRouteLoader<Props>): ComponentType<Props> {
  const view = (loads.get(loader) as Load<Props> | undefined)?.view
  if (!view) throw new Error('路由尚未加载完成')
  return view
}

// The router resolves assets for guards and error recovery; React owns the view.
const placeholder = { name: 'ReactRoutePlaceholder', render: () => null }
export function resolveReactRouteComponent<Props>(loader: ReactRouteLoader<Props>) {
  return async () => {
    await loadReactRoute(loader)
    return placeholder
  }
}

export function rootReactRoute(loader: ReactRouteLoader<RootReactRouteServices>) {
  return {
    component: resolveReactRouteComponent(loader),
    meta: { requiresAuth: false, skipFeatureAccess: true, reactRootRoute: loader },
  }
}
