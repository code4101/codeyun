/** Graph → independent document reference, mirroring
 * backend/core/project_graph/document_refs.py. A node references a document iff
 * its details are exactly one `codeyun-document-ref` block; the body itself lives
 * in /api/note-docs/{id} with its own version, history and access rules. */
export const DOCUMENT_REF_TYPE = 'codeyun-document-ref'

export function documentRefOf(value: unknown): string | null {
  if (!Array.isArray(value) || value.length !== 1) return null
  const block = value[0] as Record<string, unknown> | null
  if (!block || block.type !== DOCUMENT_REF_TYPE || block.resource !== 'note') return null
  const id = String(block.id ?? '')
  return /^[1-9]\d{0,17}$/.test(id) ? id : null
}

export interface NodeDocumentInfo {
  id: string
  available: boolean
  role: 'none' | 'deny' | 'viewer' | 'editor' | 'manager'
  title?: string
  version?: number
  capabilities?: { can_read: boolean; can_edit_content: boolean; can_manage_access: boolean }
}

export type NodeDocumentAction = 'create' | 'promote' | 'link' | 'detach'
