import {
  createAiChatCodexAccessKey,
  createAiChatOllamaAccessKey,
  deleteAiChatCodexAccessKey,
  deleteAiChatOllamaAccessKey,
  fetchAiChatCodexAccessKeys,
  fetchAiChatOllamaAccessKeys,
  fetchAiChatHiddenProviders,
  fetchAiChatProviderOrder,
  saveAiChatProviderOrder,
  fetchAiChatStatus,
  hideAiChatProvider,
  revealAiChatCodexAccessKey,
  revealAiChatOllamaAccessKey,
  revealAiChatProviderKey,
  showAiChatProvider,
  type AiChatCodexAccessKeySummary,
  type AiChatOllamaAccessKeySummary,
  type AiChatSavedApiKeySummary,
  type AiChatSavedBaseUrlSummary,
  type AiChatStatusResponse,
} from '@/api/aiChat'
import type { AccountSession } from '@/features/account/accountSession'
import { createAiAppState } from '@/features/ai/aiAppState'
import { createAiProviderState } from '@/features/ai/aiProviderState'
import { createWorkspaceState } from '@/utils/workspaceState'
import { sortVisibleProviders } from './resourceModels'

export interface CustomProviderDraft {
  label: string
  kind: 'openai_compatible' | 'codex_cli'
  visibility: 'private' | 'public'
  baseUrl: string
  defaultModel: string
}

export type AiChatSystemAccessKeySummary = AiChatOllamaAccessKeySummary | AiChatCodexAccessKeySummary
function moveItem<T>(items: T[], oldIndex: number, newIndex: number) {
  const nextItems = [...items]
  const [moved] = nextItems.splice(oldIndex, 1)
  if (moved !== undefined) {
    nextItems.splice(newIndex, 0, moved)
  }
  return nextItems
}

type DialogOptions = {
  confirmButtonText: string
  cancelButtonText: string
  type?: 'warning'
  customClass?: string
  inputType?: 'password'
  inputValue?: string
  inputPlaceholder?: string
  inputValidator?: (value: string) => true | string
}

type ProviderSettingsDialog = {
  kind: 'confirm' | 'prompt'
  title: string
  message: string
  options: DialogOptions
  error: string
}

type ProviderSettingsNotification = {
  type: 'success' | 'warning' | 'error' | 'info'
  message: string
}

