import type { AppPageDefinition } from '@/router/pageRegistryTypes'

const page: AppPageDefinition = {
  routeName: 'Units',
  canonicalPath: '/tools/units',
  react: () => import('./route'),
}

export default page
