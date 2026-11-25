import api from '@/api'

export type NoteDocResourceRole = 'none' | 'deny' | 'viewer' | 'editor' | 'manager'
export type NoteDocAccessSubjectType = 'anonymous' | 'authenticated' | 'user'
export type AccessCapability = 'view' | 'download' | 'edit' | 'manage'

export interface NoteDocAccessCapabilities {
  can_read: boolean
  can_edit_content: boolean
  can_manage_access: boolean
}

export interface NoteDocResourceAccess {
  role: NoteDocResourceRole
  capabilities: NoteDocAccessCapabilities
}

export interface NoteDocResourceAccessGrantItem {
  subject_type: NoteDocAccessSubjectType
  subject_key: string
  subject_user_id?: number | null
  username: string
  nickname: string
  role: Exclude<NoteDocResourceRole, 'none'>
  /** The server derives functions from role for legacy grants. */
  capabilities?: AccessCapability[]
}

/** Send role or explicit capabilities. The server stores both. */
export interface NoteDocResourceAccessGrantUpdate {
  subject_type: NoteDocAccessSubjectType
  username?: string
  subject_user_id?: number | null
  role?: NoteDocResourceRole
  capabilities?: AccessCapability[]
}

export interface NoteDocInheritedGrantItem extends Omit<NoteDocResourceAccessGrantItem, 'role'> {
  role: 'viewer' | 'editor'
  graphs: { id: string; title: string }[]
}

export interface NoteDocResourceAccessResponse {
  resource_type: 'note'
  resource_id: number
  public_id: number
  access: NoteDocResourceAccess
  grants: NoteDocResourceAccessGrantItem[]
  /** Every own grant takes priority over the inherited grant for that subject. */
  inherited_grants?: NoteDocInheritedGrantItem[]
}

function normalizeId(value: unknown) {
  const parsed = typeof value === 'number' || (typeof value === 'string' && value.trim()) ? Number(value) : NaN
  return Number.isFinite(parsed) ? Math.trunc(parsed) : 0
}

function normalizeAccess(data: NoteDocResourceAccessResponse): NoteDocResourceAccessResponse {
  return { ...data, resource_id: normalizeId(data.resource_id), public_id: normalizeId(data.public_id) }
}

function endpoint(noteRef: string) { return `/note-docs/${encodeURIComponent(noteRef)}/access` }

export async function fetchNoteDocAccess(noteRef: string, signal?: AbortSignal) {
  const { data } = await api.get<NoteDocResourceAccessResponse>(endpoint(noteRef), { signal })
  return normalizeAccess(data)
}

export async function updateNoteDocAccess(noteRef: string, grants: NoteDocResourceAccessGrantUpdate[]) {
  const { data } = await api.put<NoteDocResourceAccessResponse>(endpoint(noteRef), { grants })
  return normalizeAccess(data)
}
