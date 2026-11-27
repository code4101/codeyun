import type { createWorkspaceState } from '@/utils/workspaceState'

import {
  fetchAiChatAppConfigs,
  saveAiChatAppConfig,
  type AiChatAppConfig,
} from '@/api/aiChat'

const LOCAL_AI_APP_CONFIG_STORAGE_KEY = 'codeyun_ai_app_configs_v1'

export type AiAppId = string

export interface AiAppDefinition {
  id: AiAppId
  group: string
  label: string
  description: string
}

export interface AiAppRuntimeConfig {
  enabled: boolean
  provider: string
  task_models?: Record<string, string>
  model: string
  updatedAt: number | null
}

interface LocalAiAppConfigItem {
  enabled?: boolean
  provider?: string
  task_models?: Record<string, string>
  model?: string
  updated_at?: number | null
}

interface LocalAiAppConfigsPayload {
  version: 1
  apps: Partial<Record<AiAppId, LocalAiAppConfigItem>>
}

export const FALLBACK_AI_APP_DEFINITIONS: AiAppDefinition[] = [
  {
    id: 'note-taxonomy',
    group: '星图笔记',
    label: '笔记分类',
    description: '仅分析当前标题，并参考已有条目的标题、分类、形态、阶段后回写结果。',
  },
  {
    id: 'ai-git-commit',
    group: '开发工具',
    label: 'AI提交',
    description: '生成 Git 提交信息，GitHub 项目自动提交和分层归纳提交共用这一组模型配置。',
  },
  {
    id: 'codex-diary',
    group: '星图笔记',
    label: 'Codex 星图日记',
    description: '按日期读取 Codex 会话，按主题拆分后写入星图笔记节点。',
  },
]

