import DOMPurify from 'dompurify'
import { marked } from 'marked'

import {
  fetchAiChatStatus,
  fetchAiChatSessions,
  sendAiChatMessage,
  saveAiChatSessions,
  streamAiChatMessage,
  type AiChatProviderSummary,
  type AiChatResponse,
  type AiChatSessionImage,
  type AiChatSessionItem,
  type AiChatSessionMessage,
  type AiChatSessionsResponse,
  type AiChatSessionsUpdateRequest,
  type AiChatStatusResponse,
} from '@/api/aiChat'
import type { AccountSession } from '@/features/account/accountSession'
import { createAiProviderState } from '@/features/ai/aiProviderState'
import { createWorkspaceState } from '@/utils/workspaceState'
import { createAutoSave } from '@/utils/autoSave'
import type { ChatModelOption } from './ModelPool'
import { formatChatFileSize, type AiChatViewMode, type ChatWorkspaceActions } from './workspaceContract'

interface LocalChatImage {
  id: string
  name: string
  mime_type: string
  data_base64: string
  preview_url: string
  size: number
}

interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  images: LocalChatImage[]
  target_model_option_ids?: string[]
  provider_id?: string
  model_option_id?: string
  model?: string
  display_model?: string
  created_at?: string
  total_duration?: number
  pending?: boolean
  error?: boolean
  supports_stream?: boolean
}

interface PersistedAiChatSettings {
  version: 9
  providerId: string
  model: string
  selectedModelOptionIds: string[]
  viewMode: AiChatViewMode
}

type BattleVoteMap = Record<string, Record<string, string>>

interface ConversationRound {
  id: string
  userMessage: ChatMessage
  assistantMessages: ChatMessage[]
}

const SETTINGS_STORAGE_KEY = 'codeyun_ai_chat_settings_v1'
const CHAT_SESSION_DRAFT_STORAGE_KEY_PREFIX = 'codeyun_ai_chat_session_draft_v1'
const BATTLE_VOTES_STORAGE_KEY = 'codeyun_ai_chat_battle_votes_v1'
const MAX_IMAGE_SIZE_BYTES = 6 * 1024 * 1024
const MAX_ATTACHMENT_COUNT = 4


