import { resourceContentRoute } from '@/router/resourceContentRoute'

export default resourceContentRoute(async (host, services, signal) => {
  const [{ mountResourceContent }, { default: Document }] = await Promise.all([
    import('@/router/mountResourceContent'), import('./page.vue'),
  ])
  return mountResourceContent(Document, host, services, signal)
})
