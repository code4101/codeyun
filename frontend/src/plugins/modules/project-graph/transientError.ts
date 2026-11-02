/** A failure an identical later retry can cure: the gateway's 502/503/504 while the
 * backend restarts, or a dropped connection. Everything else (4xx, conflicts) is final. */
export const transientError = (message: string) => Object.assign(new Error(message), { transient: true as const })
export function isTransientError(error: unknown): boolean {
  const value = error as { transient?: boolean; isAxiosError?: boolean; response?: { status?: number } } | null
  if (!value) return false
  if (value.transient === true || error instanceof TypeError) return true
  if (value.isAxiosError) return !value.response || [502, 503, 504].includes(value.response.status ?? 0)
  return false
}
