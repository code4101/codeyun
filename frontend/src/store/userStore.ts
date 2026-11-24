import { defineStore } from 'pinia'
import { computed, hasInjectionContext, inject, onScopeDispose, shallowRef, type InjectionKey } from 'vue'
import { createAccountSession, type AccountSession } from '@/features/account/accountSession'

export const accountSessionKey: InjectionKey<AccountSession> = Symbol('account-session')

export const useUserStore = defineStore('user', () => {
  const shared = hasInjectionContext() ? inject(accountSessionKey, null) : null
  const { getSnapshot, subscribe, ...actions } = shared ?? createAccountSession()
  const state = shallowRef(getSnapshot())
  onScopeDispose(subscribe(() => { state.value = getSnapshot() }))

  return {
    ...actions,
    token: computed(() => state.value.token),
    refreshToken: computed(() => state.value.refreshToken),
    user: computed(() => state.value.user),
    loading: computed(() => state.value.loading),
    error: computed(() => state.value.error),
    profileFailed: computed(() => state.value.profileFailed),
    isAuthenticated: computed(() => Boolean(state.value.token)),
    isAdmin: computed(() => Boolean(state.value.user?.is_superuser)),
  }
})