/** One composer and session library per account generation. React renders committed snapshots. */
export function createChatWorkspace(account: AccountSession) {
  const owner = account.getSnapshot().user?.id ?? 'anonymous'
  const generation = account.getGeneration()
  const lifetime = new AbortController()
  const signal = lifetime.signal
  const stopAccount = account.subscribe(() => {
    if (account.getGeneration() !== generation) lifetime.abort()
  })
  const workspace = createWorkspaceState()
  const { cell: ref, record, computed, watch } = workspace
  const aiProviderStore = createAiProviderState(workspace)
  const subscribers = new Set<() => void>()
  const providers = computed<AiChatProviderSummary[]>(() => aiProviderStore.providers)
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
    requires_api_key: false,
    base_url: '',
    default_model: 'qwen3.5:4b',
    models: [],
    error: '',
  })
  const statusLoading = ref(false)
  const sending = ref(false)
  const draft = ref('')
  const messages = ref<ChatMessage[]>([])
  const attachments = ref<LocalChatImage[]>([])
  const scrollRevision = ref(0)
  const selectedAssistantMessageId = ref('')
  const chatModelSelectionHydrated = ref(false)
  const chatSessionHydrated = ref(false)
  const sessionItems = ref<AiChatSessionItem[]>([])
  const activeSessionId = ref('')
  const battleVoteMap = ref<BattleVoteMap>(loadBattleVotes())

  let localIdSeed = 0
  const confirmation = ref<string | null>(null)
  let confirmRemoval: ((confirmed: boolean) => void) | undefined
  function resolveRemoval(confirmed: boolean) {
    const resolve = confirmRemoval
    confirmRemoval = undefined
    confirmation.value = null
    resolve?.(confirmed)
  }
  type NoticeKind = 'success' | 'warning' | 'error' | 'info'
  const notices = ref<{ id: number; kind: NoticeKind; text: string }[]>([])
  const noticeTimers = new Map<number, ReturnType<typeof setTimeout>>()
  let nextNoticeId = 0
  function notify(kind: NoticeKind, text: string) {
    if (signal.aborted) return
    const id = ++nextNoticeId
    notices.value = [...notices.value, { id, kind, text }]
    noticeTimers.set(id, setTimeout(() => {
      notices.value = notices.value.filter(item => item.id !== id)
      noticeTimers.delete(id)
    }, 3000))
  }
  let statusAttempt = 0

  const settings = record(loadInitialSettings())
  const isAuthenticated = () => owner !== 'anonymous'
  const chatSessionAutoSave = createAutoSave<AiChatSessionsUpdateRequest>({
    debounceMs: 1200,
    equals: areAiChatSessionsSnapshotsEqual,
    storageKey: () => buildChatSessionDraftStorageKey(),
    save: async snapshot => {
      signal.throwIfAborted()
      if (!isAuthenticated()) {
        sessionItems.value = snapshot.items
        return snapshot
      }
      const saved = await saveAiChatSessions(snapshot, signal)
      signal.throwIfAborted()
      sessionItems.value = saved.items
      return chatSessionsResponseToSnapshot(saved)
    },
    onError: error => {
      if (!signal.aborted) console.error('Failed to autosave AI chat session', error)
    },
  })
  chatSessionAutoSave.start()
  const chatModelOptions = computed<ChatModelOption[]>(() => (
    providers.value
      .flatMap(provider => {
        if (!aiProviderStore.hasEffectiveConnection(provider.id)) {
          return []
        }
        return aiProviderStore.getEffectiveModels(provider.id).map(model => ({
          id: `${provider.id}::${model}`,
          providerId: provider.id,
          providerLabel: provider.label,
          model,
          label: `${provider.label} / ${model}`,
          supportsVision: provider.supports_vision,
          supportsStream: provider.supports_stream,
        } satisfies ChatModelOption))
      })
      .filter((option): option is ChatModelOption => Boolean(option))
  ))
  const selectedModelOptions = computed(() => {
    const optionMap = new Map(chatModelOptions.value.map(option => [option.id, option]))
    return settings.selectedModelOptionIds
      .map(optionId => optionMap.get(optionId) ?? null)
      .filter((option): option is ChatModelOption => Boolean(option))
  })
  const addableModelOptions = computed(() => {
    const selectedIds = new Set(settings.selectedModelOptionIds)
    return chatModelOptions.value.filter(option => !selectedIds.has(option.id))
  })
  const assistantMessages = computed(() => messages.value.filter(message => message.role === 'assistant'))
  const conversationRounds = computed<ConversationRound[]>(() => {
    const rounds: ConversationRound[] = []
    let currentRound: ConversationRound | null = null

    for (const message of messages.value) {
      if (message.role === 'user') {
        currentRound = {
          id: message.id,
          userMessage: message,
          assistantMessages: [],
        }
        rounds.push(currentRound)
        continue
      }

      if (!currentRound) {
        continue
      }
      currentRound.assistantMessages.push(message)
    }

    return rounds
  })
  const activeSessionVotes = computed<Record<string, string>>(() => (
    activeSessionId.value ? battleVoteMap.value[activeSessionId.value] ?? {} : {}
  ))
  const battleVotedRoundCount = computed(() => Object.keys(activeSessionVotes.value).length)
  const battleScoreboard = computed(() => {
    const votes = activeSessionVotes.value
    const scores = new Map<string, { label: string; wins: number }>()

    for (const round of conversationRounds.value) {
      const winnerId = votes[round.id]
      if (!winnerId) {
        continue
      }
      const winner = round.assistantMessages.find(message => message.id === winnerId)
      if (!winner) {
        continue
      }
      const key = winner.model_option_id || winner.model || winner.display_model || winner.id
      const label = winner.display_model || winner.model || '未知模型'
      const entry = scores.get(key) ?? { label, wins: 0 }
      entry.wins += 1
      entry.label = label
      scores.set(key, entry)
    }

    return [...scores.entries()]
      .map(([key, value]) => ({ key, label: value.label, wins: value.wins }))
      .sort((left, right) => right.wins - left.wins || left.label.localeCompare(right.label))
  })
  const selectedAssistantMessage = computed(() => (
    assistantMessages.value.find(message => message.id === selectedAssistantMessageId.value) ?? null
  ))
  const renderedSelectedAssistantHtml = computed(() => {
    const content = selectedAssistantMessage.value?.content?.trim() || ''
    if (!content) {
      return ''
    }
    return renderMarkdown(content)
  })
  const selectedAssistantRoundIndex = computed(() => (
    conversationRounds.value.findIndex(round => round.assistantMessages.some(message => message.id === selectedAssistantMessageId.value))
  ))
  const primarySelectedModelOption = computed(() => selectedModelOptions.value[0] ?? null)
  const currentProvider = computed(() => providers.value.find(item => item.id === primarySelectedModelOption.value?.providerId) ?? null)
  const currentProviderLabel = computed(() => {
    if (!selectedModelOptions.value.length) {
      return status.label || '当前来源'
    }
    if (selectedModelOptions.value.length === 1) {
      return selectedModelOptions.value[0].providerLabel
    }
    return `${selectedModelOptions.value.length} 个模型`
  })
  const resolvedModelName = computed(() => primarySelectedModelOption.value?.model || settings.model.trim() || aiProviderStore.getEffectiveModel(settings.providerId) || status.default_model.trim())
  const selectedSupportsVision = computed(() => (
    selectedModelOptions.value.length > 0
    && selectedModelOptions.value.every(option => option.supportsVision)
  ))

  const canSend = computed(() => {
    if (!chatSessionHydrated.value || sending.value || statusLoading.value) {
      return false
    }
    if (!selectedModelOptions.value.length) {
      return false
    }
    if (attachments.value.length && !selectedSupportsVision.value) {
      return false
    }
    return Boolean(draft.value.trim() || attachments.value.length)
  })

  const composerNote = computed(() => {
    if (!chatModelOptions.value.length) {
      return '请先到配置页完成来源、连接信息和模型列表。'
    }
    if (!selectedModelOptions.value.length) {
      return '请先添加至少一个模型'
    }
    if (!status.configured) {
      return status.error || `${status.label} 尚未配置`
    }
    if (attachments.value.length && !selectedSupportsVision.value) {
      return '当前选中的模型里包含不支持图片输入的项，请调整模型选择或移除图片'
    }
    if (canSend.value) {
      if (selectedModelOptions.value.length === 1) {
        if (!status.available) {
          return `将直接尝试连接 ${currentProviderLabel.value}。`
        }
        return `准备就绪，将通过 ${currentProviderLabel.value} / ${resolvedModelName.value} 发送。`
      }
      return `准备就绪，将并发请求 ${selectedModelOptions.value.length} 个模型，并分别维护各自上下文。`
    }
    return '请选择模型并输入文本，或在支持视觉的模型下添加图片。'
  })
  const responseCapabilityNote = computed(() => {
    if (!selectedModelOptions.value.length) {
      return ''
    }

    const streamCount = selectedModelOptions.value.filter(option => option.supportsStream).length
    if (streamCount === selectedModelOptions.value.length) {
      return '当前模型支持流式输出正文；不会展示内部思考链。'
    }
    if (streamCount === 0) {
      return '当前模型会整段返回结果；不会逐段流式输出，也不会展示内部思考。'
    }
    return `${streamCount} 个模型支持流式输出，其余模型会整段返回；不会展示内部思考。`
  })
  const historySessionItems = computed(() => {
    const activeWorkspaceItem = buildActiveWorkspaceSessionItem()
    const merged = sessionItems.value
      .filter(item => item.id !== activeSessionId.value)
      .map(item => ({ ...item }))

    if (activeWorkspaceItem) {
      merged.push(activeWorkspaceItem)
    }

    return merged
      .sort((left, right) => (Number(right.updated_at || 0) - Number(left.updated_at || 0)) || left.id.localeCompare(right.id))
  })

  watch([() => settings.providerId, () => settings.model, () => settings.selectedModelOptionIds, () => settings.viewMode], persistSettings)
  watch(
    () => assistantMessages.value.map(message => message.id),
    assistantMessageIds => {
      if (!assistantMessageIds.length) {
        selectedAssistantMessageId.value = ''
        return
      }
      if (selectedAssistantMessageId.value && assistantMessageIds.includes(selectedAssistantMessageId.value)) {
        return
      }
      selectedAssistantMessageId.value = assistantMessageIds[assistantMessageIds.length - 1] ?? ''
    }
  )
  watch(chatModelOptions, () => {
    syncSelectedChatModelOptions()
  })
  const actions: ChatWorkspaceActions = {
    setMode: setViewMode,
    addModel: addSelectedModelOption,
    removeModel: removeSelectedModelOption,
    reorderModel: reorderSelectedModelOptions,
    setDraft: value => { draft.value = value },
    appendImages: appendImageFiles,
    removeAttachment,
    send: sendMessage,
    flush: () => signal.aborted ? Promise.resolve(false) : chatSessionAutoSave.flush(),
  }
  const snapshot = computed(() => ({
    mode: settings.viewMode,
    error: status.error || '',
    configured: chatModelOptions.value.length > 0,
    selected: selectedModelOptions.value,
    available: addableModelOptions.value,
    composer: {
      draft: draft.value,
      ready: chatSessionHydrated.value,
      images: attachments.value.map(({ id, name, preview_url, size }) => ({ id, name, preview_url, size })),
      canAttach: chatSessionHydrated.value && selectedSupportsVision.value,
      canSend: canSend.value,
      sending: sending.value,
      note: composerNote.value,
      capability: responseCapabilityNote.value,
    },
    rounds: conversationRounds.value,
    score: battleScoreboard.value, votedRounds: battleVotedRoundCount.value, votes: activeSessionVotes.value,
    selectedMessage: selectedAssistantMessage.value, selectedId: selectedAssistantMessageId.value,
    selectedHtml: renderedSelectedAssistantHtml.value, selectedRound: selectedAssistantRoundIndex.value,
    history: historySessionItems.value, activeSessionId: activeSessionId.value,
    confirmation: confirmation.value, notices: notices.value, scrollRevision: scrollRevision.value,
  }))
  watch(snapshot, () => { for (const listener of subscribers) listener() })
  watch(
    [
      () => settings.providerId,
      () => settings.model,
      () => settings.selectedModelOptionIds,
      () => draft.value,
      () => selectedAssistantMessageId.value,
      messages,
    ],
    () => {
      if (!chatSessionHydrated.value || signal.aborted) {
        return
      }
      chatSessionAutoSave.markDirty(buildChatSessionsSnapshot())
    },
  )

  function dispose() {
    lifetime.abort()
    stopAccount()
    chatSessionAutoSave.dispose({ flush: false })
    resolveRemoval(false)
    for (const timer of noticeTimers.values()) clearTimeout(timer)
    noticeTimers.clear()
    revokeImages(attachments.value)
    for (const message of messages.value) revokeImages(message.images)
    subscribers.clear()
    workspace.dispose()
  }

  function loadInitialSettings(): PersistedAiChatSettings {
    const fallback: PersistedAiChatSettings = {
      version: 9,
      providerId: '',
      model: '',
      selectedModelOptionIds: [],
      viewMode: 'chat',
    }

    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY)
    if (!raw) {
      return fallback
    }

    try {
      const parsed = JSON.parse(raw) as Partial<PersistedAiChatSettings>
      const selectedModelOptionIds = Array.isArray(parsed.selectedModelOptionIds)
        ? parsed.selectedModelOptionIds.filter((item): item is string => typeof item === 'string' && Boolean(item.trim()))
        : []
      return {
        version: 9,
        providerId: typeof parsed.providerId === 'string' ? parsed.providerId : fallback.providerId,
        model: typeof parsed.model === 'string' ? parsed.model : fallback.model,
        selectedModelOptionIds,
        viewMode: parsed.viewMode === 'battle' ? 'battle' : 'chat',
      }
    } catch (error) {
      console.warn('Failed to load AI chat settings', error)
      return fallback
    }
  }

  function persistSettings() {
    if (signal.aborted) return
    localStorage.setItem(
      SETTINGS_STORAGE_KEY,
      JSON.stringify({
        version: 9,
        providerId: settings.providerId,
        model: settings.model,
        selectedModelOptionIds: settings.selectedModelOptionIds,
        viewMode: settings.viewMode,
      } satisfies PersistedAiChatSettings)
    )
  }

  function loadBattleVotes(): BattleVoteMap {
    const raw = localStorage.getItem(BATTLE_VOTES_STORAGE_KEY)
    if (!raw) {
      return {}
    }
    try {
      const parsed = JSON.parse(raw) as unknown
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return {}
      }
      const normalized: BattleVoteMap = {}
      for (const [sessionId, rounds] of Object.entries(parsed as Record<string, unknown>)) {
        if (!rounds || typeof rounds !== 'object' || Array.isArray(rounds)) {
          continue
        }
        const roundVotes: Record<string, string> = {}
        for (const [roundId, messageId] of Object.entries(rounds as Record<string, unknown>)) {
          if (typeof messageId === 'string' && messageId) {
            roundVotes[roundId] = messageId
          }
        }
        if (Object.keys(roundVotes).length) {
          normalized[sessionId] = roundVotes
        }
      }
      return normalized
    } catch (error) {
      console.warn('Failed to load AI chat battle votes', error)
      return {}
    }
  }

  function persistBattleVotes() {
    if (signal.aborted) return
    localStorage.setItem(BATTLE_VOTES_STORAGE_KEY, JSON.stringify(battleVoteMap.value))
  }

  function buildChatSessionDraftStorageKey() {
    return `${CHAT_SESSION_DRAFT_STORAGE_KEY_PREFIX}:${owner}`
  }

  function buildEmptyChatSessionsSnapshot(): AiChatSessionsUpdateRequest {
    return {
      active_session_id: null,
      items: [],
    }
  }

  function chatSessionsResponseToSnapshot(response: AiChatSessionsResponse): AiChatSessionsUpdateRequest {
    return {
      active_session_id: response.active_session_id ?? null,
      items: [...(response.items || [])],
    }
  }

  function areAiChatSessionsSnapshotsEqual(
    left: AiChatSessionsUpdateRequest,
    right: AiChatSessionsUpdateRequest,
  ) {
    return JSON.stringify(left) === JSON.stringify(right)
  }

  function getSessionTitle(messages: ChatMessage[]) {
    for (const message of messages) {
      if (message.role !== 'user') {
        continue
      }
      const content = message.content.trim()
      if (content) {
        return content.replace(/\s+/g, ' ').slice(0, 40)
      }
      if (message.images.length) {
        return '图片对话'
      }
    }
    return '新会话'
  }

  function getSessionPreview(messages: ChatMessage[], draftText: string) {
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index]
      const content = message.content.trim()
      if (content) {
        return content.replace(/\s+/g, ' ').slice(0, 80)
      }
      if (message.images.length) {
        return '包含图片'
      }
    }
    if (draftText.trim()) {
      return `草稿：${draftText.trim().replace(/\s+/g, ' ').slice(0, 76)}`
    }
    return ''
  }

  function estimateBase64Size(dataBase64: string) {
    const normalized = (dataBase64 || '').trim()
    if (!normalized) {
      return 0
    }
    const padding = normalized.endsWith('==') ? 2 : (normalized.endsWith('=') ? 1 : 0)
    return Math.max(0, Math.floor((normalized.length * 3) / 4) - padding)
  }

  function buildImagePreviewUrl(image: AiChatSessionImage) {
    const mimeType = image.mime_type || 'image/png'
    return `data:${mimeType};base64,${image.data_base64}`
  }

  function serializeLocalImage(image: LocalChatImage): AiChatSessionImage {
    return {
      id: image.id,
      name: image.name || '',
      mime_type: image.mime_type || '',
      data_base64: image.data_base64,
    }
  }

  function restoreSessionImage(image: AiChatSessionImage): LocalChatImage {
    return {
      id: image.id,
      name: image.name || '',
      mime_type: image.mime_type || 'image/png',
      data_base64: image.data_base64,
      preview_url: buildImagePreviewUrl(image),
      size: estimateBase64Size(image.data_base64),
    }
  }

  function buildSessionMessagesSnapshot(messagesValue: ChatMessage[]): AiChatSessionMessage[] {
    return messagesValue.map(message => ({
      id: message.id,
      role: message.role,
      content: message.content,
      images: message.images.map(serializeLocalImage),
      target_model_option_ids: [...(message.target_model_option_ids ?? [])],
      provider_id: message.provider_id ?? '',
      model_option_id: message.model_option_id ?? '',
      model: message.model ?? '',
      display_model: message.display_model ?? '',
      created_at: message.created_at ?? null,
      total_duration: message.total_duration ?? null,
      error: Boolean(message.error || message.pending),
    }))
  }

  function shouldPersistSessionItem(item: AiChatSessionItem) {
    return Boolean(item.messages.length || item.draft.trim())
  }

  function buildActiveWorkspaceSessionItem(): AiChatSessionItem | null {
    if (!activeSessionId.value) {
      return null
    }

    const snapshotMessages = buildSessionMessagesSnapshot(messages.value)
    const item: AiChatSessionItem = {
      id: activeSessionId.value,
      title: getSessionTitle(messages.value),
      preview: getSessionPreview(messages.value, draft.value),
      provider_id: settings.providerId,
      model: settings.model,
      selected_model_option_ids: [...settings.selectedModelOptionIds],
      selected_assistant_message_id: selectedAssistantMessageId.value || null,
      draft: draft.value,
      messages: snapshotMessages,
      updated_at: Date.now() / 1000,
    }

    return shouldPersistSessionItem(item) ? item : null
  }

  function buildChatSessionsSnapshot(): AiChatSessionsUpdateRequest {
    const items = historySessionItems.value.map(item => ({ ...item }))
    const activeItem = buildActiveWorkspaceSessionItem()
    const activeSessionIds = new Set(items.map(item => item.id))
    const resolvedActiveSessionId = activeItem?.id ?? (activeSessionIds.has(activeSessionId.value) ? activeSessionId.value : null)

    return {
      active_session_id: resolvedActiveSessionId,
      items,
    }
  }

  function applySessionItemToWorkspace(
    item: AiChatSessionItem | null,
    options: { hydrateSelection?: boolean } = {},
  ) {
    revokeImages(attachments.value)
    attachments.value = []
    for (const message of messages.value) {
      revokeImages(message.images)
    }

    if (!item) {
      draft.value = ''
      messages.value = []
      selectedAssistantMessageId.value = ''
      return
    }

    if (options.hydrateSelection && item.selected_model_option_ids.length) {
      settings.providerId = item.provider_id || settings.providerId
      settings.model = item.model || settings.model
      settings.selectedModelOptionIds = [...item.selected_model_option_ids]
    }

    draft.value = item.draft || ''
    messages.value = item.messages.map(message => ({
      id: message.id,
      role: message.role,
      content: message.content,
      images: message.images.map(restoreSessionImage),
      target_model_option_ids: [...(message.target_model_option_ids || [])],
      provider_id: message.provider_id || undefined,
      model_option_id: message.model_option_id || undefined,
      model: message.model || undefined,
      display_model: message.display_model || undefined,
      created_at: message.created_at ?? undefined,
      total_duration: message.total_duration ?? undefined,
      pending: false,
      error: Boolean(message.error),
    }))
    selectedAssistantMessageId.value = item.selected_assistant_message_id || ''
  }

  function buildConnectionPayload(providerId = settings.providerId) {
    if (!providerId) {
      return {
        provider: '',
        base_url: '',
      }
    }
    return aiProviderStore.buildConnectionPayload(providerId)
  }

  async function initializeAiChatPage() {
    chatSessionHydrated.value = false
    await loadProvidersAndStatus()
    if (signal.aborted) return
    await loadPersistedChatSession()
    if (signal.aborted) return
    await scrollConversationToEnd()
    chatSessionHydrated.value = true
  }

  async function loadProvidersAndStatus() {
    chatModelSelectionHydrated.value = false
    try {
      await aiProviderStore.loadProviders(isAuthenticated(), signal)
      if (signal.aborted) return
      syncSelectedChatModelOptions()
    } catch (error) {
      if (signal.aborted) return
      const message = getErrorMessage(error)
      status.available = false
      status.error = message
      chatModelSelectionHydrated.value = true
      return
    }

    await refreshStatus(settings.providerId || aiProviderStore.defaultProviderId, true)
    if (signal.aborted) return
    chatModelSelectionHydrated.value = true
    syncSelectedChatModelOptions()
  }

  async function loadPersistedChatSession() {
    const emptySnapshot = buildEmptyChatSessionsSnapshot()
    let baseSnapshot = emptySnapshot

    try {
      if (isAuthenticated()) {
        const response = await fetchAiChatSessions(signal)
        baseSnapshot = chatSessionsResponseToSnapshot(response)
      }
    } catch (error) {
      if (signal.aborted) return
      console.error('Failed to load AI chat session', error)
    }

    if (signal.aborted) return
    const { snapshot, restored } = chatSessionAutoSave.loadSnapshot(baseSnapshot, { draftStrategy: 'auto' })
    const effectiveSnapshot = snapshot ?? baseSnapshot
    sessionItems.value = effectiveSnapshot.items
    activeSessionId.value = effectiveSnapshot.active_session_id || effectiveSnapshot.items[0]?.id || createLocalId('session')

    const activeItem = effectiveSnapshot.items.find(item => item.id === activeSessionId.value) ?? null
    const providerIdBeforeSessionRestore = settings.providerId
    applySessionItemToWorkspace(activeItem, {
      hydrateSelection: Boolean(activeItem?.selected_model_option_ids?.length),
    })

    if (activeItem?.selected_model_option_ids?.length) {
      syncSelectedChatModelOptions()
      if (settings.providerId !== providerIdBeforeSessionRestore) {
        await refreshStatus(settings.providerId || aiProviderStore.defaultProviderId, true)
      }
    }

    if (restored && !signal.aborted) {
      chatSessionAutoSave.markDirty(effectiveSnapshot)
    }
  }

  async function startNewSession() {
    if (chatSessionHydrated.value) {
      await chatSessionAutoSave.flush()
    }
    if (signal.aborted) return
    activeSessionId.value = createLocalId('session')
    applySessionItemToWorkspace(null)
    await scrollConversationToEnd()
  }

  async function switchSession(sessionId: string) {
    if (!sessionId || sessionId === activeSessionId.value) {
      return
    }

    if (chatSessionHydrated.value) {
      await chatSessionAutoSave.flush()
    }
    if (signal.aborted) return

    sessionItems.value = buildChatSessionsSnapshot().items
    activeSessionId.value = sessionId
    const targetSession = sessionItems.value.find(item => item.id === sessionId) ?? null
    applySessionItemToWorkspace(targetSession, {
      hydrateSelection: Boolean(targetSession?.selected_model_option_ids?.length),
    })
    if (targetSession?.selected_model_option_ids?.length) {
      syncSelectedChatModelOptions()
      await refreshStatus(settings.providerId || aiProviderStore.defaultProviderId, true)
    }
    await scrollConversationToEnd()
  }

  async function removeSession(sessionId: string) {
    const targetSession = historySessionItems.value.find(item => item.id === sessionId)
    if (!targetSession) {
      return
    }

    if (confirmation.value || signal.aborted) return
    const confirmed = await new Promise<boolean>(resolve => {
      confirmRemoval = resolve
      confirmation.value = targetSession.title || '未命名会话'
    })
    if (!confirmed) return

    if (signal.aborted) return
    if (chatSessionHydrated.value) {
      await chatSessionAutoSave.flush()
    }
    if (signal.aborted) return

    const remainingItems = buildChatSessionsSnapshot().items.filter(item => item.id !== sessionId)
    sessionItems.value = remainingItems

    if (activeSessionId.value === sessionId) {
      const nextActive = remainingItems[0] ?? null
      activeSessionId.value = nextActive?.id || createLocalId('session')
      applySessionItemToWorkspace(nextActive)
    }

    chatSessionAutoSave.markDirty({
      active_session_id: remainingItems.some(item => item.id === activeSessionId.value) ? activeSessionId.value : (remainingItems[0]?.id ?? null),
      items: remainingItems,
    }, { immediate: true })
  }

  function syncSelectedChatModelOptions(forceReset = false) {
    const availableOptionIds = new Set(chatModelOptions.value.map(option => option.id))
    const normalizedSelectedIds = settings.selectedModelOptionIds.filter(optionId => availableOptionIds.has(optionId))

    if (!availableOptionIds.size) {
      if (!settings.providerId) {
        settings.providerId = aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
      }
      if (!settings.model) {
        settings.model = aiProviderStore.getEffectiveModel(settings.providerId) || ''
      }
      return
    }

    if (normalizedSelectedIds.length) {
      settings.selectedModelOptionIds = normalizedSelectedIds
    } else if (!chatModelSelectionHydrated.value && settings.selectedModelOptionIds.length) {
      return
    } else {
      settings.selectedModelOptionIds = []
      if (!settings.providerId) {
        settings.providerId = aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
      }
      if (!settings.model) {
        settings.model = aiProviderStore.getEffectiveModel(settings.providerId) || ''
      }
      return
    }

    const primaryOption = selectedModelOptions.value[0] ?? chatModelOptions.value.find(option => option.id === settings.selectedModelOptionIds[0]) ?? null
    if (primaryOption) {
      settings.providerId = primaryOption.providerId
      settings.model = primaryOption.model
      return
    }

    settings.providerId = aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
    settings.model = aiProviderStore.getEffectiveModel(settings.providerId) || ''
  }

  async function refreshStatus(providerId = settings.providerId, forceModel = false) {
    if (signal.aborted) return
    const attempt = ++statusAttempt
    if (!providerId) {
      statusLoading.value = false
      status.available = false
      status.configured = false
      status.error = '请先到配置页预设一个可用模型'
      return
    }

    statusLoading.value = true
    status.error = ''
    const connectionPayload = buildConnectionPayload(providerId)

    try {
      const nextStatus = await fetchAiChatStatus(connectionPayload, signal)
      if (signal.aborted || attempt !== statusAttempt) return
      await aiProviderStore.syncDiscoveredModelsFromStatus(nextStatus, signal)
      if (signal.aborted || attempt !== statusAttempt) return
      Object.assign(status, nextStatus)
      const effectiveModels = aiProviderStore.getEffectiveModels(nextStatus.provider)
      if (effectiveModels.length) {
        status.default_model = effectiveModels[0]
        status.models = effectiveModels
      }
      settings.providerId = nextStatus.provider
      if (forceModel && !settings.model.trim()) {
        settings.model = aiProviderStore.getEffectiveModel(nextStatus.provider) || nextStatus.default_model || ''
      }
    } catch (error) {
      if (signal.aborted || attempt !== statusAttempt) return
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
      status.default_model = aiProviderStore.getEffectiveModel(providerId) || (providerMeta?.default_model ?? '')
      status.models = status.default_model ? [status.default_model] : []
      status.error = message
    } finally {
      if (attempt === statusAttempt) statusLoading.value = false
    }
  }

  async function syncAfterModelSelectionChange() {
    syncSelectedChatModelOptions()
    await refreshStatus(settings.providerId, true)

    if (!signal.aborted && attachments.value.length && !selectedSupportsVision.value) {
      notify('warning', '当前选中的模型里包含不支持图片输入的项，请调整模型选择或移除图片后再发送')
    }
  }

  function backfillUserHistoryForModelOption(optionId: string) {
    if (!optionId) {
      return
    }

    messages.value = messages.value.map(message => {
      if (message.role !== 'user') {
        return message
      }

      const nextTargetIds = Array.from(new Set([...(message.target_model_option_ids ?? []), optionId]))
      if (
        message.target_model_option_ids?.length
        && nextTargetIds.length === message.target_model_option_ids.length
      ) {
        return message
      }

      return {
        ...message,
        target_model_option_ids: nextTargetIds,
      }
    })
  }

  async function addSelectedModelOption(optionId: string) {
    if (!addableModelOptions.value.some(option => option.id === optionId)) {
      return
    }

    backfillUserHistoryForModelOption(optionId)
    settings.selectedModelOptionIds = [...settings.selectedModelOptionIds, optionId]
    await syncAfterModelSelectionChange()
  }

  async function removeSelectedModelOption(optionId: string) {
    settings.selectedModelOptionIds = settings.selectedModelOptionIds.filter(id => id !== optionId)
    await syncAfterModelSelectionChange()
  }

  async function reorderSelectedModelOptions(sourceId: string, targetId: string) {
    const reorderedIds = [...settings.selectedModelOptionIds]
    const oldIndex = reorderedIds.indexOf(sourceId)
    const newIndex = reorderedIds.indexOf(targetId)
    if (oldIndex < 0 || newIndex < 0 || oldIndex === newIndex) {
      return
    }

    reorderedIds.splice(oldIndex, 1)
    reorderedIds.splice(newIndex, 0, sourceId)
    settings.selectedModelOptionIds = reorderedIds
    await syncAfterModelSelectionChange()
  }

  async function appendImageFiles(files: File[]) {
    if (signal.aborted || !chatSessionHydrated.value || !selectedSupportsVision.value) return
    const sessionId = activeSessionId.value
    const remainingSlots = MAX_ATTACHMENT_COUNT - attachments.value.length
    if (remainingSlots <= 0) {
      notify('warning', `当前最多附带 ${MAX_ATTACHMENT_COUNT} 张图片`)
      return
    }

    const pickedFiles = files.slice(0, remainingSlots)
    for (const file of pickedFiles) {
      if (!file.type.startsWith('image/')) {
        notify('warning', `${file.name} 不是图片，已跳过`)
        continue
      }
      if (file.size > MAX_IMAGE_SIZE_BYTES) {
        notify('warning', `${file.name} 超过 ${formatChatFileSize(MAX_IMAGE_SIZE_BYTES)}，已跳过`)
        continue
      }

      try {
        const image = await createAttachmentFromFile(file)
        if (signal.aborted || sessionId !== activeSessionId.value || !selectedSupportsVision.value || attachments.value.length >= MAX_ATTACHMENT_COUNT) {
          revokeImages([image])
          return
        }
        attachments.value = [...attachments.value, image]
      } catch (error) {
        if (signal.aborted) return
        console.error('Failed to prepare image attachment', error)
        notify('error', `读取图片失败：${file.name}`)
      }
    }

    if (files.length > pickedFiles.length) {
      notify('info', `已截断为前 ${MAX_ATTACHMENT_COUNT} 张图片`)
    }
  }

  function removeAttachment(imageId: string) {
    const target = attachments.value.find(item => item.id === imageId)
    if (!target) {
      return
    }
    revokeImages([target])
    attachments.value = attachments.value.filter(item => item.id !== imageId)
  }

  async function sendMessage() {
    if (signal.aborted || !canSend.value) {
      return
    }
    if (!activeSessionId.value) {
      activeSessionId.value = createLocalId('session')
    }

    const targetModelOptions = selectedModelOptions.value
    if (!targetModelOptions.length) {
      notify('warning', '请先添加至少一个模型')
      return
    }

    const outgoingImages = attachments.value
    attachments.value = []

    const userMessage: ChatMessage = {
      id: createLocalId('user'),
      role: 'user',
      content: draft.value.trim(),
      images: outgoingImages,
      target_model_option_ids: targetModelOptions.map(option => option.id),
      created_at: new Date().toISOString(),
    }
    const placeholders = targetModelOptions.map(option => {
      const placeholder: ChatMessage = {
        id: createLocalId('assistant'),
        role: 'assistant',
        content: '',
        images: [],
        provider_id: option.providerId,
        model_option_id: option.id,
        model: option.model,
        display_model: option.label,
        pending: true,
        supports_stream: option.supportsStream,
      }
      return {
        option,
        placeholder,
      }
    })
    messages.value = [...messages.value, userMessage, ...placeholders.map(({ placeholder }) => placeholder)]
    selectedAssistantMessageId.value = placeholders[0]?.placeholder.id ?? ''
    draft.value = ''
    sending.value = true
    await scrollConversationToEnd()

    try {
      await Promise.allSettled(
        placeholders.map(({ option, placeholder }) => sendMessageToModel(option, placeholder.id))
      )
    } finally {
      sending.value = false
      await scrollConversationToEnd()
    }
  }

  function selectAssistantMessage(messageId: string) {
    selectedAssistantMessageId.value = messageId
  }

  function setViewMode(mode: AiChatViewMode) {
    if (settings.viewMode === mode) {
      return
    }
    settings.viewMode = mode
    if (mode === 'battle') {
      void scrollConversationToEnd()
    }
  }

  function roundVoteWinnerId(roundId: string) {
    return activeSessionVotes.value[roundId] ?? ''
  }

  function writeRoundVote(roundId: string, messageId: string) {
    const sessionId = activeSessionId.value
    if (!sessionId) {
      return
    }
    const nextRounds = { ...(battleVoteMap.value[sessionId] ?? {}) }
    if (messageId) {
      nextRounds[roundId] = messageId
    } else {
      delete nextRounds[roundId]
    }
    const nextMap: BattleVoteMap = { ...battleVoteMap.value }
    if (Object.keys(nextRounds).length) {
      nextMap[sessionId] = nextRounds
    } else {
      delete nextMap[sessionId]
    }
    battleVoteMap.value = nextMap
    persistBattleVotes()
  }

  function voteRound(roundId: string, messageId: string) {
    writeRoundVote(roundId, roundVoteWinnerId(roundId) === messageId ? '' : messageId)
  }

  function buildConversationHistoryForModel(modelOptionId: string) {
    return messages.value
      .filter(message => !message.pending && !message.error)
      .filter(message => {
        if (message.role === 'user') {
          return !message.target_model_option_ids?.length || message.target_model_option_ids.includes(modelOptionId)
        }
        return message.model_option_id === modelOptionId
      })
      .map(message => ({
        role: message.role,
        content: message.content,
        images: message.images.map(image => ({
          name: image.name,
          mime_type: image.mime_type,
          data_base64: image.data_base64,
        })),
      }))
  }

  async function sendMessageToModel(option: ChatModelOption, placeholderId: string) {
    if (signal.aborted) return
    const requestPayload = {
      ...buildConnectionPayload(option.providerId),
      model: option.model,
      stream: option.supportsStream,
      messages: buildConversationHistoryForModel(option.id),
    }

    try {
      if (option.supportsStream) {
        await streamAiChatMessage(requestPayload, event => {
          if (signal.aborted) return
          if (event.type === 'delta') {
            appendAssistantDelta(
              placeholderId,
              event.delta,
              event.model ?? undefined,
              event.created_at ?? undefined,
              option,
            )
            return
          }

          if (event.type === 'done') {
            fillAssistantMessage(placeholderId, event, option)
          }
        }, signal)
      } else {
        const response = await sendAiChatMessage(requestPayload, signal)
        if (signal.aborted) return
        fillAssistantMessage(placeholderId, response, option)
      }
    } catch (error) {
      if (signal.aborted) return
      const errorMessage = getErrorMessage(error)
      updateMessage(placeholderId, target => {
        target.pending = false
        target.error = true
        target.content = target.content.trim()
          ? `${target.content}\n\n[流式中断] ${errorMessage}`
          : errorMessage
      })
    }
  }

  function fillAssistantMessage(messageId: string, response: AiChatResponse, option?: ChatModelOption) {
    updateMessage(messageId, target => {
      target.pending = false
      target.error = false
      target.content = response.content
      target.model = response.model
      target.display_model = option ? `${option.providerLabel} / ${response.model}` : target.display_model
      target.supports_stream = option?.supportsStream ?? target.supports_stream
      target.created_at = response.created_at ?? new Date().toISOString()
      target.total_duration = response.total_duration ?? undefined
    })
  }

  function appendAssistantDelta(
    messageId: string,
    delta: string,
    model?: string,
    createdAt?: string,
    option?: ChatModelOption,
  ) {
    updateMessage(messageId, target => {
      target.pending = true
      target.error = false
      target.content += delta
      target.supports_stream = option?.supportsStream ?? target.supports_stream
      if (model) {
        target.model = model
        if (option) {
          target.display_model = `${option.providerLabel} / ${model}`
        }
      }
      if (createdAt && !target.created_at) {
        target.created_at = createdAt
      }
    })
    void scrollConversationToEnd()
  }

  async function createAttachmentFromFile(file: File): Promise<LocalChatImage> {
    const dataUrl = await readFileAsDataUrl(file)
    const commaIndex = dataUrl.indexOf(',')
    const dataBase64 = commaIndex >= 0 ? dataUrl.slice(commaIndex + 1) : dataUrl

    return {
      id: createLocalId('image'),
      name: file.name,
      mime_type: file.type || 'image/*',
      data_base64: dataBase64 || dataUrl,
      preview_url: URL.createObjectURL(file),
      size: file.size,
    }
  }

  function readFileAsDataUrl(file: File) {
    return new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
      reader.onerror = () => reject(reader.error ?? new Error('Failed to read file'))
      reader.readAsDataURL(file)
    })
  }

  function revokeImages(images: LocalChatImage[]) {
    for (const image of images) {
      if (image.preview_url && image.preview_url.startsWith('blob:')) {
        URL.revokeObjectURL(image.preview_url)
      }
    }
  }

  function createLocalId(prefix: string) {
    localIdSeed += 1
    return `${prefix}-${Date.now()}-${localIdSeed}`
  }

  function updateMessage(id: string, update: (message: ChatMessage) => void) {
    const index = messages.value.findIndex(message => message.id === id)
    if (index < 0) return
    const next = [...messages.value]
    const message = { ...next[index]! }
    update(message)
    next[index] = message
    messages.value = next
  }

  function scrollConversationToEnd() { scrollRevision.value += 1 }

  async function copyText(content: string) {
    try {
      await navigator.clipboard.writeText(content)
      notify('success', '已复制到剪贴板')
    } catch (error) {
      console.error('Failed to copy content', error)
      notify('error', '复制失败，请检查浏览器权限')
    }
  }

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

  return {
    start: initializeAiChatPage, dispose, actions, getSnapshot: () => snapshot.value,
    subscribe(listener: () => void) {
      subscribers.add(listener)
      return () => { subscribers.delete(listener) }
    },
    startNewSession, switchSession, removeSession, resolveRemoval,
    selectAssistantMessage, voteRound, copyText,
  }
}

