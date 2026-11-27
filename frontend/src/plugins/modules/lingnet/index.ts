import type { PluginFrontendModule } from '@/plugins'

declare const __LINGNET2_PREVIEW_ENABLED__: boolean
declare const __LINGNET2_PREVIEW_CANONICAL__: boolean
const previewEnabled = typeof __LINGNET2_PREVIEW_ENABLED__ !== 'undefined' && __LINGNET2_PREVIEW_ENABLED__
const canonicalPreview = typeof __LINGNET2_PREVIEW_CANONICAL__ !== 'undefined' && __LINGNET2_PREVIEW_CANONICAL__

export default {
  pages: [{
    routeName: 'ClusterLingnet',
    canonicalPath: '/cluster/lingnet',
    react: canonicalPreview ? () => import('./preview') : () => import('./production'),
    permissionKey: 'cluster.lingnet',
    requiresAuth: true,
    requiresAdmin: false,
  }, {
    routeName: 'ClusterLingnet2',
    canonicalPath: '/cluster/lingnet2',
    menuPath: '/cluster/lingnet',
    react: () => import('./production'),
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
