import { configureSessionRefresh } from '@/api'
import { createFeatureAccessSession } from '@/features/access/featureAccessSession'
import { createAccountSession } from '@/features/account/accountSession'
import { createNavigationPreferences } from '@/features/account/navigationPreferences'
import { markBootPerf } from '@/utils/bootPerf'

/** The page host holds one session across changes of navigation driver. */
export function startMainSessions() {
  const account = createAccountSession()
  const permissions = createFeatureAccessSession(account.getSnapshot().token)
  const preferences = createNavigationPreferences()
  let token = account.getSnapshot().token
  permissions.startContextUpdates()
  account.subscribe(() => {
    const next = account.getSnapshot()
    if (token !== next.token) {
      token = next.token
      permissions.setToken(token)
      permissions.startContextUpdates()
    }
    preferences.setAccount({ owner: next.user?.id, generation: account.getGeneration(), token })
  })
  configureSessionRefresh(async () => await account.refreshAccessToken() ? account.getSnapshot().token : null, account.getGeneration)
  void account.initialize()
  markBootPerf('main.user-store-initialized')
  return { account, permissions, preferences }
}

export type MainSessions = ReturnType<typeof startMainSessions>
