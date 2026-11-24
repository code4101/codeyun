import type { ReactRouteLoader, RootReactRouteServices } from './reactRoute'

export const rootPages: readonly { path: string; name?: string; load: ReactRouteLoader<RootReactRouteServices> }[] = [
  { path: '/login', name: 'Login', load: () => import('@/standard/account/authRoutes').then(module => ({ default: module.LoginPage })) },
  { path: '/register', name: 'Register', load: () => import('@/standard/account/authRoutes').then(module => ({ default: module.RegisterPage })) },
  { path: '/403', name: 'Forbidden', load: () => import('@/standard/account/forbidden/ForbiddenScreen') },
  { path: '/kq5034/feedback', load: () => import('@/standard/attendance/feedback/route') },
]
