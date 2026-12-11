/** Valid Lingnet hashes that can be used as a one-shot deep-link entry. */
export function lingnetRouteFromHash(hash: unknown) {
  if (typeof hash !== 'string' || hash.length > 1024) return
  if (/^#dialogues\/[a-zA-Z0-9][\w.-]{0,99}$/.test(hash) ||
      hash === '#sessions' || hash.startsWith('#sessions/') ||
      hash === '#collection' || hash.startsWith('#collection/') ||
      hash === '#node' || hash.startsWith('#node/')) return hash
}

/** The host address is feature-level; a consumed deep-link hash must not stay in the address bar. */
export function lingnetCanonicalLocation(fullPath: string) {
  const hash = fullPath.indexOf('#')
  return hash < 0 ? fullPath : fullPath.slice(0, hash)
}
