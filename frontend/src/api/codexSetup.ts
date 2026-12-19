import type { CodexQuotaWindow, CodexQuotaGroup, CodexQuotaPoint, CodexQuotaPeriod, CodexQuotaWindowHistory, CodexQuotaResponse, OpenCodeUsageWindow, DeepSeekBalanceItem, BalancePoint, BalanceWindow, DeepSeekBalanceResponse, OpenCodeUsageResponse, OpenCodeUsageAccount, OpenCodeUsageAccountsResponse, HahaModelWeekPeriod, HahaModelWeek, HahaModelWeeklyWindow, HahaModelDay, HahaModelUsageResponse, OpenAiApiCredits } from '@/lib/lingnet/quota/types'
export type { CodexQuotaWindow, CodexQuotaGroup, CodexQuotaPoint, CodexQuotaPeriod, CodexQuotaWindowHistory, CodexQuotaResponse, OpenCodeUsageWindow, DeepSeekBalanceItem, BalancePoint, BalanceWindow, DeepSeekBalanceResponse, OpenCodeUsageResponse, OpenCodeUsageAccount, OpenCodeUsageAccountsResponse, HahaModelWeekPeriod, HahaModelWeek, HahaModelWeeklyWindow, HahaModelDay, HahaModelUsageResponse, OpenAiApiCredits } from '@/lib/lingnet/quota/types'
import api from './index'
import { isAxiosError } from 'axios'

export interface CodexProviderModel {
  id: string
  label: string
}

export interface CodexProviderInfo {
  id: string
  label: string
  default_model?: string
  models: CodexProviderModel[]
}

export interface CodexSetupStatus {
  provider: string
  model: string
  model_provider: string
  codex_home: string
  config_path: string
  config_exists: boolean
  models_json_exists: boolean
  backup_exists: boolean
  deepseek_configured: boolean
  deepseek_api_key_present: boolean
  deepseek_key_available: boolean
  opencode_proxy_running: boolean
  opencode_proxy_url: string
  providers: CodexProviderInfo[]
}

export interface CodexSetupSwitchResult {
  ok: boolean
  provider: string
  model: string
  changed: boolean
  message: string
  output: string
  notice: string
  status: CodexSetupStatus
}

const CODEX_SETUP_SWITCH_TIMEOUT_MS = 5 * 60 * 1000

export async function fetchOpenAiApiCredits(refresh = false, signal?: AbortSignal): Promise<OpenAiApiCredits> {
  const path = '/codex-setup/openai-api-credits'
  return refresh
    ? (await api.post<OpenAiApiCredits>(`${path}/refresh`, {}, { timeout: 90_000, signal })).data
    : readSetup<OpenAiApiCredits>(path, undefined, signal)
}
const CODEX_QUOTA_TIMEOUT_MS = 60 * 1000

export interface QuotaRevisions {
  codex: string
  openai: string
  origin: string
  opencode: string
  deepseek: string
  hahamodel: string
}

export async function fetchQuotaRevisions(signal?: AbortSignal): Promise<QuotaRevisions> {
  const response = await api.get<QuotaRevisions>('/codex-setup/quota/revisions', { timeout: 15_000, signal })
  return response.data
}

export interface OriginCoderBalance {
  text?: string
  observed_at?: number
  error?: string
  weekly_allowance?: number
  total_budget?: number
  weekly_window?: (BalanceWindow & { previous_points?: BalancePoint[] }) | null
}

export async function fetchOriginCoderBalance(refresh = false, signal?: AbortSignal) {
  const path = '/codex-setup/origincoder-balance'
  return refresh
    ? (await api.post<OriginCoderBalance>(`${path}/refresh`, {}, { timeout: CODEX_QUOTA_TIMEOUT_MS, signal })).data
    : readSetup<OriginCoderBalance>(path, undefined, signal)
}

export interface QuotaCardLayout {
  order: string[]
  hidden: string[]
}

export async function fetchQuotaCardLayout(signal?: AbortSignal): Promise<QuotaCardLayout> {
  const response = await api.get<QuotaCardLayout>('/codex-setup/quota-card-order', { timeout: 15_000, signal })
  return response.data
}

export async function saveQuotaCardLayout(layout: QuotaCardLayout, signal?: AbortSignal): Promise<QuotaCardLayout> {
  const response = await api.put<QuotaCardLayout>('/codex-setup/quota-card-order', layout,
    { timeout: 15_000, signal })
  return response.data
}

