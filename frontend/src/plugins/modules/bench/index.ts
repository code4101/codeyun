import type { PluginFrontendModule } from '@/plugins'

export default {
  pages: [{
    routeName: 'CodeYunBench',
    pageLayout: 'workspace',
    canonicalPath: '/tools/codeyun-bench',
    react: () => import('./BenchWorkspace'),
    permissionKey: 'tools.codeyun-bench',
    requiresAuth: true,
  }],
} satisfies PluginFrontendModule
