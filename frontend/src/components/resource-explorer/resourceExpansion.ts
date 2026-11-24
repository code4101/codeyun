type ExpansionStorage = Pick<Storage, 'getItem' | 'setItem'>

export function loadResourceExpansion(key: string, storage?: ExpansionStorage) {
  const choices = new Map<string, boolean>()
  try {
    const data = JSON.parse((storage ?? globalThis.localStorage).getItem(key) ?? '[]')
    if (Array.isArray(data)) {
      for (const entry of data) {
        if (Array.isArray(entry) && typeof entry[0] === 'string' && typeof entry[1] === 'boolean') choices.set(entry[0], entry[1])
      }
    }
  } catch {}
  return choices
}

export function saveResourceExpansion(key: string, choices: ReadonlyMap<string, boolean>, storage?: ExpansionStorage) {
  try { (storage ?? globalThis.localStorage).setItem(key, JSON.stringify([...choices])) } catch {}
}

export function isResourceExpanded(
  id: string,
  choices: ReadonlyMap<string, boolean>,
  revealed: ReadonlySet<string>,
  temporary: ReadonlySet<string>,
  searchChoices?: ReadonlyMap<string, boolean>,
) {
  if (searchChoices) return searchChoices.get(id) ?? true
  return temporary.has(id) || (choices.get(id) ?? revealed.has(id))
}
