/** Lazy open of an object-stored graph: the canvas waits for the first collaboration
 * snapshot; a timeout or a refused/failed connection falls back to a full content read,
 * so the canvas is never left blank. */
export const LAZY_SNAPSHOT_MS = 8000

export async function lazyOpen(snapshot: Promise<unknown>, timeoutMs: number, loadFull: () => Promise<void>): Promise<'snapshot' | 'fallback'> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const outcome = await Promise.race([
    snapshot.then(() => 'snapshot' as const, () => 'fallback' as const),
    new Promise<'fallback'>(resolve => { timer = setTimeout(() => resolve('fallback'), timeoutMs) }),
  ])
  clearTimeout(timer)
  if (outcome === 'fallback') await loadFull()
  return outcome
}
