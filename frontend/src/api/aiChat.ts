import api from '@/api'

const AI_CHAT_REQUEST_TIMEOUT_MS = 5 * 60 * 1000

type StreamEventType = 'delta' | 'done' | 'error'

export interface AiChatImageInput {
  name?: string | null
  mime_type?: string | null
  data_base64: string
}

export interface AiChatMessageInput {
  role: 'user' | 'assistant'
  content: string
  images?: AiChatImageInput[]
}

export interface AiChatRequest {
  provider?: string | null
  base_url?: string | null
  api_key?: string | null
  messages: AiChatMessageInput[]
  model?: string | null
  system_prompt?: string | null
  temperature?: number | null
  stream?: boolean | null
}

export interface AiChatResponse {
  model: string
  content: string
  created_at?: string | null
  done_reason?: string | null
  prompt_eval_count?: number | null
  eval_count?: number | null
  total_duration?: number | null
}

export interface AiChatStatusResponse {
  provider: string
  label: string
  kind: string
  is_custom: boolean
  sharing_mode: string
  can_manage: boolean
  available: boolean
  requires_auth: boolean
  configured: boolean
  supports_stream: boolean
  supports_vision: boolean
  requires_api_key: boolean
  base_url: string
  default_model: string
  models: string[]
  error?: string | null
}

export interface AiChatProviderSummary {
  id: string
  label: string
  kind: string
  is_custom: boolean
  sharing_mode: string
  can_manage: boolean
  configured: boolean
  requires_api_key: boolean
  base_url: string
  default_model: string
  models: string[]
  supports_stream: boolean
  supports_vision: boolean
}

export interface AiChatProvidersResponse {
  default_provider: string
  items: AiChatProviderSummary[]
}

export interface AiChatStatusRequest {
  provider?: string | null
  base_url?: string | null
  api_key?: string | null
}

export interface AiChatSavedBaseUrlSummary {
  id: string
  label: string
  value: string
  is_active: boolean
  updated_at?: number | null
}

export interface AiChatSavedProviderConfig {
  provider: string
  base_url: string
  active_base_url_id?: string | null
  base_url_count: number
  base_urls: AiChatSavedBaseUrlSummary[]
  preferred_model: string
  preferred_models: string[]
  /** 有 Key 带模型清单时为真；此时 preferred_models 是各 Key 清单的并集 */
  has_key_models?: boolean
  has_api_key: boolean
  active_key_id?: string | null
  key_count: number
  keys: AiChatSavedApiKeySummary[]
  /** 已停用：Key 保留但任何调用都拒绝取用，须用户本人在 AI 配置页启用 */
  disabled?: boolean
  disabled_reason?: string
  updated_at?: number | null
}

export interface AiChatSavedConfigsResponse {
  signed_in: boolean
  items: AiChatSavedProviderConfig[]
}

export interface AiChatAppConfig {
  id: string
  group: string
  label: string
  description: string
  enabled: boolean
  provider: string
  task_models?: Record<string, string>
  model: string
  updated_at?: number | null
}

export interface AiChatAppConfigsResponse {
  signed_in: boolean
  items: AiChatAppConfig[]
}

export interface AiChatSaveAppConfigRequest {
  enabled: boolean
  provider: string
  task_models?: Record<string, string>
  model: string
}

export interface AiChatOllamaAccessKeySummary {
  id: string
  label: string
  masked_value: string
  created_at?: number | null
  updated_at?: number | null
  created_by_user_id?: number | null
}

export interface AiChatOllamaAccessKeysResponse {
  items: AiChatOllamaAccessKeySummary[]
}

export interface AiChatCreateOllamaAccessKeyRequest {
  label?: string | null
}

export interface AiChatOllamaAccessKeyDetail extends AiChatOllamaAccessKeySummary {
  plaintext_value: string
}

export interface AiChatCodexAccessKeySummary {
  id: string
  label: string
  masked_value: string
  created_at?: number | null
  updated_at?: number | null
  created_by_user_id?: number | null
}

export interface AiChatCodexAccessKeysResponse {
  items: AiChatCodexAccessKeySummary[]
}

export interface AiChatCreateCodexAccessKeyRequest {
  label?: string | null
}

export interface AiChatCodexAccessKeyDetail extends AiChatCodexAccessKeySummary {
  plaintext_value: string
}

