import { computed as derive, effect, setActiveSub, signal } from 'alien-signals'

type Value<T> = { value: T }
type Source<T> = Readonly<Value<T>> | (() => T)
type Sources<T extends readonly unknown[]> = { [K in keyof T]: Source<T[K]> }
type WatchCallback<T> = (value: T, previous: T, onCleanup: (callback: () => void) => void) => void | Promise<void>
type WatchOptions = { phase?: 'afterRender' | 'sync'; immediate?: boolean; deep?: boolean }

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
  const proxies = new WeakMap<object, object>()
  const originals = new WeakMap<object, object>()

  function requestFlush() {
    if (disposed) return
    changed = true
    pending ??= Promise.resolve().then(flush)
  }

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

  function cell<T>(initial: T): Value<T>
  function cell<T>(): Value<T | undefined>
  function cell<T>(initial?: T): Value<T | undefined> {
    let current = initial
    const read = signal(initial)
    return {
      get value() { return read() },
      set value(next: T | undefined) {
        if (Object.is(next, current)) return
        current = next
        read(next)
        requestFlush()
      },
    }
  }

  function isDataObject(value: unknown): value is Record<PropertyKey, unknown> {
    if (!value || typeof value !== 'object') return false
    if (Array.isArray(value)) return true
    const prototype = Object.getPrototypeOf(value)
    return prototype === Object.prototype || prototype === null
  }

  function unwrap<T>(value: T): T {
    return value && typeof value === 'object' ? (originals.get(value) as T | undefined) ?? value : value
  }

  // Proxy only serializable workspace data. DOM nodes, media and collection instances keep their identity.
  function observe<T>(value: T): T {
    if (!isDataObject(value) || originals.has(value) || Object.isFrozen(value)) return value
    const existing = proxies.get(value)
    if (existing) return existing as T
    const properties = new Map<PropertyKey, ReturnType<typeof revision>>()
    const keys = revision()
    function revision() {
      const version = signal(0)
      let current = 0
      return { read: version, bump: () => version(++current) }
    }
    function track(key: PropertyKey) {
      let property = properties.get(key)
      if (!property) properties.set(key, property = revision())
      property.read()
    }
    const proxy = new Proxy(value, {
      get(target, key, receiver) {
        track(key)
        const field = Reflect.get(target, key, receiver)
        const descriptor = Reflect.getOwnPropertyDescriptor(target, key)
        return descriptor?.configurable === false && 'writable' in descriptor && !descriptor.writable
          ? field : observe(field)
      },
      has(target, key) {
        track(key)
        return Reflect.has(target, key)
      },
      ownKeys(target) {
        keys.read()
        return Reflect.ownKeys(target)
      },
      set(target, key, input) {
        const field = unwrap(input)
        const before = Reflect.get(target, key)
        const present = Object.hasOwnProperty.call(target, key)
        const length = Array.isArray(target) ? target.length : undefined
        if (!Reflect.set(target, key, field)) return false
        if (!present || !Object.is(before, field)) {
          properties.get(key)?.bump()
          if (!present) keys.bump()
          if (length !== undefined && target.length !== length) {
            if (key !== 'length') properties.get('length')?.bump()
            if (Number(target.length) < length) {
              keys.bump()
              for (const [index, property] of properties) {
                if (typeof index === 'string' && /^(0|[1-9]\d*)$/.test(index) && Number(index) >= Number(target.length)) property.bump()
              }
            }
          }
          requestFlush()
        }
        return true
      },
      deleteProperty(target, key) {
        if (!Object.hasOwnProperty.call(target, key)) return true
        if (!Reflect.deleteProperty(target, key)) return false
        properties.get(key)?.bump()
        keys.bump()
        requestFlush()
        return true
      },
    })
    proxies.set(value, proxy)
    originals.set(proxy, value)
    return proxy
  }

  function deepCell<T>(initial: T): Value<T>
  function deepCell<T>(): Value<T | undefined>
  function deepCell<T>(initial?: T): Value<T | undefined> {
    const data = cell(observe(initial))
    return {
      get value() { return data.value },
      set value(next: T | undefined) { data.value = observe(next) },
    }
  }

  function computed<T>(read: () => T): Readonly<Value<T>> {
    const value = derive(read)
    return { get value() { return value() } }
  }

  function writable<T>({ get, set }: { get: () => T; set: (value: T) => void }): Value<T> {
    const derived = computed(get)
    return { get value() { return derived.value }, set value(value: T) { set(value) } }
  }

  function visit(value: unknown, seen: WeakSet<object>) {
    if (!isDataObject(value) || seen.has(value)) return
    seen.add(value)
    for (const key of Object.keys(value)) visit(value[key], seen)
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
    const sample = derive(() => {
      const value = (list ? source.map(read) : read(source as Source<T>)) as T
      if (options.deep) visit(value, new WeakSet())
      return { value }
    })
    const queue = options.phase === 'afterRender' ? afterRender : beforeRender
    let previous = sample()
    let cleanup: (() => void) | undefined
    let active = true
    let stopEffect: (() => void) | undefined
    const runCleanup = () => { const current = cleanup; cleanup = undefined; current?.() }
    function notify(next: T, old: T) {
      try { void change(next, old, callback => { cleanup = callback })?.catch(reportWatchError) }
      catch (error) { reportWatchError(error) }
    }
    function update(next: typeof previous) {
      if (!active) return
      const equal = next === previous || !options.deep && (list
        ? (next.value as readonly unknown[]).every((value, index) => Object.is(value, (previous.value as readonly unknown[])[index]))
        : Object.is(next.value, previous.value))
      if (equal) return
      const old = previous
      previous = next
      runCleanup()
      notify(next.value, old.value)
    }
    function run() { update(sample()) }
    function stop() {
      active = false
      queue.delete(run)
      stopEffect?.()
      subscriptions.delete(stop)
      runCleanup()
    }
    if (options.phase === 'sync') {
      stopEffect = effect(() => {
        const next = sample()
        const subscriber = setActiveSub()
        try { update(next) } finally { setActiveSub(subscriber) }
      })
    } else queue.add(run)
    subscriptions.add(stop)
    if (options.immediate) notify(previous.value, previous.value)
    return stop
  }

  function watchEffect(run: () => void) {
    if (disposed) return
    const sample = derive(run)
    afterRender.add(sample)
    subscriptions.add(() => afterRender.delete(sample))
    requestFlush()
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
    subscriptions.clear()
  }

  return { cell, deepCell, computed, writable, record, watch, watchEffect, afterUpdate, dispose }
}
