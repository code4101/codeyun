import type { PluginFrontendModule } from '@/plugins'

declare const __LINGNET2_PREVIEW_ENABLED__: boolean
const previewEnabled = typeof __LINGNET2_PREVIEW_ENABLED__ !== 'undefined' && __LINGNET2_PREVIEW_ENABLED__

export default {
  pages: [{
    routeName: 'ClusterLingnet',
    canonicalPath: '/cluster/lingnet',
    react: () => import('./route'),
    permissionKey: 'cluster.lingnet',
    requiresAuth: true,
    requiresAdmin: false,
  }, ...(previewEnabled ? [{
    routeName: 'ClusterLingnet2Preview',
    canonicalPath: '/cluster/lingnet2-preview',
    react: () => import('./preview'),
    permissionKey: 'cluster.lingnet',
    requiresAuth: true,
    requiresAdmin: false,
  }] : [])],
} satisfies PluginFrontendModule