function canUseLocalStorage() {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

function buildDefaultAppConfig(appId?: AiAppId): AiAppRuntimeConfig {
  if (appId === 'ai-git-commit') {
    return {
      enabled: true,
      provider: 'ollama',
      model: 'qwen3.5:4b-instruct',
      updatedAt: null,
    }
  }

  return {
    enabled: true,
    provider: appId === 'note-taxonomy' ? 'codex-cli' : '',
    model: '',
    updatedAt: null,
  }
}

function normalizeAppConfigItem(value: unknown, appId?: AiAppId): AiAppRuntimeConfig {
  const item = value && typeof value === 'object'
    ? value as LocalAiAppConfigItem
    : {}
  const fallback = buildDefaultAppConfig(appId)
  return {
    task_models: item.task_models || {},
    enabled: item.enabled !== false,
    provider: typeof item.provider === 'string' ? item.provider.trim() : fallback.provider,
    model: typeof item.model === 'string' ? item.model.trim() : fallback.model,
    updatedAt: typeof item.updated_at === 'number' && Number.isFinite(item.updated_at)
      ? item.updated_at
      : fallback.updatedAt,
  }
}

function loadLocalAppConfigs(): Partial<Record<AiAppId, AiAppRuntimeConfig>> {
  if (!canUseLocalStorage()) {
    return {}
  }

  try {
    const raw = window.localStorage.getItem(LOCAL_AI_APP_CONFIG_STORAGE_KEY)
    if (!raw) {
      return {}
    }

    const payload = JSON.parse(raw) as Partial<LocalAiAppConfigsPayload>
    if (!payload || typeof payload !== 'object' || !payload.apps || typeof payload.apps !== 'object') {
      return {}
    }

    return FALLBACK_AI_APP_DEFINITIONS.reduce<Partial<Record<AiAppId, AiAppRuntimeConfig>>>((result, definition) => {
      if (payload.apps?.[definition.id]) {
        result[definition.id] = normalizeAppConfigItem(payload.apps[definition.id], definition.id)
      }
      return result
    }, {})
  } catch {
    return {}
  }
}

function clearLocalAppConfigs() {
  if (canUseLocalStorage()) {
    window.localStorage.removeItem(LOCAL_AI_APP_CONFIG_STORAGE_KEY)
  }
}

function persistLocalAppConfigs(configs: Partial<Record<AiAppId, AiAppRuntimeConfig>>) {
  if (!canUseLocalStorage()) {
    return
  }

  const apps = FALLBACK_AI_APP_DEFINITIONS.reduce<Partial<Record<AiAppId, LocalAiAppConfigItem>>>((result, definition) => {
    const config = configs[definition.id]
    if (!config) {
      return result
    }

    result[definition.id] = {
      enabled: config.enabled,
      provider: config.provider.trim(),
      task_models: config.task_models || {},
      model: config.model.trim(),
      updated_at: config.updatedAt,
    }
    return result
  }, {})

  const payload: LocalAiAppConfigsPayload = {
    version: 1,
    apps,
  }

  window.localStorage.setItem(LOCAL_AI_APP_CONFIG_STORAGE_KEY, JSON.stringify(payload))
}

function appConfigFromApi(item: AiChatAppConfig): AiAppRuntimeConfig {
  return {
    task_models: item.task_models || {},
    enabled: item.enabled !== false,
    provider: item.provider.trim(),
    model: item.model.trim(),
    updatedAt: item.updated_at ?? null,
  }
}

export function initialAiAppState() {
  return {
    loadedForAuthState: null as boolean | null,
    definitions: [...FALLBACK_AI_APP_DEFINITIONS],
    appConfigs: {} as Partial<Record<AiAppId, AiAppRuntimeConfig>>,
  }
}

type AppState = ReturnType<typeof initialAiAppState>
const pendingSaves = new WeakMap<AppState, Promise<unknown>>()

function defineAppActions<Actions>(actions: Actions & ThisType<AppState & Actions>): Actions {
  return actions
}

export const aiAppActions = defineAppActions({
  getDefinition(appId: AiAppId) {
    return this.definitions.find(item => item.id === appId) ?? null
  },

  getAppConfig(appId: AiAppId): AiAppRuntimeConfig {
    return this.appConfigs[appId] ?? buildDefaultAppConfig(appId)
  },

  applyAppConfig(item: AiChatAppConfig) {
    if (!this.definitions.some(definition => definition.id === item.id)) {
      this.definitions = [...this.definitions, {
        id: item.id,
        group: item.group || '',
        label: item.label || item.id,
        description: item.description || '',
      }]
    }
    this.appConfigs = { ...this.appConfigs, [item.id]: appConfigFromApi(item) }
  },

  async loadAppConfigs(isAuthenticated: boolean, signal?: AbortSignal) {
    const localConfigs = loadLocalAppConfigs()
    if (!isAuthenticated) {
      this.appConfigs = localConfigs
      this.loadedForAuthState = false
      return
    }

    const payload = await fetchAiChatAppConfigs(signal)
    signal?.throwIfAborted()
    this.definitions = payload.items.map(item => ({
      id: item.id,
      group: item.group || '',
      label: item.label || item.id,
      description: item.description || '',
    }))
    const nextConfigs: Partial<Record<AiAppId, AiAppRuntimeConfig>> = {}
    for (const item of payload.items) {
      nextConfigs[item.id] = appConfigFromApi(item)
    }
    this.appConfigs = nextConfigs

    for (const definition of this.definitions) {
      const localConfig = localConfigs[definition.id]
      const remoteConfig = this.appConfigs[definition.id]
      if (!localConfig || remoteConfig?.updatedAt) {
        continue
      }
      await this.saveAppConfig(definition.id, localConfig, signal)
    }
    clearLocalAppConfigs()
    this.loadedForAuthState = true
  },

  async updateAppConfig(appId: AiAppId, patch: Partial<AiAppRuntimeConfig>, isCurrent: () => boolean = () => true) {
    if (!isCurrent()) return
    const nextConfig = { ...this.getAppConfig(appId), ...patch, updatedAt: Date.now() }
    this.appConfigs = { ...this.appConfigs, [appId]: nextConfig }
    if (this.loadedForAuthState !== true) {
      persistLocalAppConfigs(this.appConfigs)
      return
    }
    // Each save replaces the full app config. Send edits in order and keep the latest
    // optimistic edit visible while an earlier response is in flight.
    const previous = pendingSaves.get(this)
    const send = () => isCurrent() ? this.saveAppConfig(appId, nextConfig, undefined, () => (
      isCurrent() && this.appConfigs[appId] === nextConfig
    )) : undefined
    const save = previous ? previous.then(send, send) : Promise.resolve(send())
    pendingSaves.set(this, save)
    try {
      await save
    } finally {
      if (pendingSaves.get(this) === save) pendingSaves.delete(this)
    }
  },

  async saveAppConfig(appId: AiAppId, config: AiAppRuntimeConfig, signal?: AbortSignal, apply: () => boolean = () => true) {
    signal?.throwIfAborted()
    const saved = await saveAiChatAppConfig(appId, {
      enabled: config.enabled,
      provider: config.provider.trim(),
      task_models: config.task_models || {},
      model: config.model.trim(),
    }, signal)
    signal?.throwIfAborted()
    if (apply()) this.applyAppConfig(saved)
    return saved
  },
})

export function createAiAppState(workspace: ReturnType<typeof createWorkspaceState>) {
  return Object.assign(workspace.record(initialAiAppState()), aiAppActions)
}

