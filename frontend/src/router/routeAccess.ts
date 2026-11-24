import { findPermissionKeyByRoutePath } from '@/features/access/permissionRegistry'

interface AccessRoute {
  path: string
  matched: readonly { meta: Readonly<Record<string, unknown>> }[]
}

export function getMatchedPermissionKey(route: AccessRoute) {
  for (const record of [...route.matched].reverse()) {
    if (typeof record.meta.permissionKey === 'string' && record.meta.permissionKey) return record.meta.permissionKey
  }
  return findPermissionKeyByRoutePath(route.path)
}

export function routeAccessStatus(
  route: AccessRoute,
  user: { isAuthenticated: boolean },
  access: { isVerified: boolean; context: { subject: { is_superuser: boolean } } | null; isAllowed: (key: string) => boolean },
) {
  const admin = route.matched.some(record => record.meta.requiresAdmin)
  const feature = !route.matched.some(record => record.meta.skipFeatureAccess)
  if ((admin || route.matched.some(record => record.meta.requiresAuth)) && !user.isAuthenticated) return 'denied'
  if (!feature && !admin) return 'allowed'
  const key = feature ? getMatchedPermissionKey(route) : null
  if (feature && !key) return 'denied'
  if (!access.isVerified) return 'unverified'
  if ((admin && !access.context?.subject.is_superuser) || (key && !access.isAllowed(key))) return 'denied'
  return 'allowed'
}