function waitForSetupRetry(delay: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal?.throwIfAborted()
    function cancel() {
      clearTimeout(timer)
      reject(signal?.reason)
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', cancel)
      resolve()
    }, delay)
    signal?.addEventListener('abort', cancel, { once: true })
  })
}

// The local backend briefly goes offline during a supervised reload. Retry only
// reads so opening this page during that gap recovers without repeating writes.
async function readSetup<T>(path: string, timeout?: number, signal?: AbortSignal) {
  const delays = [1000, 3000, 8000, 15000]
  for (let attempt = 0; ; attempt++) {
    try {
      const response = await api.get<T>(path, { timeout, signal })
      return response.data
    } catch (error) {
      const transient = isAxiosError(error) && (
        [502, 503, 504].includes(error.response?.status ?? 0)
        || (!error.response && ['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].includes(error.code ?? ''))
      )
      if (!transient || attempt >= delays.length) throw error
      await waitForSetupRetry(delays[attempt], signal)
    }
  }
}

export async function fetchCodexSetupStatus(signal?: AbortSignal) {
  return readSetup<CodexSetupStatus>('/codex-setup/status', undefined, signal)
}

function quotaReadPath(path: string, compact: boolean) {
  return compact ? `${path}?compact=true` : path
}

export async function fetchCodexQuota(signal?: AbortSignal, compact = false) {
  return readSetup<CodexQuotaResponse>(quotaReadPath('/codex-setup/quota', compact), CODEX_QUOTA_TIMEOUT_MS, signal)
}

export async function fetchOpenCodeUsage(signal?: AbortSignal, compact = false) {
  return readSetup<OpenCodeUsageResponse>(quotaReadPath('/codex-setup/opencode-usage', compact), CODEX_QUOTA_TIMEOUT_MS, signal)
}

export async function fetchOpenCodeUsageAccounts(signal?: AbortSignal, compact = false) {
  return readSetup<OpenCodeUsageAccountsResponse>(
    quotaReadPath('/codex-setup/opencode-usage/accounts', compact), CODEX_QUOTA_TIMEOUT_MS, signal)
}

export async function fetchDeepSeekBalance(signal?: AbortSignal) {
  return readSetup<DeepSeekBalanceResponse>('/codex-setup/deepseek-balance', CODEX_QUOTA_TIMEOUT_MS, signal)
}

export async function refreshDeepSeekBalance(signal?: AbortSignal) {
  const response = await api.post<DeepSeekBalanceResponse>(
    '/codex-setup/deepseek-balance/refresh',
    {},
    { timeout: CODEX_QUOTA_TIMEOUT_MS, signal },
  )
  return response.data
}

export async function refreshOpenCodeUsage(signal?: AbortSignal) {
  const response = await api.post<OpenCodeUsageResponse>(
    '/codex-setup/opencode-usage/refresh',
    {},
    { timeout: CODEX_QUOTA_TIMEOUT_MS, signal },
  )
  return response.data
}

export async function refreshOpenCodeUsageAccounts(signal?: AbortSignal) {
  const response = await api.post<OpenCodeUsageAccountsResponse>(
    '/codex-setup/opencode-usage/accounts/refresh',
    {},
    { timeout: CODEX_QUOTA_TIMEOUT_MS, signal },
  )
  return response.data
}

export async function fetchHahaModelUsage(signal?: AbortSignal, compact = false) {
  return readSetup<HahaModelUsageResponse>(
    quotaReadPath('/codex-setup/hahamodel-usage', compact), CODEX_QUOTA_TIMEOUT_MS, signal)
}

export async function refreshHahaModelUsage() {
  const response = await api.post<HahaModelUsageResponse>(
    '/codex-setup/hahamodel-usage/refresh',
    {},
    { timeout: CODEX_QUOTA_TIMEOUT_MS },
  )
  return response.data
}

export async function refreshCodexQuota(signal?: AbortSignal) {
  const response = await api.post<CodexQuotaResponse>(
    '/codex-setup/quota/refresh',
    {},
    { timeout: CODEX_QUOTA_TIMEOUT_MS, signal },
  )
  return response.data
}

export async function switchCodexSetup(provider: string, model?: string, apiKey?: string, signal?: AbortSignal) {
  const response = await api.post<CodexSetupSwitchResult>(
    '/codex-setup/switch',
    { provider, model: model ?? null, api_key: apiKey ?? null },
    { timeout: CODEX_SETUP_SWITCH_TIMEOUT_MS, signal },
  )
  return response.data
}
