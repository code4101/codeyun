import { routeAccessStatus } from './routeAccess'

export type AppGateState = 'loading' | 'allowed' | 'denied' | 'access-error' | 'route-error'

export function getAppGateState(
  route: Parameters<typeof routeAccessStatus>[0],
  user: Parameters<typeof routeAccessStatus>[1],
  access: Parameters<typeof routeAccessStatus>[2] & { error: string | null; isVerificationPending: boolean },
  routeError: string,
): AppGateState {
  if (routeError) return 'route-error'
  if (!route.matched.length) return 'loading'
  const status = routeAccessStatus(route, user, access)
  if (status !== 'unverified') return status
  return access.error && !access.isVerificationPending ? 'access-error' : 'loading'
}
