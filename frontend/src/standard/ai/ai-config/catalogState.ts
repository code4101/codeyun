import {
  fetchAiChatHiddenModels, fetchAiChatHiddenProviders, fetchAiChatModelChannelOrder,
  fetchAiChatProviderOrder, fetchAiChatProviders, fetchAiChatSavedConfigs,
} from '@/api/aiChat'
import { getProviderEffectiveModelList, getSavedPreferredModels } from '@/features/ai/providerModels'
import { sortVisibleProviders, type CatalogProvider } from './resourceModels'

interface GuestConfig {
  base_url?: string
  api_key?: string
  preferred_models?: string[]
  preferred_model?: string
}

function readGuestPreferences(): Record<string, Omit<GuestConfig, 'api_key'> & { hasKey: boolean }> {
  try {
    const stored = JSON.parse(localStorage.getItem('codeyun_ai_provider_configs_v1') || '{}')
    const providers: Record<string, GuestConfig> = stored?.providers || {}
    return Object.fromEntries(Object.entries(providers).flatMap(([id, item]) => {
      if (!item || typeof item !== 'object') return []
      return [[id, {
        base_url: typeof item.base_url === 'string' ? item.base_url : '',
        hasKey: typeof item.api_key === 'string' && Boolean(item.api_key.trim()),
        preferred_model: typeof item.preferred_model === 'string' ? item.preferred_model : '',
        preferred_models: Array.isArray(item.preferred_models) ? item.preferred_models.filter(name => typeof name === 'string') : undefined,
      }]]
    }))
  } catch { return {} }
}

export interface CatalogState {
  providers: CatalogProvider[]
  hiddenModels: string[]
  priority: Record<string, string[]>
}

export async function loadCatalog(signedIn: boolean, signal: AbortSignal): Promise<CatalogState> {
  const [providers, configs, hidden, order, hiddenModels, priority] = await Promise.all([
    fetchAiChatProviders(signal),
    signedIn ? fetchAiChatSavedConfigs(signal) : undefined,
    signedIn ? fetchAiChatHiddenProviders().catch(() => undefined) : undefined,
    signedIn ? fetchAiChatProviderOrder().catch(() => undefined) : undefined,
    signedIn ? fetchAiChatHiddenModels().catch(() => undefined) : undefined,
    signedIn ? fetchAiChatModelChannelOrder().catch(() => undefined) : undefined,
  ])
  const saved = new Map(configs?.items.map(item => [item.provider, item]))
  const guest = signedIn ? {} : readGuestPreferences()
  const visible = sortVisibleProviders(providers.items, hidden?.items ?? [], order?.items ?? [])
  return {
    providers: visible.map(provider => {
      const account = saved.get(provider.id)
      const local = guest[provider.id]
      const preferred = local?.preferred_models ?? (local?.preferred_model ? [local.preferred_model] : getSavedPreferredModels(account, provider))
      const models = getProviderEffectiveModelList(provider.id, preferred, provider)
      const baseUrl = (account?.base_url || local?.base_url || provider.base_url).trim()
      const hasKey = !provider.requires_api_key || local?.hasKey || account?.keys?.length ||
        (provider.id.toLowerCase() !== 'ollama' && provider.configured)
      return { id: provider.id, label: provider.label, models,
        disabled: Boolean(account?.disabled), available: Boolean(baseUrl && hasKey && models.length) }
    }),
    hiddenModels: hiddenModels?.items ?? [],
    priority: priority?.items ?? {},
  }
}
