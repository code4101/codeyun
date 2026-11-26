import { computed as derive, signal } from 'alien-signals'

type Value<T> = { value: T }
type Source<T> = Readonly<Value<T>> | (() => T)
type Sources<T extends readonly unknown[]> = { [K in keyof T]: Source<T[K]> }
type WatchCallback<T> = (value: T, previous: T, onCleanup: (callback: () => void) => void) => void | Promise<void>
type WatchOptions = { phase?: 'afterRender'; immediate?: boolean }

function reportWatchError(error: unknown) {
  queueMicrotask(() => { throw error })
}

/** The workspace owns its own queue. Render callbacks commit DOM refs before after-render work. */
export function createWorkspaceState() {
  const beforeRender = new Set<() => void>()
  const afterRender = new Set<() => void>()
  const subscriptions = new Set<() => void>()
  let disposed = false
  let changed = false
  let pending: Promise<void> | undefined

  function flush() {
    let passes = 0
    try {
      while (changed && !disposed) {
        do {
          if (++passes > 100) throw new Error('工作区状态更新未能收敛')
          changed = false
          for (const run of [...beforeRender]) run()
        } while (changed && !disposed)
        for (const run of [...afterRender]) run()
      }
    } finally {
      pending = undefined
    }
  }

  function cell<T>(initial: T): Value<T> {
    let current = initial
    const read = signal(initial)
    return {
      get value() { return read() },
      set value(next: T) {
        if (Object.is(next, current)) return
        current = next
        read(next)
        if (!disposed) {
          changed = true
          pending ??= Promise.resolve().then(flush)
        }
      },
    }
  }

  function computed<T>(read: () => T): Readonly<Value<T>> {
    const value = derive(read)
    return { get value() { return value() } }
  }

  function record<T extends object>(initial: T): T {
    const record = {} as T
    for (const key of Object.keys(initial) as Array<keyof T>) {
      const field = cell(initial[key])
      Object.defineProperty(record, key, {
        enumerable: true,
        get: () => field.value,
        set: (value: T[typeof key]) => { field.value = value },
      })
    }
    return record
  }

  function read<T>(source: Source<T>): T { return typeof source === 'function' ? source() : source.value }

  function watch<T extends readonly unknown[]>(source: readonly [...Sources<T>], change: WatchCallback<T>, options?: WatchOptions): () => void
  function watch<T>(source: Source<T>, change: WatchCallback<T>, options?: WatchOptions): () => void
  function watch<T>(source: Source<T> | readonly Source<unknown>[], change: WatchCallback<T>, options: WatchOptions = {}) {
    if (disposed) return () => {}
    const list = Array.isArray(source)
    const sample = derive(() => (list ? source.map(read) : read(source as Source<T>)) as T)
    const queue = options.phase === 'afterRender' ? afterRender : beforeRender
    let previous = sample()
    let cleanup: (() => void) | undefined
    let active = true
    const runCleanup = () => { const current = cleanup; cleanup = undefined; current?.() }
    function notify(next: T, old: T) {
      try { void change(next, old, callback => { cleanup = callback })?.catch(reportWatchError) }
      catch (error) { reportWatchError(error) }
    }
    function run() {
      if (!active) return
      const next = sample()
      const equal = list
        ? (next as readonly unknown[]).every((value, index) => Object.is(value, (previous as readonly unknown[])[index]))
        : Object.is(next, previous)
      if (equal) return
      const old = previous
      previous = next
      runCleanup()
      notify(next, old)
    }
    function stop() {
      active = false
      queue.delete(run)
      subscriptions.delete(stop)
      runCleanup()
    }
    queue.add(run)
    subscriptions.add(stop)
    if (options.immediate) notify(previous, previous)
    return stop
  }

  function afterUpdate(): Promise<void>
  function afterUpdate<T>(callback: () => T): Promise<Awaited<T>>
  function afterUpdate<T>(callback?: () => T) {
    const settled = pending ?? Promise.resolve()
    return callback ? settled.then(callback) : settled
  }

  function dispose() {
    disposed = true
    for (const stop of [...subscriptions]) stop()
  }

  return { cell, computed, record, watch, afterUpdate, dispose }
}
