import { isAxiosError } from 'axios'

export function accountError(error: unknown, fallback: string) {
  if (!isAxiosError(error)) return fallback
  const detail = error.response?.data?.detail
  if (typeof detail === 'string') return detail || fallback
  if (!Array.isArray(detail)) return fallback
  return detail.map(item => item?.msg).filter(message => typeof message === 'string').join('；') || fallback
}
