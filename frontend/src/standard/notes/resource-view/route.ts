import { resourceContentRoute } from '@/router/resourceContentRoute'

export default resourceContentRoute(async (host, services, signal) => {
  const [{ mountResourceContent }, { default: Workbook }] = await Promise.all([
    import('@/router/mountResourceContent'), import('./page.vue'),
  ])
  return mountResourceContent(Workbook, host, services, signal)
})
