/** Bounded page resources shared by remounted readers. Cancellation belongs to
 * each subscriber: resizing one page must not cancel another reader's request.
 * Revisions and account identity are supplied by the API boundary.
 */
export function createPdfResourceCache<T>(limit = 32, ttl = 15 * 60 * 1000) {
  const saved = new Map<string, { value: T; expires: number }>()
  const pending = new Map<string, Promise<T>>()
  return (key: string, load: () => Promise<T>, signal?: AbortSignal): Promise<T> => {
    if (signal?.aborted) return Promise.reject(new DOMException('Aborted', 'AbortError'))
    const cached = saved.get(key)
    let request: Promise<T>
    if (cached && cached.expires > Date.now()) {
      saved.delete(key); saved.set(key, cached)
      request = Promise.resolve(cached.value)
    } else {
      saved.delete(key)
      request = pending.get(key)!
      if (!request) {
        request = load().then(value => {
          saved.set(key, { value, expires: Date.now() + ttl })
          while (saved.size > limit) saved.delete(saved.keys().next().value!)
          return value
        }).finally(() => pending.delete(key))
        pending.set(key, request)
      }
    }
    if (!signal) return request
    return new Promise<T>((resolve, reject) => {
      const abort = () => reject(new DOMException('Aborted', 'AbortError'))
      signal.addEventListener('abort', abort, { once: true })
      request.then(value => { if (!signal.aborted) resolve(value) }, reject)
        .finally(() => signal.removeEventListener('abort', abort))
    })
  }
}
