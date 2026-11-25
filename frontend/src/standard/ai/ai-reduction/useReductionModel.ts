import { useEffect, useState } from 'react'
import { fetchAiChatProviders, fetchAiChatSavedConfigs } from '@/api/aiChat'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { getProviderEffectiveModelList, getSavedPreferredModels } from '@/features/ai/providerModels'

const storageKey = 'codeyun_ai_reduction_form_v1'

function readPreference(): { providerId: string; model: string | null } {
  try {
    const item = JSON.parse(localStorage.getItem(storageKey) ?? '{}')
    return { providerId: typeof item?.providerId === 'string' ? item.providerId : '', model: typeof item?.model === 'string' && item.model.trim() ? item.model : null }
  } catch { return { providerId: '', model: null } }
}

async function loadProviders(signal: AbortSignal) {
  const [catalog, saved] = await Promise.all([fetchAiChatProviders(signal), fetchAiChatSavedConfigs(signal)])
  return { providers: catalog.items, defaultId: catalog.default_provider, saved: new Map(saved.items.map(item => [item.provider, item])) }
}

export function useReductionModel() {
  const source = useCatalogResource(loadProviders)
  const [preference, setPreference] = useState(readPreference)
  const provider = source.data?.providers.find(item => item.id === preference.providerId)
    ?? source.data?.providers.find(item => item.id === source.data?.defaultId) ?? source.data?.providers[0]
  const providerId = provider?.id ?? preference.providerId
  const saved = source.data?.saved.get(providerId)
  const models = getProviderEffectiveModelList(providerId, getSavedPreferredModels(saved, provider ?? null), provider ?? null)
  const preferred = ['qwen3.5:4b-instruct', 'qwen3.5:4b'].find(model => models.includes(model)) ?? models[0] ?? ''
  const model = preference.providerId === providerId && preference.model !== null ? preference.model : preferred

  useEffect(() => {
    if (!source.data) return
    try { localStorage.setItem(storageKey, JSON.stringify({ providerId, model })) } catch { /* Browser preferences are optional. */ }
  }, [source.data, providerId, model])

  return {
    ...source, providerId, model, models, setProvider: (id: string) => setPreference({ providerId: id, model: null }),
    setModel: (name: string) => setPreference({ providerId, model: name }),
    connection: provider && model.trim() ? { provider: provider.id, base_url: (saved?.base_url || provider.base_url || '').trim(), model: model.trim() } : null,
  }
}