export interface AiChatPromptCard {
  id: string
  title: string
  content: string
  updated_at?: number | null
}

export interface AiChatPromptCardsResponse {
  signed_in: boolean
  selected_id?: string | null
  items: AiChatPromptCard[]
}

export interface AiChatPromptCardsUpdateRequest {
  selected_id?: string | null
  items: AiChatPromptCard[]
}

export interface AiChatSessionImage {
  id: string
  name: string
  mime_type: string
  data_base64: string
}

export interface AiChatSessionMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  images: AiChatSessionImage[]
  target_model_option_ids: string[]
  provider_id: string
  model_option_id: string
  model: string
  display_model: string
  created_at?: string | null
  total_duration?: number | null
  error: boolean
}

export interface AiChatSessionItem {
  id: string
  title: string
  preview: string
  provider_id: string
  model: string
  selected_model_option_ids: string[]
  selected_assistant_message_id?: string | null
  draft: string
  messages: AiChatSessionMessage[]
  updated_at?: number | null
}

export interface AiChatSessionsResponse {
  signed_in: boolean
  active_session_id?: string | null
  items: AiChatSessionItem[]
}

export interface AiChatSessionsUpdateRequest {
  active_session_id?: string | null
  items: AiChatSessionItem[]
}

export interface AiChatSaveProviderConfigRequest {
  base_url?: string | null
  preferred_model?: string | null
  preferred_models?: string[] | null
  api_key?: string | null
  clear_api_key?: boolean
}

export interface AiChatSavedApiKeySummary {
  id: string
  label: string
  masked_value: string
  is_active: boolean
  /** Key 级模型清单；为空表示该 Key 可调来源全部模型 */
  models?: string[]
  updated_at?: number | null
}

export interface AiChatSavedApiKeyDetail extends AiChatSavedApiKeySummary {
  plaintext_value: string
}

export interface AiChatCreateCustomProviderRequest {
  label: string
  kind?: 'openai_compatible' | 'codex_cli' | null
  visibility?: 'private' | 'public' | null
  base_url: string
  default_model?: string | null
  models?: string[]
}

export interface AiChatStreamDeltaEvent {
  type: 'delta'
  delta: string
  model?: string | null
  created_at?: string | null
}

export interface AiChatStreamDoneEvent extends AiChatResponse {
  type: 'done'
}

export interface AiChatStreamErrorEvent {
  type: 'error'
  detail: string
}

export type AiChatStreamEvent =
  | AiChatStreamDeltaEvent
  | AiChatStreamDoneEvent
  | AiChatStreamErrorEvent

export async function fetchAiChatProviders(signal?: AbortSignal) {
  const response = await api.get<AiChatProvidersResponse>('/ai-chat/providers', { signal })
  return response.data
}

export async function fetchAiChatStatus(payload: AiChatStatusRequest, signal?: AbortSignal) {
  const response = await api.post<AiChatStatusResponse>('/ai-chat/status', payload, { signal })
  return response.data
}

export async function fetchAiChatSavedConfigs(signal?: AbortSignal) {
  const response = await api.get<AiChatSavedConfigsResponse>('/ai-chat/saved-configs', { signal })
  return response.data
}

export async function fetchAiChatAppConfigs(signal?: AbortSignal) {
  const response = await api.get<AiChatAppConfigsResponse>('/ai-chat/app-configs', { signal })
  return response.data
}

export async function saveAiChatAppConfig(appId: string, payload: AiChatSaveAppConfigRequest, signal?: AbortSignal) {
  const response = await api.put<AiChatAppConfig>(`/ai-chat/app-configs/${appId}`, payload, { signal })
  return response.data
}

export async function fetchAiChatOllamaAccessKeys() {
  const response = await api.get<AiChatOllamaAccessKeysResponse>('/ai-chat/ollama-access-keys')
  return response.data
}

export async function createAiChatOllamaAccessKey(payload: AiChatCreateOllamaAccessKeyRequest = {}) {
  const response = await api.post<AiChatOllamaAccessKeyDetail>('/ai-chat/ollama-access-keys', payload)
  return response.data
}

export async function revealAiChatOllamaAccessKey(keyId: string) {
  const response = await api.get<AiChatOllamaAccessKeyDetail>(`/ai-chat/ollama-access-keys/${keyId}`)
  return response.data
}

