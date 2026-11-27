export const directoryPathKey = (path: string) => /^[a-z]:/i.test(path)
  ? path.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()
  : path.replace(/\/+$/, '')

export function uniqueDirectories(paths: string[]) {
  return [...new Map(paths.filter(Boolean).map(path => [directoryPathKey(path), path])).values()]
}

export function directoryHistoryKey(viewerId?: string) {
  return viewerId && `lingnet:directories:v2:recent:${encodeURIComponent(viewerId)}`
}

export function recentPaths(key?: string): string[] {
  if (!key) return []
  try {
    const rows: unknown = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(rows) ? rows.filter((path): path is string => typeof path === 'string').slice(0, 10) : []
  } catch { return [] }
}
