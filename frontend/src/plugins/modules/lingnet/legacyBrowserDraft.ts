const composerKey = (ai: string, id: string, kind: 'draft' | 'draft-files') => `lingnet:chat:${ai}:${kind}:${id}`
type LegacyFile = { path: string; name: string; size: number; media_type: string }

export function legacyComposerDraft(ai: string, id: string) {
  const text = localStorage.getItem(composerKey(ai, id, 'draft')) ?? ''
  const files: unknown = JSON.parse(localStorage.getItem(composerKey(ai, id, 'draft-files')) ?? '[]')
  if (!Array.isArray(files) || files.some(file => !file || typeof file.path !== 'string' || !file.path ||
      typeof file.name !== 'string' || !file.name || !Number.isSafeInteger(file.size) || file.size < 0 ||
      typeof file.media_type !== 'string')) throw new Error('无法读取原草稿附件记录')
  return { text, files: files as LegacyFile[] }
}

export function hasLegacySessionDraft(ai: string, id: string) {
  try {
    const text = localStorage.getItem(composerKey(ai, id, 'draft'))
    const files = localStorage.getItem(composerKey(ai, id, 'draft-files'))
    return !!text?.trim() || !!files && files !== '[]'
  } catch { return false }
}

export function readLegacySessionDraft(ai: string, id: string, source = id) {
  const { text, files } = legacyComposerDraft(ai, source)
  if (!text.trim() && !files.length) throw new Error('原草稿没有可接续的内容')
  return { existing: true as const, ai, id, text, files }
}

type DraftTransfer = { session: string; verifiedFollowUp?: string; restored?: string }
const draftAddressKey = (owner: string) => `lingnet:handoff-drafts:${owner}`
const draftAddress = (ai: string, draft: string) => `${ai}/${draft}`

function draftTransfers(owner: string): Record<string, DraftTransfer | string> {
  try {
    const data: unknown = JSON.parse(localStorage.getItem(draftAddressKey(owner)) ?? '{}')
    if (data && typeof data === 'object' && !Array.isArray(data)) return data as Record<string, DraftTransfer | string>
  } catch { /* Old aliases can be rebuilt from the delivery receipts. */ }
  return {}
}

function draftTransfer(value?: DraftTransfer | string): DraftTransfer | undefined {
  const entry = typeof value === 'string' ? { session: value } : value
  if (typeof entry?.session === 'string' && /^[\w-]{1,100}$/.test(entry.session)) return entry
}

export function transferredDraft(owner: string, ai: string, draft: string) {
  return draftTransfer(draftTransfers(owner)[draftAddress(ai, draft)])?.session
}

export function rememberTransferredDraft(owner: string, ai: string, draft: string, session: string, opening: boolean,
  evidence?: { fingerprint: string; distinct: boolean }) {
  const entries = draftTransfers(owner)
  const key = draftAddress(ai, draft)
  const previous = draftTransfer(entries[key])
  const same = previous?.session === session ? previous : undefined
  const verifiedFollowUp = evidence?.distinct && (opening || same?.verifiedFollowUp === evidence.fingerprint)
    ? evidence.fingerprint : undefined
  delete entries[key]
  localStorage.setItem(draftAddressKey(owner), JSON.stringify(Object.fromEntries([
    ...Object.entries(entries).slice(-255),
    [key, { session, verifiedFollowUp, restored: same?.restored }],
  ])))
}

export async function legacyDraftFingerprint({ text, files }: ReturnType<typeof legacyComposerDraft>) {
  const data = new TextEncoder().encode(JSON.stringify([text, files.map(file => [file.path, file.name, file.size, file.media_type])]))
  const digest = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
}

export async function findLegacyFollowUp(owner: string, ai: string, target: { draft?: string; session?: string }) {
  const candidates = draftTransfers(owner)
  const keys = target.draft ? [draftAddress(ai, target.draft)] : Object.keys(candidates).reverse()
  for (const key of keys) {
    if (!key.startsWith(ai + '/')) continue
    const transfer = draftTransfer(candidates[key])
    if (!transfer || (target.session && transfer.session !== target.session)) continue
    const draft = key.slice(ai.length + 1)
    if (!/^[\w-]{1,100}$/.test(draft) || !hasLegacySessionDraft(ai, 'new/' + draft)) continue
    let fingerprint: string | undefined
    try { fingerprint = await legacyDraftFingerprint(legacyComposerDraft(ai, 'new/' + draft)) } catch { /* Keep the source available for manual recovery. */ }
    if (fingerprint && transfer.restored === fingerprint) continue
    return { ai, draft, session: transfer.session, fingerprint, automatic: !!fingerprint && fingerprint === transfer.verifiedFollowUp }
  }
}

export function markLegacyFollowUpRestored(owner: string, ai: string, draft: string, session: string, fingerprint: string) {
  const entries = draftTransfers(owner)
  const key = draftAddress(ai, draft)
  const saved = draftTransfer(entries[key])
  if (saved?.session !== session) return
  entries[key] = { ...saved, restored: fingerprint }
  localStorage.setItem(draftAddressKey(owner), JSON.stringify(entries))
}
