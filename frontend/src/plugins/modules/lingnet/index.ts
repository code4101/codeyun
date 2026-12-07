import type { PluginFrontendModule } from '@/plugins'

export default {
  pages: [{
    routeName: 'ClusterLingnet',
    canonicalPath: '/cluster/lingnet',
    react: () => import('./LingnetView'),
    permissionKey: 'cluster.lingnet',
    requiresAuth: true,
    requiresAdmin: false,
  }],
} satisfies PluginFrontendModule
