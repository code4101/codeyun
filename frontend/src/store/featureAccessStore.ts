import { defineStore } from 'pinia'
import { computed, onScopeDispose, shallowRef, watch } from 'vue'

import type { FeatureAccessFlatItem } from '@/api/access'
import { createFeatureAccessSession } from '../features/access/featureAccessSession'
import { useUserStore } from '@/store/userStore'

export const useFeatureAccessStore = defineStore('feature-access', () => {
  const user = useUserStore()
  const session = createFeatureAccessSession(user.token)
  const state = shallowRef(session.getSnapshot())
  const unsubscribe = session.subscribe(() => { state.value = session.getSnapshot() })

  watch(() => user.token, session.setToken, { flush: 'sync' })
  onScopeDispose(() => {
    unsubscribe()
    session.dispose()
  })

  const context = computed(() => state.value.context)
  const isReady = computed(() => Boolean(context.value))
  const flatItems = computed<Record<string, FeatureAccessFlatItem>>(() => context.value?.flat_items ?? {})

  return {
    context,
    flatItems,
    isReady,
    loaded: isReady,
    loading: computed(() => state.value.loading),
    error: computed(() => state.value.error),
    isVerified: computed(() => state.value.verified),
    isVerificationPending: computed(() => state.value.verifying || state.value.checkingRevision || state.value.loading),
    isAllowed: (key: string | null | undefined) => Boolean(key && flatItems.value[key]?.effective_value),
    loadContext: session.loadContext,
    revalidateContext: session.revalidateContext,
    refreshContext: () => session.loadContext(true),
    ensureLoaded: () => session.loadContext(),
    ensureVerified: session.ensureVerified,
    startContextUpdates: session.startContextUpdates,
  }
})
