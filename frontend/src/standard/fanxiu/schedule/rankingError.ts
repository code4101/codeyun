import { isAxiosError } from 'axios'

export function rankingError(error: unknown, fallback: string) {
  const detail = isAxiosError<{ detail?: unknown }>(error) ? error.response?.data?.detail : null
  if (typeof detail === 'string' && detail) return detail
  return error instanceof Error && error.message ? error.message : fallback
}
