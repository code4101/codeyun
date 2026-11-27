import { defineStore } from 'pinia'
import { aiProviderActions, initialAiProviderState } from '@/features/ai/aiProviderState'

export type { AiProviderRuntimeConfig } from '@/features/ai/aiProviderState'

export const useAiProviderStore = defineStore('aiProvider', {
  state: initialAiProviderState,
  getters: {
    providerMap: state => Object.fromEntries(state.providers.map(provider => [provider.id, provider])),
  },
  actions: aiProviderActions,
})
