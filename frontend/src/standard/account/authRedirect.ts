/** Normalize once before handing the path to either router or Location. */
export function authRedirectPath(redirect: unknown, origin: string) {
  if (typeof redirect !== 'string' || !/^\/(?![\\/])/.test(redirect)) return '/'
  try {
    const target = new URL(redirect, origin)
    if (target.origin === origin && !target.pathname.startsWith('//')) {
      return target.pathname + target.search + target.hash
    }
  } catch {
    // Malformed redirects lead to the home page.
  }
  return '/'
}
