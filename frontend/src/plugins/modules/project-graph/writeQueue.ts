/** Run writes one at a time. Each task reads the latest revision/base when it
 * starts, so a queued save never reuses the revision an earlier save consumed.
 * A failed write does not block later ones; its error goes to its own caller. */
export function createWriteQueue() {
  let tail: Promise<unknown> = Promise.resolve()
  return <T>(task: () => Promise<T>): Promise<T> => {
    const run = tail.then(task)
    tail = run.catch(() => {})
    return run
  }
}