export function createProviderSettingsController(
  account: AccountSession,
  initialProviderId: string,
  scopeIsCurrent: () => boolean,
  overview: () => void,
) {
  const workspace = createWorkspaceState()
  const { cell: ref, computed, record, watch } = workspace
  const aiProviderStore = createAiProviderState(workspace)
  const aiAppStore = createAiAppState(workspace)
  const lifetime = new AbortController()
  const accountGeneration = account.getGeneration()
  const accountState = ref(account.getSnapshot())
  let unsubscribeAccount: (() => void) | undefined
  let providerSelection = 0
  let providerLoad = 0
  let statusLoad = 0
  const dialog = ref<ProviderSettingsDialog | null>(null)
  const notification = ref<ProviderSettingsNotification | null>(null)
  let pendingDialog: { resolve: (result: { value: string }) => void; reject: () => void } | undefined

  function isCurrent() {
    return !lifetime.signal.aborted && account.getGeneration() === accountGeneration && scopeIsCurrent()
  }

  function isCurrentSelection(selection: number) {
    return isCurrent() && providerSelection === selection
  }

  function editable<T>(read: () => T, write: (value: T) => void) {
    const source = computed(read)
    return {
      get value() { return source.value },
      set value(value: T) { write(value) },
    }
  }

  // Draft and reveal entries are keyed by incoming provider or key ID.
  // Keep prototype properties out of lookups and track additions and removals.
  const dictionaryVersion = ref(0)
  function dictionary<T>(): Record<string, T> {
    return new Proxy(Object.create(null) as Record<string, T>, {
      get(target, key: string) {
        void dictionaryVersion.value
        return target[key]
      },
      set(target, key: string, value: T) {
        if (!isCurrent() || Object.is(target[key], value)) return true
        target[key] = value
        dictionaryVersion.value += 1
        return true
      },
      deleteProperty(target, key: string) {
        if (key in target) {
          delete target[key]
          dictionaryVersion.value += 1
        }
        return true
      },
    })
  }

  function notify(type: ProviderSettingsNotification['type'], message: string) {
    if (isCurrent()) notification.value = { type, message }
  }

  function settleDialog(accepted: boolean, value = ''): true | string {
    const pending = pendingDialog
    const active = dialog.value
    if (!pending || !active) return true
    if (accepted && isCurrent() && active.kind === 'prompt') {
      const validation = active.options.inputValidator?.(value) ?? true
      if (validation !== true) {
        dialog.value = { ...active, error: validation }
        return validation
      }
    }
    pendingDialog = undefined
    dialog.value = null
    if (accepted && isCurrent()) pending.resolve({ value })
    else pending.reject()
    return true
  }

  function openDialog(kind: ProviderSettingsDialog['kind'], message: string, title: string, options: DialogOptions) {
    if (!isCurrent()) return Promise.reject('cancel')
    settleDialog(false)
    return new Promise<{ value: string }>((resolve, reject) => {
      pendingDialog = { resolve, reject: () => reject('cancel') }
      dialog.value = { kind, title, message, options, error: '' }
    })
  }

  function confirmDialog(message: string, title: string, options: DialogOptions) {
    return openDialog('confirm', message, title, options)
  }

  function promptDialog(message: string, title: string, options: DialogOptions) {
    return openDialog('prompt', message, title, options)
  }

  const selectedProviderId = ref(initialProviderId)
  const hiddenProviderIds = ref<string[]>([])
  const providerOrderIds = ref<string[]>([])
  const hiddenProvidersDialogVisible = ref(false)
  const status = record<AiChatStatusResponse>({
    provider: 'ollama',
    label: 'Ollama',
    kind: 'ollama',
    is_custom: false,
    sharing_mode: 'builtin',
    can_manage: false,
    available: false,
    requires_auth: false,
    configured: true,
    supports_stream: true,
    supports_vision: true,
    requires_api_key: true,
    base_url: '',
    default_model: 'qwen3.5:4b',
    models: [],
    error: '',
  })
  const statusLoading = ref(false)
  const savingProviderConfig = ref(false)
  const removingProviderConfig = ref(false)
  const activatingProviderBaseUrlId = ref('')
  const deletingProviderBaseUrlId = ref('')
  const editingProviderBaseUrlId = ref('')
  const savingProviderBaseUrlId = ref('')
  const providerBaseUrlEditDraft = ref('')
  const providerBaseUrlEditOriginal = ref('')
  const activatingProviderKeyId = ref('')
  const revealingProviderKeyId = ref('')
  const deletingProviderKeyId = ref('')
  const editingProviderKeyId = ref('')
  const savingProviderKeyId = ref('')
  const providerKeyEditDraft = ref('')
  const providerKeyEditOriginal = ref('')
  const providerApiKeyPlaintexts = dictionary<string>()
  const providerApiKeyPlaintextVisible = dictionary<boolean>()
  const codexAccessKeys = ref<AiChatCodexAccessKeySummary[]>([])
  const codexAccessKeyPlaintexts = dictionary<string>()
  const codexAccessKeyPlaintextVisible = dictionary<boolean>()
  const codexAccessKeysLoading = ref(false)
  const generatingCodexAccessKey = ref(false)
  const revealingCodexAccessKeyId = ref('')
  const deletingCodexAccessKeyId = ref('')
  const ollamaAccessKeys = ref<AiChatOllamaAccessKeySummary[]>([])
  const ollamaAccessKeyPlaintexts = dictionary<string>()
  const ollamaAccessKeyPlaintextVisible = dictionary<boolean>()
  const ollamaAccessKeysLoading = ref(false)
  const generatingOllamaAccessKey = ref(false)
  const revealingOllamaAccessKeyId = ref('')
  const deletingOllamaAccessKeyId = ref('')
  const customProviderDialogVisible = ref(false)
  const creatingCustomProvider = ref(false)
  const baseUrlDrafts = dictionary<string>()
  const apiKeyDrafts = dictionary<string>()
  const newModelDrafts = dictionary<string>()
  const editingPreferredModelIndex = ref<number | null>(null)
  const savingPreferredModelIndex = ref<number | null>(null)
  const preferredModelEditDraft = ref('')
  const preferredModelEditOriginal = ref('')

  const customProviderDraft = record<CustomProviderDraft>({
    label: '',
    kind: 'openai_compatible',
    visibility: 'private',
    baseUrl: '',
    defaultModel: '',
  })

  const DEFAULT_CODEX_COMMAND = 'codex'
  const DEFAULT_CODEX_MODEL = ''

  const isAuthenticated = computed(() => Boolean(accountState.value.token))
  const isAdmin = computed(() => Boolean(accountState.value.user?.is_superuser))
  const providers = computed(() => aiProviderStore.providers)
  const visibleProviders = computed(() => sortVisibleProviders(providers.value, hiddenProviderIds.value, providerOrderIds.value))
  const hiddenProviders = computed(() => {
    const hiddenIds = new Set(hiddenProviderIds.value)
    return providers.value.filter(provider => hiddenIds.has(provider.id))
  })
  const currentProvider = computed(() => aiProviderStore.getProviderById(selectedProviderId.value))
  const currentProviderConfig = computed(() => aiProviderStore.getProviderConfig(selectedProviderId.value))
  const currentProviderCanManage = computed(() => currentProvider.value?.can_manage ?? false)
  const currentProviderSharingMode = computed(() => currentProvider.value?.sharing_mode || 'builtin')
  const currentProviderRequiresApiKey = computed(() => currentProvider.value?.requires_api_key ?? status.requires_api_key)
  const currentProviderHasSavedConfig = computed(() => currentProviderConfig.value.hasAccountConfig)
  const currentProviderSavedBaseUrls = computed(() => currentProviderConfig.value.savedBaseUrls)
  const currentProviderSavedKeys = computed(() => currentProviderConfig.value.savedKeys)
  const currentProviderHasKeyModels = computed(() => currentProviderSavedKeys.value.some(savedKey => savedKey.models?.length))
  const currentProviderIsOllama = computed(() => (selectedProviderId.value || '').trim().toLowerCase() === 'ollama')
  const currentProviderUsesSystemOllamaKeys = computed(() => currentProviderIsOllama.value && isAdmin.value)
  const currentProviderIsCodex = computed(() => (currentProvider.value?.kind || '').trim().toLowerCase() === 'codex_cli')
  const currentProviderUsesSystemCodexKeys = computed(() => currentProviderIsCodex.value && isAdmin.value && currentProviderCanManage.value)
  const currentProviderUsesSystemAccessKeys = computed(() => currentProviderUsesSystemOllamaKeys.value || currentProviderUsesSystemCodexKeys.value)
  const currentProviderSystemAccessKeys = computed<AiChatSystemAccessKeySummary[]>(() => {
    if (currentProviderUsesSystemCodexKeys.value) {
      return codexAccessKeys.value
    }
    if (currentProviderUsesSystemOllamaKeys.value) {
      return ollamaAccessKeys.value
    }
    return []
  })
  const currentProviderSystemAccessKeysLoading = computed(() => (
    currentProviderUsesSystemCodexKeys.value
      ? codexAccessKeysLoading.value
      : ollamaAccessKeysLoading.value
  ))
  const currentProviderHasKeySection = computed(() => currentProviderRequiresApiKey.value || currentProviderUsesSystemAccessKeys.value)
  const currentProviderConnectionReadonly = computed(() => currentProviderIsCodex.value && !currentProviderCanManage.value)
  const currentProviderConnectionFieldLabel = computed(() => currentProviderIsCodex.value ? '命令' : '地址')
  const currentProviderConnectionPlaceholder = computed(() => {
    if (currentProviderIsCodex.value) {
      return '例如 codex 或 codex -p myprofile'
    }
    return '例如 http://127.0.0.1:11434 或 https://api.deepseek.com/v1'
  })
  const currentProviderKeyFieldLabel = computed(() => {
    if (currentProviderIsCodex.value) {
      return '访问 Token'
    }
    return currentProviderIsOllama.value ? '访问 Key' : 'API Key'
  })
  const currentProviderKeyInputPlaceholder = computed(() => {
    if (currentProviderIsOllama.value) {
      return '输入管理员分发的 CodeYun Ollama 访问 Key'
    }
    if (currentProviderIsCodex.value) {
      return '输入管理员分发的 CodeYun Codex 访问 Token'
    }
    return currentProviderRequiresApiKey.value ? '输入新 Key 后点击保存' : '可留空'
  })
  const currentProviderKeyHelpVisible = computed(() => currentProviderIsOllama.value || currentProviderIsCodex.value)
  const currentProviderKeyHelpTitle = computed(() => currentProviderIsCodex.value ? 'Codex CLI 访问 Token' : 'Ollama 访问 Key')
  const currentProviderNativeKeyHelpText = computed(() => (
    currentProviderIsCodex.value
      ? 'Codex CLI 本身不需要这里的 Token。'
      : 'Ollama 原生接口本身不需要这里的 Key。'
  ))
  const currentProviderAccessPolicyHelpText = computed(() => (
    currentProviderIsCodex.value
      ? '这是 CodeYun 在分发调用本机 Codex CLI 时增加的一层权限控制。管理员维护有效 Token，用户保存分发到自己的 Token。'
      : '这是 CodeYun 在调用本机 Ollama 前增加的一层权限控制。管理员维护有效 Key，用户保存分发到自己的 Key。'
  ))
  const currentProviderDisabled = computed(() => Boolean(currentProvider.value && aiProviderStore.isProviderDisabled(currentProvider.value.id)))
  const currentProviderDisabledReason = computed(() => (
    currentProvider.value ? aiProviderStore.getProviderConfig(currentProvider.value.id).disabledReason || '已停用' : ''
  ))
  const canToggleCurrentProviderDisabled = computed(() => Boolean(
    isAuthenticated.value && currentProvider.value && aiProviderStore.getProviderConfig(currentProvider.value.id).hasAccountConfig
  ))

  const currentProviderSharingLabel = computed(() => {
    if (currentProviderSharingMode.value === 'public') {
      return '向所有登录用户开放'
    }
    if (currentProvider.value?.is_custom) {
      return '仅自己'
    }
    return ''
  })
  const customProviderKindOptions = computed(() => {
    const items = [{ label: 'OpenAI兼容', value: 'openai_compatible' }]
    if (isAdmin.value) {
      items.push({ label: 'Codex CLI', value: 'codex_cli' })
    }
    return items
  })
  const customProviderVisibilityOptions = [
    { label: '仅自己', value: 'private' },
    { label: '全开放', value: 'public' },
  ]
  const customProviderConnectionLabel = computed(() => customProviderDraft.kind === 'codex_cli' ? '命令' : '地址')
  const customProviderConnectionPlaceholder = computed(() => {
    if (customProviderDraft.kind === 'codex_cli') {
      return `默认 ${DEFAULT_CODEX_COMMAND}，也可以填 codex -p myprofile`
    }
    return '例如 https://example.com/v1'
  })
  const customProviderNamePlaceholder = computed(() => (
    customProviderDraft.kind === 'codex_cli' ? '例如我的 Codex' : '例如我的中转站'
  ))
  const customProviderDefaultModelPlaceholder = computed(() => (
    customProviderDraft.kind === 'codex_cli'
      ? `默认已填 ${DEFAULT_CODEX_MODEL}`
      : '可选，留空后再在配置页单独填写'
  ))
  const currentBaseUrl = editable(
    () => aiProviderStore.getProviderConfig(selectedProviderId.value).baseUrl,
    (value: string) => {
      aiProviderStore.updateProviderConfig(selectedProviderId.value, { baseUrl: value })
    },
  )

  const currentBaseUrlInput = editable(
    () => getBaseUrlDraft(selectedProviderId.value),
    (value: string) => {
      setBaseUrlDraft(selectedProviderId.value, value)
    },
  )

  const currentApiKeyInput = editable(
    () => getApiKeyDraft(selectedProviderId.value),
    (value: string) => {
      setApiKeyDraft(selectedProviderId.value, value)
    },
  )

  const currentPreferredModels = computed(() => aiProviderStore.getProviderConfig(selectedProviderId.value).preferredModels)
  const currentNewModelInput = editable(
    () => getNewModelDraft(selectedProviderId.value),
    (value: string) => {
      setNewModelDraft(selectedProviderId.value, value)
    },
  )

  function ensureSelectedProvider() {
    const knownProviderIds = new Set(visibleProviders.value.map(provider => provider.id))
    if (selectedProviderId.value && knownProviderIds.has(selectedProviderId.value)) {
      return
    }

    selectProvider(visibleProviders.value[0]?.id || providers.value[0]?.id || aiProviderStore.defaultProviderId || 'ollama')
  }

  function handleProviderAssetChange(id: string) {
    void handleProviderChange(id)
  }

  function getBaseUrlDraft(providerId: string) {
    return baseUrlDrafts[providerId] ?? ''
  }

  function setBaseUrlDraft(providerId: string, value: string) {
    if (!providerId) {
      return
    }
    baseUrlDrafts[providerId] = value
  }

  function getApiKeyDraft(providerId: string) {
    return apiKeyDrafts[providerId] ?? aiProviderStore.getProviderConfig(providerId).apiKey
  }

  function setApiKeyDraft(providerId: string, value: string) {
    if (!providerId) {
      return
    }
    apiKeyDrafts[providerId] = value
  }

  function getNewModelDraft(providerId: string) {
    return newModelDrafts[providerId] ?? ''
  }

  function setNewModelDraft(providerId: string, value: string) {
    if (!providerId) {
      return
    }
    newModelDrafts[providerId] = value
  }

  async function loadProvidersAndStatus() {
    const load = ++providerLoad
    const isLatest = () => isCurrent() && providerLoad === load
    try {
      await aiProviderStore.loadProviders(isAuthenticated.value, lifetime.signal)
      if (!isLatest()) return
      await aiAppStore.loadAppConfigs(isAuthenticated.value, lifetime.signal)
      if (!isLatest()) return
      await loadHiddenProviders(isLatest)
      if (!isLatest()) return
      ensureSelectedProvider()
      const selection = providerSelection
      await syncSystemAccessKeysForSelection()
      if (!isLatest() || !isCurrentSelection(selection)) return
      await refreshStatus(selectedProviderId.value)
    } catch (error) {
      if (!isLatest()) return
      const message = getErrorMessage(error)
      status.available = false
      status.error = message
    }
  }

  function getProviderSummaryModel(providerId: string) {
    const models = aiProviderStore.getEffectiveModels(providerId)
    if (!models.length) {
      return '未预设模型'
    }
    if (models.length === 1) {
      return models[0]
    }
    return `${models[0]} 等 ${models.length} 个`
  }

  function getProviderStateLabel(providerId: string) {
    if (aiProviderStore.isProviderDisabled(providerId)) {
      return '已停用'
    }
    if (currentProvider.value?.id === providerId && status.provider === providerId && status.available) {
      return '可用'
    }
    if (aiProviderStore.hasEffectiveConnection(providerId) && aiProviderStore.getEffectiveModels(providerId).length) {
      return '可用'
    }
    return '待配置'
  }

  function getProviderStateClass(providerId: string) {
    const label = getProviderStateLabel(providerId)
    if (label === '可用') {
      return 'is-ready'
    }
    if (label === '已停用') {
      return 'is-neutral'
    }
    return 'is-pending'
  }

  function selectProvider(providerId: string) {
    providerSelection += 1
    settleDialog(false)
    clearCurrentProviderApiKeyPlaintexts()
    clearInlineEditState()
    revealingProviderKeyId.value = ''
    if (providerId !== selectedProviderId.value) {
      clearOllamaAccessKeyState()
      clearCodexAccessKeyState()
      statusLoading.value = false
    }
    selectedProviderId.value = providerId
  }

  async function handleProviderChange(providerId: string) {
    if (!isCurrent()) return
    selectProvider(providerId)
    const selection = providerSelection
    await syncSystemAccessKeysForSelection()
    if (!isCurrentSelection(selection)) return
    await refreshStatus(providerId)
  }

  function clearOllamaAccessKeyState() {
    ollamaAccessKeys.value = []
    ollamaAccessKeysLoading.value = false
    revealingOllamaAccessKeyId.value = ''
    for (const keyId of Object.keys(ollamaAccessKeyPlaintexts)) {
      delete ollamaAccessKeyPlaintexts[keyId]
    }
    for (const keyId of Object.keys(ollamaAccessKeyPlaintextVisible)) {
      delete ollamaAccessKeyPlaintextVisible[keyId]
    }
  }

  function clearCodexAccessKeyState() {
    codexAccessKeys.value = []
    codexAccessKeysLoading.value = false
    revealingCodexAccessKeyId.value = ''
    for (const keyId of Object.keys(codexAccessKeyPlaintexts)) {
      delete codexAccessKeyPlaintexts[keyId]
    }
    for (const keyId of Object.keys(codexAccessKeyPlaintextVisible)) {
      delete codexAccessKeyPlaintextVisible[keyId]
    }
  }

  async function syncSystemAccessKeysForSelection() {
    const selection = providerSelection
    await syncOllamaAccessKeysForSelection()
    if (!isCurrentSelection(selection)) return
    await syncCodexAccessKeysForSelection()
  }

  async function syncOllamaAccessKeysForSelection() {
    if (!isAdmin.value || !currentProviderIsOllama.value) {
      clearOllamaAccessKeyState()
      return
    }
    await loadOllamaAccessKeys()
  }

  async function syncCodexAccessKeysForSelection() {
    if (!isAdmin.value || !currentProviderIsCodex.value || !currentProviderCanManage.value) {
      clearCodexAccessKeyState()
      return
    }
    await loadCodexAccessKeys()
  }

  async function loadOllamaAccessKeys() {
    if (!isCurrent()) return
    if (!isAdmin.value || !currentProviderIsOllama.value) {
      clearOllamaAccessKeyState()
      return
    }

    const selection = providerSelection
    const isSelected = () => isCurrentSelection(selection) && currentProviderUsesSystemOllamaKeys.value
    ollamaAccessKeysLoading.value = true
    try {
      const payload = await fetchAiChatOllamaAccessKeys()
      if (!isSelected()) return
      ollamaAccessKeys.value = payload.items
    } catch (error) {
      if (!isSelected()) return
      clearOllamaAccessKeyState()
      notify('error', getErrorMessage(error))
    } finally {
      if (isSelected()) ollamaAccessKeysLoading.value = false
    }
  }

  async function loadCodexAccessKeys() {
    if (!isCurrent()) return
    if (!isAdmin.value || !currentProviderIsCodex.value || !currentProviderCanManage.value) {
      clearCodexAccessKeyState()
      return
    }

    const selection = providerSelection
    const isSelected = () => isCurrentSelection(selection) && currentProviderUsesSystemCodexKeys.value
    codexAccessKeysLoading.value = true
    try {
      const payload = await fetchAiChatCodexAccessKeys()
      if (!isSelected()) return
      codexAccessKeys.value = payload.items
    } catch (error) {
      if (!isSelected()) return
      clearCodexAccessKeyState()
      notify('error', getErrorMessage(error))
    } finally {
      if (isSelected()) codexAccessKeysLoading.value = false
    }
  }

  function getOllamaAccessKeyPlaintext(keyId: string) {
    return ollamaAccessKeyPlaintexts[keyId] || ''
  }

  function isOllamaAccessKeyPlaintextVisible(keyId: string) {
    return Boolean(ollamaAccessKeyPlaintextVisible[keyId])
  }

  function isCodexAccessKeyPlaintextVisible(keyId: string) {
    return Boolean(codexAccessKeyPlaintextVisible[keyId])
  }

  function getOllamaAccessKeyDisplayValue(keyId: string, maskedValue: string) {
    return isOllamaAccessKeyPlaintextVisible(keyId)
      ? getOllamaAccessKeyPlaintext(keyId) || maskedValue
      : maskedValue
  }

  function getCodexAccessKeyDisplayValue(keyId: string, maskedValue: string) {
    return isCodexAccessKeyPlaintextVisible(keyId)
      ? getCodexAccessKeyPlaintext(keyId) || maskedValue
      : maskedValue
  }

  function getCurrentSystemAccessKeyDisplayValue(keyId: string, maskedValue: string) {
    if (currentProviderUsesSystemCodexKeys.value) {
      return getCodexAccessKeyDisplayValue(keyId, maskedValue)
    }
    return getOllamaAccessKeyDisplayValue(keyId, maskedValue)
  }

  function getCurrentProviderActiveSavedKey() {
    return currentProviderSavedKeys.value.find(savedKey => savedKey.is_active) || null
  }

  function findCurrentProviderSavedKeyByMask(maskedValue: string) {
    const normalizedMask = maskedValue.trim()
    if (!normalizedMask) {
      return null
    }
    const matches = currentProviderSavedKeys.value.filter(savedKey => savedKey.masked_value === normalizedMask)
    if (!matches.length) {
      return null
    }
    return [...matches].sort((left, right) => (right.updated_at || 0) - (left.updated_at || 0))[0] || null
  }

  function isOllamaAccessKeyActive(accessKey: AiChatOllamaAccessKeySummary) {
    return getCurrentProviderActiveSavedKey()?.masked_value === accessKey.masked_value
  }

  function isCodexAccessKeyActive(accessKey: AiChatCodexAccessKeySummary) {
    return getCurrentProviderActiveSavedKey()?.masked_value === accessKey.masked_value
  }

  function isCurrentSystemAccessKeyActive(accessKey: AiChatSystemAccessKeySummary) {
    return getCurrentProviderActiveSavedKey()?.masked_value === accessKey.masked_value
  }

  function isCurrentSystemAccessKeyPlaintextVisible(keyId: string) {
    if (currentProviderUsesSystemCodexKeys.value) {
      return isCodexAccessKeyPlaintextVisible(keyId)
    }
    return isOllamaAccessKeyPlaintextVisible(keyId)
  }

  function isCurrentSystemAccessKeyRevealing(keyId: string) {
    return currentProviderUsesSystemCodexKeys.value
      ? revealingCodexAccessKeyId.value === keyId
      : revealingOllamaAccessKeyId.value === keyId
  }

  function isCurrentSystemAccessKeyDeleting(keyId: string) {
    return currentProviderUsesSystemCodexKeys.value
      ? deletingCodexAccessKeyId.value === keyId
      : deletingOllamaAccessKeyId.value === keyId
  }

  function getCodexAccessKeyPlaintext(keyId: string) {
    return codexAccessKeyPlaintexts[keyId] || ''
  }

  function buildProviderApiKeyPlaintextKey(providerId: string, keyId: string) {
    return `${providerId}::${keyId}`
  }

  function getProviderApiKeyPlaintext(providerId: string, keyId: string) {
    return providerApiKeyPlaintexts[buildProviderApiKeyPlaintextKey(providerId, keyId)] || ''
  }

  function getCurrentProviderKeyPlaintext(keyId: string) {
    return getProviderApiKeyPlaintext(selectedProviderId.value, keyId)
  }

  function isProviderKeyPlaintextVisible(providerId: string, keyId: string) {
    return Boolean(providerApiKeyPlaintextVisible[buildProviderApiKeyPlaintextKey(providerId, keyId)])
  }

  function isCurrentProviderKeyPlaintextVisible(keyId: string) {
    return isProviderKeyPlaintextVisible(selectedProviderId.value, keyId)
  }

  function getCurrentProviderKeyDisplayValue(keyId: string, maskedValue: string) {
    return isCurrentProviderKeyPlaintextVisible(keyId)
      ? getCurrentProviderKeyPlaintext(keyId) || maskedValue
      : maskedValue
  }

  function clearCurrentProviderApiKeyPlaintexts() {
    const prefix = `${selectedProviderId.value}::`
    for (const key of Object.keys(providerApiKeyPlaintexts)) {
      if (key.startsWith(prefix)) {
        delete providerApiKeyPlaintexts[key]
      }
    }
    for (const key of Object.keys(providerApiKeyPlaintextVisible)) {
      if (key.startsWith(prefix)) {
        delete providerApiKeyPlaintextVisible[key]
      }
    }
  }

  function clearInlineEditState() {
    editingProviderBaseUrlId.value = ''
    savingProviderBaseUrlId.value = ''
    providerBaseUrlEditDraft.value = ''
    providerBaseUrlEditOriginal.value = ''
    editingProviderKeyId.value = ''
    savingProviderKeyId.value = ''
    providerKeyEditDraft.value = ''
    providerKeyEditOriginal.value = ''
    editingPreferredModelIndex.value = null
    savingPreferredModelIndex.value = null
    preferredModelEditDraft.value = ''
    preferredModelEditOriginal.value = ''
  }

  function isEditingCurrentProviderBaseUrl(baseUrlId: string) {
    return editingProviderBaseUrlId.value === baseUrlId
  }

  function startEditCurrentProviderBaseUrl(savedBaseUrl: AiChatSavedBaseUrlSummary) {
    if (!isCurrent()) return
    if (!isAuthenticated.value || currentProviderConnectionReadonly.value || !savedBaseUrl.id) {
      return
    }

    editingProviderKeyId.value = ''
    editingPreferredModelIndex.value = null
    providerBaseUrlEditOriginal.value = savedBaseUrl.value
    providerBaseUrlEditDraft.value = savedBaseUrl.value
    editingProviderBaseUrlId.value = savedBaseUrl.id
  }

  function cancelEditCurrentProviderBaseUrl(baseUrlId?: string) {
    if (baseUrlId && editingProviderBaseUrlId.value !== baseUrlId) {
      return
    }
    editingProviderBaseUrlId.value = ''
    providerBaseUrlEditDraft.value = ''
    providerBaseUrlEditOriginal.value = ''
  }

  async function finishEditCurrentProviderBaseUrl(baseUrlId: string) {
    if (!isCurrent()) return
    if (!isAuthenticated.value || !selectedProviderId.value || editingProviderBaseUrlId.value !== baseUrlId) {
      return
    }
    if (savingProviderBaseUrlId.value === baseUrlId) {
      return
    }

    const normalizedBaseUrl = providerBaseUrlEditDraft.value.trim()
    if (!normalizedBaseUrl) {
      notify('warning', '地址不能为空')
      return
    }
    if (normalizedBaseUrl === providerBaseUrlEditOriginal.value.trim()) {
      cancelEditCurrentProviderBaseUrl(baseUrlId)
      return
    }

    const providerId = selectedProviderId.value
    const selection = providerSelection
    let saved = false
    savingProviderBaseUrlId.value = baseUrlId
    try {
      await aiProviderStore.updateProviderBaseUrl(providerId, baseUrlId, normalizedBaseUrl)
      saved = true
      notify('success', '已更新地址')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      if (isCurrentSelection(selection)) {
        savingProviderBaseUrlId.value = ''
        if (saved) cancelEditCurrentProviderBaseUrl(baseUrlId)
      }
    }
  }

  function isEditingCurrentProviderKey(keyId: string) {
    return editingProviderKeyId.value === keyId
  }

  async function startEditCurrentProviderKey(savedKey: AiChatSavedApiKeySummary) {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    const selection = providerSelection
    if (!isAuthenticated.value || !providerId || !savedKey.id) {
      return
    }
    if (revealingProviderKeyId.value === savedKey.id) {
      return
    }

    editingProviderBaseUrlId.value = ''
    editingPreferredModelIndex.value = null
    revealingProviderKeyId.value = savedKey.id
    try {
      const detail = await revealAiChatProviderKey(providerId, savedKey.id)
      if (!isCurrent() || providerSelection !== selection) {
        return
      }
      const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, savedKey.id)
      providerApiKeyPlaintexts[plaintextKey] = detail.plaintext_value
      providerKeyEditOriginal.value = detail.plaintext_value
      providerKeyEditDraft.value = detail.plaintext_value
      editingProviderKeyId.value = savedKey.id
    } catch (error) {
      if (isCurrent() && providerSelection === selection) notify('error', getErrorMessage(error))
    } finally {
      if (providerSelection === selection) revealingProviderKeyId.value = ''
    }
  }

  function cancelEditCurrentProviderKey(keyId?: string) {
    if (keyId && editingProviderKeyId.value !== keyId) {
      return
    }
    editingProviderKeyId.value = ''
    providerKeyEditDraft.value = ''
    providerKeyEditOriginal.value = ''
  }

  async function finishEditCurrentProviderKey(keyId: string) {
    if (!isCurrent()) return
    if (!isAuthenticated.value || !selectedProviderId.value || editingProviderKeyId.value !== keyId) {
      return
    }
    if (savingProviderKeyId.value === keyId) {
      return
    }

    const normalizedApiKey = providerKeyEditDraft.value.trim()
    if (!normalizedApiKey) {
      notify('warning', 'API Key 不能为空')
      return
    }
    if (normalizedApiKey === providerKeyEditOriginal.value.trim()) {
      cancelEditCurrentProviderKey(keyId)
      return
    }

    const providerId = selectedProviderId.value
    const selection = providerSelection
    let saved = false
    savingProviderKeyId.value = keyId
    try {
      await aiProviderStore.updateProviderKey(providerId, keyId, normalizedApiKey)
      const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, keyId)
      delete providerApiKeyPlaintexts[plaintextKey]
      delete providerApiKeyPlaintextVisible[plaintextKey]
      saved = true
      notify('success', '已更新 API Key')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      if (isCurrentSelection(selection)) {
        savingProviderKeyId.value = ''
        if (saved) cancelEditCurrentProviderKey(keyId)
      }
    }
  }

  function isEditingPreferredModel(index: number) {
    return editingPreferredModelIndex.value === index
  }

  function startEditPreferredModel(index: number, modelName: string) {
    if (!isCurrent()) return
    if (!selectedProviderId.value) {
      return
    }

    editingProviderBaseUrlId.value = ''
    editingProviderKeyId.value = ''
    preferredModelEditOriginal.value = modelName
    preferredModelEditDraft.value = modelName
    editingPreferredModelIndex.value = index
  }

  function cancelEditPreferredModel(index?: number) {
    if (typeof index === 'number' && editingPreferredModelIndex.value !== index) {
      return
    }
    editingPreferredModelIndex.value = null
    preferredModelEditDraft.value = ''
    preferredModelEditOriginal.value = ''
  }

  async function finishEditPreferredModel(index: number) {
    if (!isCurrent()) return
    if (!selectedProviderId.value || editingPreferredModelIndex.value !== index) {
      return
    }
    if (savingPreferredModelIndex.value === index) {
      return
    }

    const normalizedModelName = preferredModelEditDraft.value.trim()
    if (!normalizedModelName) {
      notify('warning', '模型名不能为空')
      return
    }
    if (normalizedModelName === preferredModelEditOriginal.value.trim()) {
      cancelEditPreferredModel(index)
      return
    }

    const selection = providerSelection
    let saved = false
    savingPreferredModelIndex.value = index
    try {
      await updatePreferredModel(index, normalizedModelName)
      saved = true
    } finally {
      if (isCurrentSelection(selection)) {
        savingPreferredModelIndex.value = null
        if (saved) cancelEditPreferredModel(index)
      }
    }
  }

  async function createOllamaAccessKeyWithPrompt() {
    if (!isAdmin.value) {
      return
    }

    generatingOllamaAccessKey.value = true
    try {
      const created = await createAiChatOllamaAccessKey()
      if (!isCurrent() || !currentProviderUsesSystemOllamaKeys.value) return
      ollamaAccessKeyPlaintexts[created.id] = created.plaintext_value
      ollamaAccessKeyPlaintextVisible[created.id] = false
      await loadOllamaAccessKeys()
      notify('success', '已生成新的访问 Key')
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      generatingOllamaAccessKey.value = false
    }
  }

  async function createCodexAccessKeyWithPrompt() {
    if (!isAdmin.value || !currentProviderCanManage.value) {
      return
    }

    generatingCodexAccessKey.value = true
    try {
      const created = await createAiChatCodexAccessKey()
      if (!isCurrent() || !currentProviderUsesSystemCodexKeys.value) return
      codexAccessKeyPlaintexts[created.id] = created.plaintext_value
      codexAccessKeyPlaintextVisible[created.id] = false
      await loadCodexAccessKeys()
      notify('success', '已生成新的访问 Token')
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      generatingCodexAccessKey.value = false
    }
  }

  async function revealCurrentOllamaAccessKey(keyId: string) {
    const selection = providerSelection
    if (!isAdmin.value || !keyId) {
      return ''
    }
    if (ollamaAccessKeyPlaintexts[keyId]) {
      return ollamaAccessKeyPlaintexts[keyId]
    }

    revealingOllamaAccessKeyId.value = keyId
    try {
      const detail = await revealAiChatOllamaAccessKey(keyId)
      if (!isCurrent() || providerSelection !== selection || !currentProviderUsesSystemOllamaKeys.value) return ''
      ollamaAccessKeyPlaintexts[keyId] = detail.plaintext_value
      return detail.plaintext_value
    } catch (error) {
      notify('error', getErrorMessage(error))
      return ''
    } finally {
      revealingOllamaAccessKeyId.value = ''
    }
  }

  async function toggleCurrentOllamaAccessKeyPlaintext(keyId: string) {
    if (!isAdmin.value || !keyId) {
      return
    }
    if (ollamaAccessKeyPlaintextVisible[keyId]) {
      ollamaAccessKeyPlaintextVisible[keyId] = false
      return
    }
    const selection = providerSelection
    const plaintext = await revealCurrentOllamaAccessKey(keyId)
    if (plaintext && isCurrentSelection(selection) && currentProviderUsesSystemOllamaKeys.value) {
      ollamaAccessKeyPlaintextVisible[keyId] = true
    }
  }

  async function revealCurrentCodexAccessKey(keyId: string) {
    const selection = providerSelection
    if (!isAdmin.value || !keyId) {
      return ''
    }
    if (codexAccessKeyPlaintexts[keyId]) {
      return codexAccessKeyPlaintexts[keyId]
    }

    revealingCodexAccessKeyId.value = keyId
    try {
      const detail = await revealAiChatCodexAccessKey(keyId)
      if (!isCurrent() || providerSelection !== selection || !currentProviderUsesSystemCodexKeys.value) return ''
      codexAccessKeyPlaintexts[keyId] = detail.plaintext_value
      return detail.plaintext_value
    } catch (error) {
      notify('error', getErrorMessage(error))
      return ''
    } finally {
      revealingCodexAccessKeyId.value = ''
    }
  }

  async function toggleCurrentCodexAccessKeyPlaintext(keyId: string) {
    if (!isAdmin.value || !keyId) {
      return
    }
    if (codexAccessKeyPlaintextVisible[keyId]) {
      codexAccessKeyPlaintextVisible[keyId] = false
      return
    }
    const selection = providerSelection
    const plaintext = await revealCurrentCodexAccessKey(keyId)
    if (plaintext && isCurrentSelection(selection) && currentProviderUsesSystemCodexKeys.value) {
      codexAccessKeyPlaintextVisible[keyId] = true
    }
  }

  async function toggleCurrentSystemAccessKeyPlaintext(keyId: string) {
    if (!isCurrent()) return
    if (currentProviderUsesSystemCodexKeys.value) {
      await toggleCurrentCodexAccessKeyPlaintext(keyId)
      return
    }
    await toggleCurrentOllamaAccessKeyPlaintext(keyId)
  }

  async function toggleCurrentProviderKeyPlaintext(keyId: string) {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    const selection = providerSelection
    if (!isAuthenticated.value || !providerId || !keyId || revealingProviderKeyId.value === keyId) {
      return
    }

    const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, keyId)
    if (providerApiKeyPlaintextVisible[plaintextKey]) {
      providerApiKeyPlaintextVisible[plaintextKey] = false
      return
    }

    if (providerApiKeyPlaintexts[plaintextKey]) {
      providerApiKeyPlaintextVisible[plaintextKey] = true
      return
    }

    revealingProviderKeyId.value = keyId
    try {
      const detail = await revealAiChatProviderKey(providerId, keyId)
      if (!isCurrent() || providerSelection !== selection) return
      providerApiKeyPlaintexts[plaintextKey] = detail.plaintext_value
      providerApiKeyPlaintextVisible[plaintextKey] = true
    } catch (error) {
      if (isCurrent() && providerSelection === selection) notify('error', getErrorMessage(error))
    } finally {
      if (providerSelection === selection) revealingProviderKeyId.value = ''
    }
  }

  async function deleteCurrentOllamaAccessKey(accessKey: AiChatOllamaAccessKeySummary) {
    if (!isAdmin.value || !accessKey.id) {
      return
    }

    const selection = providerSelection
    try {
      await confirmDialog('将删除这把系统访问 Key。已经分发出去的用户将无法继续使用它。', '删除系统访问 Key', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    const providerId = selectedProviderId.value
    const savedKeys = currentProviderSavedKeys.value.filter(savedKey => savedKey.masked_value === accessKey.masked_value)
    deletingOllamaAccessKeyId.value = accessKey.id
    try {
      await deleteAiChatOllamaAccessKey(accessKey.id)
      if (!isCurrent()) return
      delete ollamaAccessKeyPlaintexts[accessKey.id]
      delete ollamaAccessKeyPlaintextVisible[accessKey.id]
      if (providerId) {
        for (const savedKey of savedKeys) {
          if (!isCurrent()) return
          await aiProviderStore.deleteProviderKey(providerId, savedKey.id)
        }
      }
      if (isCurrentSelection(selection)) await loadOllamaAccessKeys()
      notify('success', '已删除系统访问 Key')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      deletingOllamaAccessKeyId.value = ''
    }
  }

  async function deleteCurrentCodexAccessKey(accessKey: AiChatCodexAccessKeySummary) {
    if (!isAdmin.value || !accessKey.id) {
      return
    }

    const selection = providerSelection
    try {
      await confirmDialog('将删除这把系统访问 Token。已经分发出去的用户将无法继续使用它。', '删除系统访问 Token', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    const providerId = selectedProviderId.value
    const savedKeys = currentProviderSavedKeys.value.filter(savedKey => savedKey.masked_value === accessKey.masked_value)
    deletingCodexAccessKeyId.value = accessKey.id
    try {
      await deleteAiChatCodexAccessKey(accessKey.id)
      if (!isCurrent()) return
      delete codexAccessKeyPlaintexts[accessKey.id]
      delete codexAccessKeyPlaintextVisible[accessKey.id]
      if (providerId) {
        for (const savedKey of savedKeys) {
          if (!isCurrent()) return
          await aiProviderStore.deleteProviderKey(providerId, savedKey.id)
        }
      }
      if (isCurrentSelection(selection)) await loadCodexAccessKeys()
      notify('success', '已删除系统访问 Token')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      deletingCodexAccessKeyId.value = ''
    }
  }

  async function deleteCurrentSystemAccessKey(accessKey: AiChatSystemAccessKeySummary) {
    if (!isCurrent()) return
    if (currentProviderUsesSystemCodexKeys.value) {
      await deleteCurrentCodexAccessKey(accessKey as AiChatCodexAccessKeySummary)
      return
    }
    await deleteCurrentOllamaAccessKey(accessKey as AiChatOllamaAccessKeySummary)
  }

  async function saveCurrentProviderConfig(options: { includeApiKey?: boolean; silent?: boolean; apiKey?: string; baseUrl?: string | null } = {}) {
    const providerId = selectedProviderId.value
    if (!isCurrent() || !isAuthenticated.value || !providerId) {
      return
    }

    const includeApiKey = options.includeApiKey ?? true
    const silent = options.silent ?? false
    const normalizedApiKey = includeApiKey ? (options.apiKey ?? '').trim() : ''
    if (includeApiKey) {
      aiProviderStore.updateProviderConfig(providerId, { apiKey: normalizedApiKey })
    }
    savingProviderConfig.value = true
    try {
      const hadDraftApiKey = includeApiKey && Boolean(normalizedApiKey)
      await aiProviderStore.saveProviderConfig(providerId, {
        includeApiKey,
        baseUrl: options.baseUrl,
        signal: lifetime.signal,
      })
      if (!isCurrent()) return
      if (!silent) {
        notify('success', hadDraftApiKey ? '已保存新 Key 到账号' : '已自动保存')
      }
      await refreshStatus(providerId)
    } catch (error) {
      if (isCurrent()) notify('error', getErrorMessage(error))
    } finally {
      savingProviderConfig.value = false
    }
  }

  async function saveCurrentProviderBaseUrl() {
    const providerId = selectedProviderId.value
    if (!isCurrent() || !isAuthenticated.value || !providerId || currentProviderConnectionReadonly.value) {
      return
    }

    const normalizedBaseUrl = currentBaseUrlInput.value.trim()
    if (!normalizedBaseUrl) {
      return
    }

    savingProviderConfig.value = true
    try {
      await aiProviderStore.saveProviderConfig(providerId, {
        includeApiKey: false,
        baseUrl: normalizedBaseUrl,
        signal: lifetime.signal,
      })
      if (!isCurrent()) return
      setBaseUrlDraft(providerId, '')
      notify('success', '已保存地址')
      await refreshStatus(providerId)
    } catch (error) {
      if (isCurrent()) notify('error', getErrorMessage(error))
    } finally {
      savingProviderConfig.value = false
    }
  }

  async function openAddCurrentProviderBaseUrlDialog() {
    if (!isCurrent()) return
    if (!isAuthenticated.value || !selectedProviderId.value || currentProviderConnectionReadonly.value) {
      return
    }

    const selection = providerSelection
    try {
      const result = await promptDialog(
        '',
        `新增${currentProviderConnectionFieldLabel.value}`,
        {
          confirmButtonText: '保存',
          cancelButtonText: '取消',
          customClass: 'ai-config-compact-prompt',
          inputValue: currentBaseUrlInput.value,
          inputPlaceholder: currentProviderConnectionPlaceholder.value,
          inputValidator: (value: string) => Boolean((value || '').trim()) || `${currentProviderConnectionFieldLabel.value}不能为空`,
        },
      )
      if (!isCurrent() || providerSelection !== selection) return
      currentBaseUrlInput.value = result.value || ''
      await saveCurrentProviderBaseUrl()
    } catch {
      return
    }
  }

  async function handleProviderBaseUrlChange() {
    if (!isCurrent()) return
    if (currentProviderConnectionReadonly.value) {
      return
    }
    if (isAuthenticated.value) {
      await saveCurrentProviderConfig({
        includeApiKey: false,
        silent: true,
      })
      return
    }
    await refreshStatus(selectedProviderId.value)
  }

  async function saveCurrentProviderApiKey() {
    const providerId = selectedProviderId.value
    if (!isCurrent() || !providerId) {
      return
    }

    const normalizedApiKey = currentApiKeyInput.value.trim()
    if (!normalizedApiKey) {
      return
    }

    if (isAuthenticated.value) {
      await saveCurrentProviderConfig({
        includeApiKey: true,
        silent: false,
        apiKey: normalizedApiKey,
      })
      if (isCurrent()) setApiKeyDraft(providerId, '')
      return
    }

    aiProviderStore.updateProviderConfig(providerId, { apiKey: normalizedApiKey })
    notify('success', '已保存到本地')
    await refreshStatus(providerId)
  }

  async function openAddCurrentProviderApiKeyDialog() {
    if (!isCurrent()) return
    if (!selectedProviderId.value || dialog.value?.options.inputType === 'password') {
      return
    }

    const selection = providerSelection
    try {
      const result = await promptDialog(
        '',
        `新增${currentProviderKeyFieldLabel.value}`,
        {
          confirmButtonText: '保存',
          cancelButtonText: '取消',
          customClass: 'ai-config-compact-prompt',
          inputType: 'password',
          inputValue: currentApiKeyInput.value,
          inputPlaceholder: currentProviderKeyInputPlaceholder.value,
          inputValidator: (value: string) => Boolean((value || '').trim()) || `${currentProviderKeyFieldLabel.value}不能为空`,
        },
      )
      if (!isCurrent() || providerSelection !== selection) return
      currentApiKeyInput.value = result.value || ''
      await saveCurrentProviderApiKey()
    } catch {
      return
    }
  }

  async function handleAddCurrentProviderKey() {
    if (!isCurrent()) return
    if (currentProviderUsesSystemOllamaKeys.value) {
      await createOllamaAccessKeyWithPrompt()
      return
    }
    if (currentProviderUsesSystemCodexKeys.value) {
      await createCodexAccessKeyWithPrompt()
      return
    }
    await openAddCurrentProviderApiKeyDialog()
  }

  async function activateOllamaAccessKeyForCurrentProvider(accessKey: AiChatOllamaAccessKeySummary) {
    const providerId = selectedProviderId.value
    if (!currentProviderUsesSystemOllamaKeys.value || !isAuthenticated.value || !providerId || !accessKey.id) {
      return
    }
    if (isOllamaAccessKeyActive(accessKey)) {
      return
    }

    activatingProviderKeyId.value = accessKey.id
    try {
      const existingSavedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
      if (existingSavedKey) {
        await aiProviderStore.activateProviderKey(providerId, existingSavedKey.id)
        notify('success', '已切换访问 Key')
        await refreshStatus(providerId)
        return
      }

      const plaintext = await revealCurrentOllamaAccessKey(accessKey.id)
      if (!isCurrent() || !plaintext || selectedProviderId.value !== providerId) {
        return
      }

      aiProviderStore.updateProviderConfig(providerId, { apiKey: plaintext })
      await aiProviderStore.saveProviderConfig(providerId, { includeApiKey: true, signal: lifetime.signal })
      if (!isCurrent()) return
      setApiKeyDraft(providerId, '')
      if (!isCurrent() || selectedProviderId.value !== providerId) {
        return
      }
      const savedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
      if (savedKey) {
        await aiProviderStore.activateProviderKey(providerId, savedKey.id)
      }
      notify('success', '已切换访问 Key')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      activatingProviderKeyId.value = ''
    }
  }

  async function activateCodexAccessKeyForCurrentProvider(accessKey: AiChatCodexAccessKeySummary) {
    const providerId = selectedProviderId.value
    if (!currentProviderUsesSystemCodexKeys.value || !isAuthenticated.value || !providerId || !accessKey.id) {
      return
    }
    if (isCodexAccessKeyActive(accessKey)) {
      return
    }

    activatingProviderKeyId.value = accessKey.id
    try {
      const existingSavedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
      if (existingSavedKey) {
        await aiProviderStore.activateProviderKey(providerId, existingSavedKey.id)
        notify('success', '已切换访问 Token')
        await refreshStatus(providerId)
        return
      }

      const plaintext = await revealCurrentCodexAccessKey(accessKey.id)
      if (!isCurrent() || !plaintext || selectedProviderId.value !== providerId) {
        return
      }

      aiProviderStore.updateProviderConfig(providerId, { apiKey: plaintext })
      await aiProviderStore.saveProviderConfig(providerId, { includeApiKey: true, signal: lifetime.signal })
      if (!isCurrent()) return
      setApiKeyDraft(providerId, '')
      if (!isCurrent() || selectedProviderId.value !== providerId) {
        return
      }
      const savedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
      if (savedKey) {
        await aiProviderStore.activateProviderKey(providerId, savedKey.id)
      }
      notify('success', '已切换访问 Token')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      activatingProviderKeyId.value = ''
    }
  }

  async function activateCurrentSystemAccessKeyForCurrentProvider(accessKey: AiChatSystemAccessKeySummary) {
    if (!isCurrent()) return
    if (currentProviderUsesSystemCodexKeys.value) {
      await activateCodexAccessKeyForCurrentProvider(accessKey as AiChatCodexAccessKeySummary)
      return
    }
    await activateOllamaAccessKeyForCurrentProvider(accessKey as AiChatOllamaAccessKeySummary)
  }

  async function handlePreferredModelsChange() {
    if (!selectedProviderId.value) {
      return
    }
    if (isAuthenticated.value) {
      await saveCurrentProviderConfig({
        includeApiKey: false,
        silent: true,
      })
      return
    }
    await refreshStatus(selectedProviderId.value)
  }

  async function updatePreferredModel(index: number, value: string) {
    const selection = providerSelection
    if (!selectedProviderId.value) {
      return
    }

    const normalizedModelName = value.trim()
    if (!normalizedModelName) {
      notify('warning', '模型名不能为空')
      return
    }
    const currentModelName = (currentPreferredModels.value[index] || '').trim()
    if (normalizedModelName === currentModelName) {
      return
    }

    if (await renameKeyLevelModel(currentModelName, normalizedModelName)) {
      return
    }
    if (!isCurrentSelection(selection)) return
    const nextModels = [...currentPreferredModels.value]
    nextModels[index] = normalizedModelName
    aiProviderStore.updateProviderConfig(selectedProviderId.value, {
      preferredModels: nextModels,
    })
    await handlePreferredModelsChange()
  }

  function getKeysContainingModel(modelName: string) {
    return currentProviderSavedKeys.value.filter(savedKey => savedKey.models?.includes(modelName))
  }

  async function saveCurrentProviderKeyModels(keyId: string, models: string[]) {
    if (!isCurrent() || !isAuthenticated.value || !selectedProviderId.value) {
      return false
    }
    const providerId = selectedProviderId.value
    savingProviderKeyId.value = keyId
    try {
      await aiProviderStore.updateProviderKeyModels(providerId, keyId, models)
      return true
    } catch (error) {
      notify('error', getErrorMessage(error))
      return false
    } finally {
      savingProviderKeyId.value = ''
    }
  }

  // 预设模型里属于 Key 级清单的模型，改名/删除落到对应 Key 上
  async function renameKeyLevelModel(oldName: string, newName: string) {
    const selection = providerSelection
    const savedKeys = getKeysContainingModel(oldName)
    for (const savedKey of savedKeys) {
      if (!isCurrentSelection(selection)) break
      await saveCurrentProviderKeyModels(savedKey.id, (savedKey.models || []).map(name => (name === oldName ? newName : name)))
    }
    return savedKeys.length > 0
  }

  async function removeKeyLevelModel(modelName: string) {
    const selection = providerSelection
    const savedKeys = getKeysContainingModel(modelName)
    for (const savedKey of savedKeys) {
      if (!isCurrentSelection(selection)) break
      await saveCurrentProviderKeyModels(savedKey.id, (savedKey.models || []).filter(name => name !== modelName))
    }
    return savedKeys.length > 0
  }

  async function promptKeyModelName(title: string, inputValue = '') {
    const selection = providerSelection
    try {
      const result = await promptDialog('', title, {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        customClass: 'ai-config-compact-prompt',
        inputValue,
        inputPlaceholder: '例如 claude-opus-5-5',
        inputValidator: (value: string) => Boolean((value || '').trim()) || '模型名不能为空',
      })
      return isCurrent() && providerSelection === selection ? (result.value || '').trim() : ''
    } catch {
      return ''
    }
  }

  async function addCurrentProviderKeyModel(savedKey: AiChatSavedApiKeySummary) {
    if (!isCurrent()) return
    const modelName = await promptKeyModelName(`为 ${savedKey.label || savedKey.masked_value} 新增模型`)
    if (!modelName || savedKey.models?.includes(modelName)) {
      return
    }
    await saveCurrentProviderKeyModels(savedKey.id, [...(savedKey.models || []), modelName])
  }

  async function editCurrentProviderKeyModel(savedKey: AiChatSavedApiKeySummary, modelIndex: number) {
    if (!isCurrent()) return
    const currentName = savedKey.models?.[modelIndex] || ''
    const modelName = await promptKeyModelName('修改模型', currentName)
    if (!modelName || modelName === currentName) {
      return
    }
    const nextModels = [...(savedKey.models || [])]
    nextModels[modelIndex] = modelName
    await saveCurrentProviderKeyModels(savedKey.id, nextModels)
  }

  async function removeCurrentProviderKeyModel(savedKey: AiChatSavedApiKeySummary, modelIndex: number) {
    if (!isCurrent()) return
    await saveCurrentProviderKeyModels(savedKey.id, (savedKey.models || []).filter((_, index) => index !== modelIndex))
  }

  async function addPreferredModel() {
    const modelName = currentNewModelInput.value.trim()
    if (!selectedProviderId.value || !modelName) {
      return
    }

    cancelEditPreferredModel()
    aiProviderStore.updateProviderConfig(selectedProviderId.value, {
      preferredModels: [...currentPreferredModels.value, modelName],
    })
    setNewModelDraft(selectedProviderId.value, '')
    await handlePreferredModelsChange()
  }

  async function openAddPreferredModelDialog() {
    if (!isCurrent()) return
    if (!selectedProviderId.value) {
      return
    }

    const selection = providerSelection
    try {
      const result = await promptDialog('', '新增模型', {
        confirmButtonText: '新增',
        cancelButtonText: '取消',
        customClass: 'ai-config-compact-prompt',
        inputValue: currentNewModelInput.value,
        inputPlaceholder: '例如 deepseek-chat',
        inputValidator: (value: string) => Boolean((value || '').trim()) || '模型名不能为空',
      })
      if (!isCurrent() || providerSelection !== selection) return
      currentNewModelInput.value = result.value || ''
      await addPreferredModel()
    } catch {
      return
    }
  }

  async function removePreferredModel(index: number) {
    if (!isCurrent()) return
    if (!selectedProviderId.value) {
      return
    }
    const selection = providerSelection
    cancelEditPreferredModel()
    if (await removeKeyLevelModel(currentPreferredModels.value[index] || '')) {
      return
    }
    if (!isCurrentSelection(selection)) return
    aiProviderStore.updateProviderConfig(selectedProviderId.value, {
      preferredModels: currentPreferredModels.value.filter((_, itemIndex) => itemIndex !== index),
    })
    await handlePreferredModelsChange()
  }

  async function reorderPreferredModel(oldIndex: number, newIndex: number) {
    if (!isCurrent()) return
    if (
      !selectedProviderId.value
      || oldIndex < 0
      || newIndex < 0
      || oldIndex >= currentPreferredModels.value.length
      || newIndex >= currentPreferredModels.value.length
      || oldIndex === newIndex
    ) {
      return
    }

    cancelEditPreferredModel()
    const nextModels = [...currentPreferredModels.value]
    const [movedModel] = nextModels.splice(oldIndex, 1)
    if (!movedModel) {
      return
    }
    nextModels.splice(newIndex, 0, movedModel)
    aiProviderStore.updateProviderConfig(selectedProviderId.value, {
      preferredModels: nextModels,
    })
    await handlePreferredModelsChange()
  }

  async function removeCurrentProviderConfig() {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    const selection = providerSelection
    if (!isAuthenticated.value || !providerId) {
      return
    }

    removingProviderConfig.value = true
    try {
      await aiProviderStore.deleteProviderConfig(providerId)
      if (!isCurrent()) return
      setBaseUrlDraft(providerId, '')
      setApiKeyDraft(providerId, '')
      if (isCurrentSelection(selection)) {
        clearCurrentProviderApiKeyPlaintexts()
        clearInlineEditState()
      }
      notify('success', '已清除账号中的来源配置')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      removingProviderConfig.value = false
    }
  }

  async function activateCurrentProviderBaseUrl(baseUrlId: string) {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    if (!isAuthenticated.value || !providerId) {
      return
    }
    if (currentProviderSavedBaseUrls.value.some(item => item.id === baseUrlId && item.is_active)) {
      return
    }

    activatingProviderBaseUrlId.value = baseUrlId
    try {
      await aiProviderStore.activateProviderBaseUrl(providerId, baseUrlId)
      notify('success', '已切换激活地址')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      activatingProviderBaseUrlId.value = ''
    }
  }

  async function deleteCurrentProviderBaseUrl(baseUrlId: string) {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    if (!isAuthenticated.value || !providerId) {
      return
    }

    const selection = providerSelection
    try {
      await confirmDialog('将删除这个已保存的地址。', '删除地址', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    deletingProviderBaseUrlId.value = baseUrlId
    try {
      await aiProviderStore.deleteProviderBaseUrl(providerId, baseUrlId)
      if (isCurrentSelection(selection)) cancelEditCurrentProviderBaseUrl(baseUrlId)
      notify('success', '已删除保存的地址')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      deletingProviderBaseUrlId.value = ''
    }
  }

  async function activateCurrentProviderKey(keyId: string) {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    if (!isAuthenticated.value || !providerId) {
      return
    }
    if (currentProviderSavedKeys.value.some(item => item.id === keyId && item.is_active)) {
      return
    }

    activatingProviderKeyId.value = keyId
    try {
      await aiProviderStore.activateProviderKey(providerId, keyId)
      notify('success', '已切换激活 Key')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      activatingProviderKeyId.value = ''
    }
  }

  async function deleteCurrentProviderKey(keyId: string) {
    if (!isCurrent()) return
    const providerId = selectedProviderId.value
    if (!isAuthenticated.value || !providerId) {
      return
    }

    const selection = providerSelection
    try {
      await confirmDialog('将删除这把已保存的 API Key。', '删除 API Key', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    deletingProviderKeyId.value = keyId
    try {
      await aiProviderStore.deleteProviderKey(providerId, keyId)
      const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, keyId)
      delete providerApiKeyPlaintexts[plaintextKey]
      delete providerApiKeyPlaintextVisible[plaintextKey]
      if (isCurrentSelection(selection)) cancelEditCurrentProviderKey(keyId)
      notify('success', '已删除保存的 API Key')
      await refreshStatus(providerId)
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      deletingProviderKeyId.value = ''
    }
  }

  async function refreshStatus(providerId = selectedProviderId.value) {
    if (!isCurrent() || !providerId || selectedProviderId.value !== providerId) {
      return
    }

    const selection = providerSelection
    const load = ++statusLoad
    const isSelected = () => isCurrentSelection(selection) && statusLoad === load
    statusLoading.value = true
    status.error = ''
    const connectionPayload = aiProviderStore.buildConnectionPayload(providerId)

    try {
      const nextStatus = await fetchAiChatStatus(connectionPayload, lifetime.signal)
      if (!isSelected()) return
      await aiProviderStore.syncDiscoveredModelsFromStatus(nextStatus, lifetime.signal)
      if (!isSelected()) return
      Object.assign(status, nextStatus)
      const effectiveModels = aiProviderStore.getEffectiveModels(providerId)
      if (effectiveModels.length) {
        status.default_model = effectiveModels[0]
        status.models = effectiveModels
      }
    } catch (error) {
      if (!isSelected()) return
      const message = getErrorMessage(error)
      const providerMeta = aiProviderStore.getProviderById(providerId)
      status.provider = providerId
      status.label = providerMeta?.label || providerId || '当前来源'
      status.kind = providerMeta?.kind || 'unknown'
      status.is_custom = providerMeta?.is_custom ?? false
      status.sharing_mode = providerMeta?.sharing_mode || 'builtin'
      status.can_manage = providerMeta?.can_manage ?? false
      status.available = false
      status.configured = false
      status.supports_stream = providerMeta?.supports_stream ?? true
      status.supports_vision = providerMeta?.supports_vision ?? false
      status.requires_api_key = providerMeta?.requires_api_key ?? false
      status.base_url = connectionPayload.base_url
      status.default_model = aiProviderStore.getEffectiveModel(providerId)
      status.models = aiProviderStore.getEffectiveModels(providerId)
      status.error = message
    } finally {
      if (isSelected()) statusLoading.value = false
    }
  }

  function openCustomProviderDialog() {
    if (!isCurrent()) return
    if (!isAuthenticated.value) {
      notify('warning', '登录后才能新增自定义来源')
      return
    }

    customProviderDraft.label = ''
    customProviderDraft.kind = 'openai_compatible'
    customProviderDraft.visibility = 'private'
    customProviderDraft.baseUrl = ''
    customProviderDraft.defaultModel = ''
    customProviderDialogVisible.value = true
  }

  async function createCustomProvider() {
    if (!isCurrent()) return
    if (!isAuthenticated.value) {
      notify('warning', '登录后才能新增自定义来源')
      return
    }
    if (!customProviderDraft.label.trim()) {
      notify('warning', '请先填写自定义来源名称')
      return
    }
    if (!customProviderDraft.baseUrl.trim()) {
      notify('warning', customProviderDraft.kind === 'codex_cli' ? '请先填写 Codex 命令' : '请先填写自定义来源地址')
      return
    }

    creatingCustomProvider.value = true
    try {
      const created = await aiProviderStore.createCustomProvider({
        label: customProviderDraft.label.trim(),
        kind: customProviderDraft.kind,
        visibility: customProviderDraft.visibility,
        base_url: customProviderDraft.baseUrl.trim(),
        default_model: customProviderDraft.defaultModel.trim() || undefined,
        models: [],
      })
      if (!isCurrent()) return
      customProviderDialogVisible.value = false
      await aiProviderStore.loadProviders(isAuthenticated.value, lifetime.signal)
      if (!isCurrent()) return
      selectProvider(created.id)
      setApiKeyDraft(created.id, '')
      setNewModelDraft(created.id, '')
      await syncSystemAccessKeysForSelection()
      await refreshStatus(created.id)
      notify('success', '已新增来源')
    } catch (error) {
      notify('error', getErrorMessage(error))
    } finally {
      creatingCustomProvider.value = false
    }
  }

  async function toggleCurrentProviderDisabled() {
    if (!isCurrent()) return
    const provider = currentProvider.value
    if (!provider || !canToggleCurrentProviderDisabled.value) {
      return
    }
    const disabled = !currentProviderDisabled.value
    const selection = providerSelection
    try {
      await confirmDialog(
        disabled
          ? `停用后 ${provider.label} 的 Key 保留，但 AI 对话、灵网、系统任务都不能再取用它，直到你在这里启用。`
          : `启用后 ${provider.label} 的 Key 会重新提供给 AI 对话、灵网和系统任务，可能产生费用。确认是你本人同意启用？`,
        disabled ? '停用来源' : '启用来源',
        { confirmButtonText: disabled ? '停用' : '启用', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    try {
      await aiProviderStore.setProviderDisabled(provider.id, disabled)
      notify('success', disabled ? '已停用' : '已启用')
    } catch (error) {
      notify('error', getErrorMessage(error))
    }
  }

  async function deleteCurrentCustomProvider() {
    if (!isCurrent()) return
    if (!isAuthenticated.value || !currentProvider.value?.is_custom || !currentProviderCanManage.value) {
      return
    }

    const selection = providerSelection
    try {
      await confirmDialog('将删除当前自定义来源，以及它对应的账号连接配置。', '删除自定义来源', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    try {
      await aiProviderStore.deleteCustomProvider(currentProvider.value.id)
      if (!isCurrent()) return
      await aiProviderStore.loadProviders(isAuthenticated.value, lifetime.signal)
      if (!isCurrent()) return
      ensureSelectedProvider()
      await syncSystemAccessKeysForSelection()
      await refreshStatus(selectedProviderId.value)
      notify('success', '已删除自定义来源')
    } catch (error) {
      notify('error', getErrorMessage(error))
    }
  }

  async function loadHiddenProviders(isLatest: () => boolean) {
    if (!isAuthenticated.value) {
      hiddenProviderIds.value = []
      providerOrderIds.value = []
      return
    }
    try {
      const hidden = await fetchAiChatHiddenProviders()
      if (!isLatest()) return
      hiddenProviderIds.value = hidden.items
    } catch {
      if (!isLatest()) return
      hiddenProviderIds.value = []
    }
    try {
      const order = await fetchAiChatProviderOrder()
      if (!isLatest()) return
      providerOrderIds.value = order.items
    } catch {
      if (!isLatest()) return
      providerOrderIds.value = []
    }
  }

  async function reorderProviderCard(oldIndex: number, newIndex: number) {
    const visibleIds = visibleProviders.value.map(provider => provider.id)
    if (
      !isCurrent() || !isAuthenticated.value || oldIndex === newIndex
      || oldIndex < 0 || newIndex < 0 || oldIndex >= visibleIds.length || newIndex >= visibleIds.length
    ) return
    const nextVisible = moveItem(visibleIds, oldIndex, newIndex)
    // 隐藏的来源保留原有排位，排在可见卡片之后
    const nextOrder = [...nextVisible, ...providerOrderIds.value.filter(id => !visibleIds.includes(id))]
    const previousOrder = providerOrderIds.value
    providerOrderIds.value = nextOrder
    try {
      const order = await saveAiChatProviderOrder(nextOrder)
      if (isCurrent() && providerOrderIds.value === nextOrder) providerOrderIds.value = order.items
    } catch (error) {
      if (isCurrent() && providerOrderIds.value === nextOrder) providerOrderIds.value = previousOrder
      notify('error', getErrorMessage(error))
    }
  }

  function getProviderReferencingApps(providerId: string) {
    return aiAppStore.definitions.filter(definition => {
      const config = aiAppStore.getAppConfig(definition.id)
      const appProviderId = config.provider.trim() || aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
      return appProviderId === providerId
    })
  }

  async function afterProviderListChanged(providerId: string) {
    if (!isCurrent()) return
    if (selectedProviderId.value === providerId) {
      overview()
      return
    }
    ensureSelectedProvider()
    await refreshStatus(selectedProviderId.value)
  }

  async function deleteProviderCard(providerId: string) {
    if (!isCurrent()) return
    const provider = aiProviderStore.getProviderById(providerId)
    if (!isAuthenticated.value || !provider) {
      return
    }
    const deletesCustomProvider = provider.is_custom && provider.can_manage
    const referencingApps = getProviderReferencingApps(providerId)
    const lines = [
      deletesCustomProvider
        ? `将删除自定义来源「${provider.label}」，以及它保存的地址和 Key。`
        : `将清除「${provider.label}」在账号中保存的地址、Key 和模型，并从列表中隐藏（可在「已隐藏」中恢复显示）。`,
    ]
    if (referencingApps.length) {
      lines.push(`正在被以下业务引用：${referencingApps.map(item => item.label).join('、')}。`)
    }
    const selection = providerSelection
    try {
      await confirmDialog(lines.join(''), deletesCustomProvider ? '删除自定义来源' : '删除来源', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    if (!isCurrent() || providerSelection !== selection) return

    try {
      if (deletesCustomProvider) {
        await aiProviderStore.deleteCustomProvider(providerId)
        if (!isCurrent()) return
        await aiProviderStore.loadProviders(isAuthenticated.value, lifetime.signal)
      } else {
        const hidden = await hideAiChatProvider(providerId)
        if (!isCurrent()) return
        hiddenProviderIds.value = hidden.items
        await aiProviderStore.deleteProviderConfig(providerId)
      }
      await afterProviderListChanged(providerId)
      notify('success', deletesCustomProvider ? '已删除自定义来源' : '已删除并隐藏来源')
    } catch (error) {
      notify('error', getErrorMessage(error))
    }
  }

  async function restoreHiddenProvider(providerId: string) {
    if (!isCurrent() || !isAuthenticated.value) return
    try {
      const hidden = await showAiChatProvider(providerId)
      if (!isCurrent()) return
      hiddenProviderIds.value = hidden.items
      if (!hiddenProviders.value.length) {
        hiddenProvidersDialogVisible.value = false
      }
    } catch (error) {
      notify('error', getErrorMessage(error))
    }
  }

  const drafts = {
    providerBaseUrlEditDraft, currentBaseUrl, currentBaseUrlInput, providerKeyEditDraft,
    currentApiKeyInput, preferredModelEditDraft, currentNewModelInput,
  }
  const modalVisibility = { hiddenProvidersDialogVisible, customProviderDialogVisible }

  function setDraft(name: keyof typeof drafts, value: string) {
    if (isCurrent()) drafts[name].value = value
  }

  function setDialogVisible(name: keyof typeof modalVisibility, visible: boolean) {
    if (isCurrent()) modalVisibility[name].value = visible
  }

  function setCustomProviderDraft(patch: Partial<CustomProviderDraft>) {
    if (!isCurrent()) return
    Object.assign(customProviderDraft, patch)
    if (patch.kind === 'codex_cli') {
      if (!customProviderDraft.baseUrl.trim()) customProviderDraft.baseUrl = DEFAULT_CODEX_COMMAND
      if (!customProviderDraft.defaultModel.trim()) customProviderDraft.defaultModel = DEFAULT_CODEX_MODEL
    }
  }

  function mount() {
    if (unsubscribeAccount || !isCurrent()) return
    unsubscribeAccount = account.subscribe(() => {
      if (account.getGeneration() !== accountGeneration) {
        dispose()
        return
      }
      const snapshot = account.getSnapshot()
      const lostAdmin = isAdmin.value && !snapshot.user?.is_superuser
      accountState.value = snapshot
      if (lostAdmin) {
        settleDialog(false)
        clearOllamaAccessKeyState()
        clearCodexAccessKeyState()
      }
    })
    accountState.value = account.getSnapshot()
    return loadProvidersAndStatus()
  }

  function dispose() {
    if (lifetime.signal.aborted) return
    lifetime.abort()
    unsubscribeAccount?.()
    settleDialog(false)
    clearCurrentProviderApiKeyPlaintexts()
    clearInlineEditState()
    clearOllamaAccessKeyState()
    clearCodexAccessKeyState()
    for (const providerId of Object.keys(apiKeyDrafts)) delete apiKeyDrafts[providerId]
    aiProviderStore.providerConfigs = {}
    notification.value = null
    void view.value
    workspace.dispose()
  }

  watch([isAuthenticated, isAdmin], () => {
    if (unsubscribeAccount && isCurrent()) return loadProvidersAndStatus()
  })

  const view = computed(() => {
    // These changes can affect the row display methods without changing the row list.
    void dictionaryVersion.value
    void aiProviderStore.providerConfigs
    void editingProviderBaseUrlId.value
    void editingProviderKeyId.value
    void editingPreferredModelIndex.value
    void revealingOllamaAccessKeyId.value
    void revealingCodexAccessKeyId.value
    void deletingOllamaAccessKeyId.value
    void deletingCodexAccessKeyId.value
    return {
      dialog: dialog.value,
      notification: notification.value,
      customProviderVisibilityOptions,
      selectedProviderId: selectedProviderId.value,
      hiddenProvidersDialogVisible: hiddenProvidersDialogVisible.value,
      status: { ...status },
      statusLoading: statusLoading.value,
      savingProviderConfig: savingProviderConfig.value,
      removingProviderConfig: removingProviderConfig.value,
      activatingProviderBaseUrlId: activatingProviderBaseUrlId.value,
      deletingProviderBaseUrlId: deletingProviderBaseUrlId.value,
      savingProviderBaseUrlId: savingProviderBaseUrlId.value,
      providerBaseUrlEditDraft: providerBaseUrlEditDraft.value,
      activatingProviderKeyId: activatingProviderKeyId.value,
      revealingProviderKeyId: revealingProviderKeyId.value,
      deletingProviderKeyId: deletingProviderKeyId.value,
      savingProviderKeyId: savingProviderKeyId.value,
      providerKeyEditDraft: editingProviderKeyId.value ? providerKeyEditDraft.value : '',
      generatingCodexAccessKey: generatingCodexAccessKey.value,
      generatingOllamaAccessKey: generatingOllamaAccessKey.value,
      customProviderDialogVisible: customProviderDialogVisible.value,
      creatingCustomProvider: creatingCustomProvider.value,
      savingPreferredModelIndex: savingPreferredModelIndex.value,
      preferredModelEditDraft: preferredModelEditDraft.value,
      customProviderDraft: { ...customProviderDraft },
      isAuthenticated: isAuthenticated.value,
      isAdmin: isAdmin.value,
      providers: providers.value,
      visibleProviders: visibleProviders.value,
      hiddenProviders: hiddenProviders.value,
      currentProvider: currentProvider.value,
      currentProviderCanManage: currentProviderCanManage.value,
      currentProviderRequiresApiKey: currentProviderRequiresApiKey.value,
      currentProviderHasSavedConfig: currentProviderHasSavedConfig.value,
      currentProviderSavedBaseUrls: currentProviderSavedBaseUrls.value,
      currentProviderSavedKeys: currentProviderSavedKeys.value,
      currentProviderHasKeyModels: currentProviderHasKeyModels.value,
      currentProviderUsesSystemAccessKeys: currentProviderUsesSystemAccessKeys.value,
      currentProviderSystemAccessKeys: currentProviderSystemAccessKeys.value,
      currentProviderSystemAccessKeysLoading: currentProviderSystemAccessKeysLoading.value,
      currentProviderHasKeySection: currentProviderHasKeySection.value,
      currentProviderConnectionReadonly: currentProviderConnectionReadonly.value,
      currentProviderConnectionFieldLabel: currentProviderConnectionFieldLabel.value,
      currentProviderConnectionPlaceholder: currentProviderConnectionPlaceholder.value,
      currentProviderKeyFieldLabel: currentProviderKeyFieldLabel.value,
      currentProviderKeyInputPlaceholder: currentProviderKeyInputPlaceholder.value,
      currentProviderKeyHelpVisible: currentProviderKeyHelpVisible.value,
      currentProviderKeyHelpTitle: currentProviderKeyHelpTitle.value,
      currentProviderNativeKeyHelpText: currentProviderNativeKeyHelpText.value,
      currentProviderAccessPolicyHelpText: currentProviderAccessPolicyHelpText.value,
      currentProviderDisabled: currentProviderDisabled.value,
      currentProviderDisabledReason: currentProviderDisabledReason.value,
      canToggleCurrentProviderDisabled: canToggleCurrentProviderDisabled.value,
      currentProviderSharingLabel: currentProviderSharingLabel.value,
      customProviderKindOptions: customProviderKindOptions.value,
      customProviderConnectionLabel: customProviderConnectionLabel.value,
      customProviderConnectionPlaceholder: customProviderConnectionPlaceholder.value,
      customProviderNamePlaceholder: customProviderNamePlaceholder.value,
      customProviderDefaultModelPlaceholder: customProviderDefaultModelPlaceholder.value,
      currentBaseUrl: currentBaseUrl.value,
      currentApiKeyInput: isAuthenticated.value ? '' : currentApiKeyInput.value,
      currentPreferredModels: currentPreferredModels.value,
      currentBaseUrlInput: currentBaseUrlInput.value,
      currentNewModelInput: currentNewModelInput.value,
      currentProviderIsCodex: currentProviderIsCodex.value,
      currentProviderIsOllama: currentProviderIsOllama.value,
    }
  })

  function getView() {
    return view.value
  }

  return {
    signal: lifetime.signal,
    mount,
    dispose,
    getView,
    watchView: (callback: (snapshot: ReturnType<typeof getView>) => void) => watch(getView, callback),
    setDraft,
    setDialogVisible,
    setCustomProviderDraft,
    setHiddenProvidersDialogVisible: (visible: boolean) => setDialogVisible('hiddenProvidersDialogVisible', visible),
    setCustomProviderDialogVisible: (visible: boolean) => setDialogVisible('customProviderDialogVisible', visible),
    settleDialog,
    clearNotification: () => { notification.value = null },
    handleProviderAssetChange,
    getProviderSummaryModel,
    getProviderStateLabel,
    getProviderStateClass,
    getCurrentSystemAccessKeyDisplayValue,
    isCurrentSystemAccessKeyActive,
    isCurrentSystemAccessKeyPlaintextVisible,
    isCurrentSystemAccessKeyRevealing,
    isCurrentSystemAccessKeyDeleting,
    isCurrentProviderKeyPlaintextVisible,
    getCurrentProviderKeyDisplayValue,
    isEditingCurrentProviderBaseUrl,
    startEditCurrentProviderBaseUrl,
    cancelEditCurrentProviderBaseUrl,
    finishEditCurrentProviderBaseUrl,
    isEditingCurrentProviderKey,
    startEditCurrentProviderKey,
    cancelEditCurrentProviderKey,
    finishEditCurrentProviderKey,
    isEditingPreferredModel,
    startEditPreferredModel,
    cancelEditPreferredModel,
    finishEditPreferredModel,
    toggleCurrentSystemAccessKeyPlaintext,
    toggleCurrentProviderKeyPlaintext,
    deleteCurrentSystemAccessKey,
    openAddCurrentProviderBaseUrlDialog,
    handleProviderBaseUrlChange,
    saveCurrentProviderApiKey,
    handleAddCurrentProviderKey,
    activateCurrentSystemAccessKeyForCurrentProvider,
    addCurrentProviderKeyModel,
    editCurrentProviderKeyModel,
    removeCurrentProviderKeyModel,
    openAddPreferredModelDialog,
    removePreferredModel,
    removeCurrentProviderConfig,
    activateCurrentProviderBaseUrl,
    deleteCurrentProviderBaseUrl,
    activateCurrentProviderKey,
    deleteCurrentProviderKey,
    refreshStatus,
    openCustomProviderDialog,
    createCustomProvider,
    toggleCurrentProviderDisabled,
    deleteCurrentCustomProvider,
    deleteProviderCard,
    restoreHiddenProvider,
    handleProviderChange,
    reorderPreferredModel,
    reorderProviderCard,
    openAddCurrentProviderApiKeyDialog,
  }
}

export type ProviderSettingsController = ReturnType<typeof createProviderSettingsController>
export type ProviderSettingsView = ReturnType<ProviderSettingsController['getView']>

function getErrorMessage(error: unknown) {
  if (typeof error === 'object' && error && 'response' in error) {
    const maybeError = error as {
      response?: {
        data?: {
          detail?: string
          message?: string
        }
      }
      message?: string
    }
    return maybeError.response?.data?.detail
      || maybeError.response?.data?.message
      || maybeError.message
      || '请求失败'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '请求失败'
}