export async function deleteAiChatOllamaAccessKey(keyId: string) {
  await api.delete(`/ai-chat/ollama-access-keys/${keyId}`)
}

export async function fetchAiChatCodexAccessKeys() {
  const response = await api.get<AiChatCodexAccessKeysResponse>('/ai-chat/codex-access-keys')
  return response.data
}

export async function createAiChatCodexAccessKey(payload: AiChatCreateCodexAccessKeyRequest = {}) {
  const response = await api.post<AiChatCodexAccessKeyDetail>('/ai-chat/codex-access-keys', payload)
  return response.data
}

export async function revealAiChatCodexAccessKey(keyId: string) {
  const response = await api.get<AiChatCodexAccessKeyDetail>(`/ai-chat/codex-access-keys/${keyId}`)
  return response.data
}

export async function deleteAiChatCodexAccessKey(keyId: string) {
  await api.delete(`/ai-chat/codex-access-keys/${keyId}`)
}

export async function fetchAiChatPromptCards() {
  const response = await api.get<AiChatPromptCardsResponse>('/ai-chat/prompt-cards')
  return response.data
}

export async function saveAiChatPromptCards(payload: AiChatPromptCardsUpdateRequest) {
  const response = await api.put<AiChatPromptCardsResponse>('/ai-chat/prompt-cards', payload)
  return response.data
}

export async function fetchAiChatSessions(signal?: AbortSignal) {
  const response = await api.get<AiChatSessionsResponse>('/ai-chat/sessions', { signal })
  return response.data
}

export async function saveAiChatSessions(payload: AiChatSessionsUpdateRequest, signal?: AbortSignal) {
  const response = await api.put<AiChatSessionsResponse>('/ai-chat/sessions', payload, { signal })
  return response.data
}

export async function saveAiChatProviderConfig(
  providerId: string,
  payload: AiChatSaveProviderConfigRequest,
  signal?: AbortSignal,
) {
  const response = await api.put<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}`, payload, { signal })
  return response.data
}

export async function deleteAiChatProviderConfig(providerId: string) {
  await api.delete(`/ai-chat/saved-configs/${providerId}`)
}

export async function activateAiChatProviderBaseUrl(providerId: string, baseUrlId: string) {
  const response = await api.post<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/base-urls/${baseUrlId}/activate`)
  return response.data
}

export async function deleteAiChatProviderBaseUrl(providerId: string, baseUrlId: string) {
  const response = await api.delete<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/base-urls/${baseUrlId}`)
  return response.data
}

export async function updateAiChatProviderBaseUrl(providerId: string, baseUrlId: string, baseUrl: string) {
  const response = await api.patch<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/base-urls/${baseUrlId}`, {
    base_url: baseUrl,
  })
  return response.data
}

export async function revealAiChatProviderKey(providerId: string, keyId: string) {
  const response = await api.get<AiChatSavedApiKeyDetail>(`/ai-chat/saved-configs/${providerId}/keys/${keyId}`)
  return response.data
}

export async function setAiChatProviderDisabled(providerId: string, disabled: boolean) {
  const response = await api.put<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/disabled`, { disabled })
  return response.data
}

export async function activateAiChatProviderKey(providerId: string, keyId: string) {
  const response = await api.post<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/keys/${keyId}/activate`)
  return response.data
}

export async function deleteAiChatProviderKey(providerId: string, keyId: string) {
  const response = await api.delete<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/keys/${keyId}`)
  return response.data
}

export async function updateAiChatProviderKey(providerId: string, keyId: string, apiKey: string) {
  const response = await api.patch<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/keys/${keyId}`, {
    api_key: apiKey,
  })
  return response.data
}

export async function updateAiChatProviderKeyModels(providerId: string, keyId: string, models: string[]) {
  const response = await api.patch<AiChatSavedProviderConfig>(`/ai-chat/saved-configs/${providerId}/keys/${keyId}`, {
    models,
  })
  return response.data
}

export async function createAiChatCustomProvider(payload: AiChatCreateCustomProviderRequest) {
  const response = await api.post<AiChatProviderSummary>('/ai-chat/custom-providers', payload)
  return response.data
}

