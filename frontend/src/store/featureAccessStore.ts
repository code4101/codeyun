import { defineStore } from 'pinia'
import { computed, hasInjectionContext, inject, onScopeDispose, shallowRef, watch, type InjectionKey } from 'vue'
import { createFeatureAccessSession, readFeatureAccess, type FeatureAccessSession } from '../features/access/featureAccessSession'
import { useUserStore } from '@/store/userStore'

export const featureAccessSessionKey: InjectionKey<FeatureAccessSession> = Symbol('feature-access-session')

export const useFeatureAccessStore = defineStore('feature-access', () => {
  const shared = hasInjectionContext() ? inject(featureAccessSessionKey, null) : null
  const user = shared ? null : useUserStore()
  const session = shared ?? createFeatureAccessSession(user?.token ?? null)
  const state = shallowRef(session.getSnapshot())
  const unsubscribe = session.subscribe(() => { state.value = session.getSnapshot() })
  const access = computed(() => readFeatureAccess(state.value))

  if (user) watch(() => user.token, session.setToken, { flush: 'sync' })
  onScopeDispose(() => {
    unsubscribe()
    if (!shared) session.dispose()
  })

  const isReady = computed(() => access.value.isReady)
  return {
    context: computed(() => access.value.context),
    flatItems: computed(() => access.value.flatItems),
    isReady,
    loaded: isReady,
    loading: computed(() => access.value.loading),
    error: computed(() => access.value.error),
    isVerified: computed(() => access.value.isVerified),
    isVerificationPending: computed(() => access.value.isVerificationPending),
    isAllowed: (key: string | null | undefined) => access.value.isAllowed(key),
    loadContext: session.loadContext,
    revalidateContext: session.revalidateContext,
    refreshContext: () => session.loadContext(true),
    ensureLoaded: () => session.loadContext(),
    ensureVerified: session.ensureVerified,
    startContextUpdates: session.startContextUpdates,
  }
})
