import type { AiChatProviderSummary, AiChatSavedProviderConfig } from '@/api/aiChat'

const OLLAMA_MODEL_ALIASES = [
  {
    alias: 'qwen3.5:4b-instruct',
    runtimeModel: 'qwen3.5:4b',
  },
]

export function dedupeModelNames(items: string[]) {
  const seen = new Set<string>()
  const normalized: string[] = []
  for (const item of items) {
    const modelName = item.trim()
    if (!modelName || seen.has(modelName)) {
      continue
    }
    seen.add(modelName)
    normalized.push(modelName)
  }
  return normalized
}

// Ollama 引擎内部别名（如 llamacpp:<64 位 digest>），与正式模型共用权重，不作为可选模型
const OLLAMA_INTERNAL_MODEL_NAME_PATTERN = /^[a-z][a-z0-9_]*:[0-9a-f]{64}$/

export function decorateProviderModelList(providerId: string | null | undefined, items: string[]) {
  if ((providerId || '').trim().toLowerCase() !== 'ollama') {
    return dedupeModelNames(items)
  }
  const normalized = dedupeModelNames(items).filter(item => !OLLAMA_INTERNAL_MODEL_NAME_PATTERN.test(item))

  for (const item of OLLAMA_MODEL_ALIASES) {
    const aliasIndex = normalized.indexOf(item.alias)
    if (aliasIndex >= 0) {
      continue
    }
    const runtimeIndex = normalized.indexOf(item.runtimeModel)
    if (runtimeIndex < 0) {
      continue
    }
    normalized.splice(runtimeIndex, 0, item.alias)
  }

  return normalized
}

export function getProviderDefaultModelList(provider: AiChatProviderSummary | null) {
  if (!provider) {
    return []
  }
  return decorateProviderModelList(provider.id, [
    provider.default_model,
    ...provider.models,
  ].filter((item): item is string => typeof item === 'string'))
}

export function getProviderEffectiveModelList(
  providerId: string,
  preferredModels: string[],
  provider: AiChatProviderSummary | null,
) {
  return decorateProviderModelList(providerId, [
    ...preferredModels,
    ...getProviderDefaultModelList(provider),
  ])
}

export function getSavedPreferredModels(saved: AiChatSavedProviderConfig | undefined, provider: AiChatProviderSummary | null) {
  if (saved?.preferred_models?.length) return dedupeModelNames(saved.preferred_models)
  if (saved?.preferred_model) return dedupeModelNames([saved.preferred_model])
  return getProviderDefaultModelList(provider)
}
