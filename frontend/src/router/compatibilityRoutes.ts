export interface CompatibilityRoute {
  scope: 'main' | 'root'
  path: string
  aliases?: string[]
  target: string
  prefix?: boolean
  standalone?: boolean
  requiresAuth?: boolean
  skipFeatureAccess?: boolean
}

/** Both routing drivers and the admin inventory use this catalog. */
export const compatibilityRoutes: readonly CompatibilityRoute[] = [
  {
    scope: 'main',
    path: '/contact-author',
    target: '/?contact=author',
  },
  {
    scope: 'main',
    path: '/tools/window-projection',
    target: '/cluster/window-control',
  },
  {
    scope: 'main',
    path: '/cluster/codex/projection',
    target: '/cluster/window-control',
  },
  {
    scope: 'main',
    path: '/tools/world-clock',
    target: '/tools/globe',
  },
  {
    scope: 'main',
    path: '/notes/star-map',
    target: '/notes/center?tab=calendar',
  },
  {
    scope: 'main',
    path: '/notes/calendar',
    target: '/notes/center?tab=calendar',
  },
  {
    scope: 'main',
    path: '/cluster',
    target: '/cluster/runtime',
    requiresAuth: true,
  },
  {
    scope: 'main',
    path: '/cluster/tasks',
    target: '/cluster/runtime',
    requiresAuth: true,
  },
  {
    scope: 'main',
    path: '/cluster/media',
    aliases: ['/cluster/images'],
    target: '/cluster/files',
    requiresAuth: true,
  },
  {
    scope: 'main',
    path: '/cluster/storage',
    target: '/cluster/treesize',
    requiresAuth: true,
  },
  {
    scope: 'main',
    path: '/tools/length-scale',
    target: '/tools/units',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/tools/time-scale',
    target: '/tools/units',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/tools/mass-scale',
    target: '/tools/units',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/tools/area-scale',
    target: '/tools/units',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/tools/volume-scale',
    target: '/tools/units',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/tools/speed-scale',
    target: '/tools/units',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/tools/labelme-lite',
    target: '/cluster/labelme',
    requiresAuth: true,
  },
  {
    scope: 'main',
    path: '/tools/hardware-temperature',
    aliases: ['/cluster/hardware-temperature'],
    target: '/cluster/runtime#hardware-temperature',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/fanxiu/xianzhou-race',
    target: '/fanxiu/activity-list/xianzhou-marathon',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/fanxiu/activity-list/top-activity',
    target: '/fanxiu/schedule',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/fanxiu/activity-list/resource-ranking',
    target: '/fanxiu/schedule',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/fanxiu/activity-list/yunmeng-trial',
    target: '/fanxiu/schedule',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/fanxiu/activity-list/xutian-palace',
    target: '/fanxiu/schedule',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/kq5034/wjx/data',
    target: '/kq5034/questionnaire/data',
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/kq5034/courses',
    target: '/notes/sheets',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/kq5034/courses/20260412-chanzong-12qi-1jie',
    target: '/notes/sheets',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/kq5034/courses/20260412-chanzong-12qi-1jie/registration',
    target: '/notes/sheets',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/kq5034/courses/20260412-chanzong-12qi-1jie/attendance',
    target: '/notes/sheets',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/notes/wechat',
    target: '/notes/wechat-data',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'main',
    path: '/notes/pdfs',
    target: '/notes/library',
    requiresAuth: true,
    skipFeatureAccess: true,
  },
  {
    scope: 'root',
    path: '/attendance-feedback',
    target: '/kq5034/feedback',
    skipFeatureAccess: true,
  },

  { scope: 'root', path: '/attendance', target: '/kq5034', prefix: true, skipFeatureAccess: true },
  { scope: 'root', path: '/standalone', target: '/', prefix: true, standalone: true, skipFeatureAccess: true },
]
