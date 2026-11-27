import { defineStore } from 'pinia'
import { aiAppActions, initialAiAppState } from '@/features/ai/aiAppState'

export const useAiAppStore = defineStore('aiApp', {
  state: initialAiAppState,
  getters: { appDefinitions: state => state.definitions },
  actions: aiAppActions,
})