export type ChatWorkspaceController = ReturnType<typeof createChatWorkspace>
export type ChatWorkspaceView = ReturnType<ChatWorkspaceController['getSnapshot']>

export function formatCompactIndex(index: number, total: number) {
  const normalizedIndex = Math.max(0, index) + 1
  const padLength = total >= 100 ? 3 : (total >= 10 ? 2 : 1)
  return String(normalizedIndex).padStart(padLength, '0')
}

export function renderMarkdown(content: string) {
  const html = marked.parse(content, {
    async: false,
    breaks: true,
    gfm: true,
  }) as string
  return DOMPurify.sanitize(html)
}

export function renderMessageHtml(message: ChatMessage) {
  const content = message.content?.trim() || ''
  return content ? renderMarkdown(content) : ''
}

export function battleWinnerLabel(round: ConversationRound, winnerId: string) {
  if (!winnerId) {
    return ''
  }
  const winner = round.assistantMessages.find(message => message.id === winnerId)
  return winner ? (winner.display_model || winner.model || 'AI 回复') : ''
}

export function getAssistantMessageStateText(message: ChatMessage) {
  if (message.error) {
    return '生成异常'
  }
  if (message.pending) {
    if (message.supports_stream) {
      return message.content.trim() ? '流式输出中' : '思考中'
    }
    return '整段生成中'
  }
  return message.created_at ? formatTime(message.created_at) : '已完成'
}

export function getAssistantMessagePendingHint(message: ChatMessage) {
  if (message.supports_stream) {
    return message.content.trim()
      ? '支持流式的模型会在这里持续追加正文。'
      : '正在等待首段正文返回。'
  }
  return '当前来源不支持流式输出，会在生成完成后一次性显示结果。'
}

export function formatTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }
  return date.toLocaleString()
}

export function formatSessionUpdateTime(value: number) {
  const date = new Date(value * 1000)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  return date.toLocaleString()
}

export function formatDuration(value: number) {
  const milliseconds = value / 1_000_000
  if (milliseconds < 1000) {
    return `${milliseconds.toFixed(0)} ms`
  }
  return `${(milliseconds / 1000).toFixed(2)} s`
}
