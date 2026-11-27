import React from 'react'
import { createRoot } from 'react-dom/client'
import type { AccountSession } from '@/features/account/accountSession'
import { createProviderSettingsController, type ProviderSettingsView as ProviderView } from './providerSettingsController'
import { ProviderSettingsView } from './ProviderSettingsView'

export function mountConfigSettings(
  host: HTMLElement,
  account: AccountSession,
  provider: string,
  isCurrent: () => boolean,
  overview: () => void,
) {
  const controller = createProviderSettingsController(account, provider, isCurrent, overview)
  const root = createRoot(host)
  const render = (view: ProviderView) => root.render(<ProviderSettingsView view={view} controller={controller} />)
  const stop = controller.watchView(render)
  function unmount() {
    stop()
    controller.dispose()
    queueMicrotask(() => root.unmount())
  }
  try {
    controller.mount()
    render(controller.getView())
  } catch (error) {
    unmount()
    throw error
  }
  return unmount
}