export async function deleteAiChatCustomProvider(providerId: string) {
  await api.delete(`/ai-chat/custom-providers/${providerId}`)
}

export interface AiChatHiddenProvidersResponse {
  items: string[]
}

export async function fetchAiChatHiddenProviders() {
  const response = await api.get<AiChatHiddenProvidersResponse>('/ai-chat/hidden-providers')
  return response.data
}

export async function hideAiChatProvider(providerId: string) {
  const response = await api.put<AiChatHiddenProvidersResponse>(`/ai-chat/hidden-providers/${encodeURIComponent(providerId)}`)
  return response.data
}

export interface AiChatProviderOrderPayload {
  /** 来源卡片顺序，即用户的渠道优先级；未列出的来源按默认顺序排在后面 */
  items: string[]
}

export async function fetchAiChatProviderOrder() {
  const response = await api.get<AiChatProviderOrderPayload>('/ai-chat/provider-order')
  return response.data
}

export async function saveAiChatProviderOrder(items: string[]) {
  const response = await api.put<AiChatProviderOrderPayload>('/ai-chat/provider-order', { items })
  return response.data
}

export interface AiChatModelChannelOrderPayload {
  /** 各模型的渠道优先级：键为聚合表归并键，值为来源 ID 顺序；未列出的渠道按卡片顺序排在后面 */
  items: Record<string, string[]>
}

export async function fetchAiChatModelChannelOrder() {
  const response = await api.get<AiChatModelChannelOrderPayload>('/ai-chat/model-channel-order')
  return response.data
}

export async function saveAiChatModelChannelOrder(items: Record<string, string[]>) {
  const response = await api.put<AiChatModelChannelOrderPayload>('/ai-chat/model-channel-order', { items })
  return response.data
}

export interface AiChatHiddenModelsPayload {
  /** 聚合表隐藏的模型归并键（小写、去厂家前缀、. _ - 统一为 -） */
  items: string[]
}

export async function fetchAiChatHiddenModels() {
  const response = await api.get<AiChatHiddenModelsPayload>('/ai-chat/hidden-models')
  return response.data
}

export async function saveAiChatHiddenModels(items: string[]) {
  const response = await api.put<AiChatHiddenModelsPayload>('/ai-chat/hidden-models', { items })
  return response.data
}

export async function showAiChatProvider(providerId: string) {
  const response = await api.delete<AiChatHiddenProvidersResponse>(`/ai-chat/hidden-providers/${encodeURIComponent(providerId)}`)
  return response.data
}

export async function sendAiChatMessage(payload: AiChatRequest, signal?: AbortSignal) {
  const response = await api.post<AiChatResponse>(
    '/ai-chat/chat',
    payload,
    {
      timeout: AI_CHAT_REQUEST_TIMEOUT_MS,
      signal,
    }
  )
  return response.data
}

export async function streamAiChatMessage(
  payload: AiChatRequest,
  onEvent: (event: AiChatStreamEvent) => void,
  signal?: AbortSignal,
) {
  const token = localStorage.getItem('token')
  const response = await fetch('/api/ai-chat/chat-stream', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok) {
    throw new Error(await readErrorResponse(response))
  }

  if (!response.body) {
    throw new Error('当前浏览器不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { value, done } = await reader.read()
    buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })

    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''

    for (const line of lines) {
      const trimmed = line.trim()
      if (!trimmed) {
        continue
      }

      const event = JSON.parse(trimmed) as AiChatStreamEvent & { type?: StreamEventType }
      onEvent(event)

      if (event.type === 'error') {
        throw new Error(event.detail || '流式请求失败')
      }
    }

    if (done) {
      break
    }
  }

  const tail = buffer.trim()
  if (!tail) {
    return
  }

  const event = JSON.parse(tail) as AiChatStreamEvent & { type?: StreamEventType }
  onEvent(event)
  if (event.type === 'error') {
    throw new Error(event.detail || '流式请求失败')
  }
}

async function readErrorResponse(response: Response) {
  const raw = await response.text()
  if (!raw) {
    return `请求失败 (${response.status})`
  }

  try {
    const payload = JSON.parse(raw) as { detail?: string; message?: string }
    return payload.detail || payload.message || `请求失败 (${response.status})`
  } catch {
    return raw || `请求失败 (${response.status})`
  }
}
