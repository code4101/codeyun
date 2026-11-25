/** The session subject is available before the profile request completes. */
export function sessionUserId(token: string | null | undefined): number | null {
  try {
    const { sub, scope } = JSON.parse(atob((token?.split('.')[1] ?? '').replace(/-/g, '+').replace(/_/g, '/')))
    const id = Number(sub)
    return scope === 'user-session' && Number.isInteger(id) && id > 0 ? id : null
  } catch { return null }
}
