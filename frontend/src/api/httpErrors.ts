import axios from 'axios'
import api from '@/api'
export const http = api
export function readStoredToken(): string { return localStorage.getItem('token') || '' }
export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) return detail.map(item => (item as { msg?: string }).msg || String(item)).join('；')
    const status = error.response?.status
    if (status === 429) return '请求过于频繁，请稍等一分钟再试'
    if (status === 502 || status === 503 || status === 504) return '服务暂时不可用，请稍后重试'
    if (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') return error.message || '请求超时，请检查网络后重试'
    if (!error.response) return '网络连接失败，请检查网络或代理设置后重试'
    return `HTTP ${status}`
  }
  return error instanceof Error ? error.message : String(error)
}
