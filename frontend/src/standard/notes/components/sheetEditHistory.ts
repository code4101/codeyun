type NativeHistory = {
  clear?: () => void
  isUndoAvailable?: () => boolean
  isRedoAvailable?: () => boolean
  undo?: () => void
  redo?: () => void
}

type Entry<Snapshot> = { snapshot: Snapshot; key: string }

/** Sheet snapshots take precedence over the grid's history until the snapshots run out. */
export function createSheetEditHistory<Snapshot>({
  limit, capture, restore, getNativeHistory,
}: {
  limit: number
  capture: () => Snapshot
  restore: (snapshot: Snapshot) => void
  getNativeHistory: () => NativeHistory | null
}) {
  const undo: Entry<Snapshot>[] = []
  const redo: Entry<Snapshot>[] = []
  const clearNative = () => getNativeHistory()?.clear?.()
  const snapshotKey = (snapshot: Snapshot) => JSON.stringify(snapshot)

  function captureEntry(): Entry<Snapshot> {
    const snapshot = capture()
    return { snapshot, key: snapshotKey(snapshot) }
  }

  function append(stack: Entry<Snapshot>[], entry: Entry<Snapshot>) {
    stack.push(entry)
    if (stack.length > limit) stack.shift()
  }

  function move(from: Entry<Snapshot>[], to: Entry<Snapshot>[]) {
    const entry = from[from.length - 1]
    if (!entry) return false
    const current = captureEntry()
    restore(entry.snapshot)
    from.pop()
    append(to, current)
    clearNative()
    return true
  }

  return {
    capture: captureEntry,
    reset() {
      undo.length = 0
      redo.length = 0
      clearNative()
    },
    push(entry: Entry<Snapshot>, skipCurrentCompare = false) {
      if (undo[undo.length - 1]?.key === entry.key) return
      if (!skipCurrentCompare && snapshotKey(capture()) === entry.key) return
      append(undo, entry)
      redo.length = 0
      clearNative()
    },
    undo() {
      if (move(undo, redo)) return true
      const native = getNativeHistory()
      if (!native?.isUndoAvailable?.() || !native.undo) return false
      native.undo()
      return true
    },
    redo() {
      if (move(redo, undo)) return true
      const native = getNativeHistory()
      if (!native?.isRedoAvailable?.() || !native.redo) return false
      native.redo()
      return true
    },
  }
}
