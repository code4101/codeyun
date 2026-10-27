/** Graph → independent document reference, mirroring
 * backend/core/project_graph/document_refs.py. A node references a document iff
 * its details are exactly one `codeyun-document-ref` block with an `id`; the
 * body lives in /api/note-docs/{id} with its own version, history and access.
 * An imported reference whose document could not be restored is `unresolved`
 * (no `id`, only the foreign `originId`): it is never bound to a local document
 * and never treated as a legacy inline body. */
export const DOCUMENT_REF_TYPE = 'codeyun-document-ref'

export type NodeBodyState =
  | { kind: 'none' }
  | { kind: 'inline' }
  | { kind: 'linked'; documentId: string }
  | { kind: 'unresolved'; originId: string | null }

function referenceBlock(value: unknown): Record<string, unknown> | null {
  if (!Array.isArray(value) || value.length !== 1) return null
  const block = value[0] as Record<string, unknown> | null
  return block && block.type === DOCUMENT_REF_TYPE && block.resource === 'note' ? block : null
}

export function documentRefOf(value: unknown): string | null {
  const block = referenceBlock(value)
  if (!block || block.unresolved) return null
  const id = String(block.id ?? '')
  return /^[1-9]\d{0,17}$/.test(id) ? id : null
}

/** Node details referencing `documentId`, as `ref_details` writes them. */
export function referenceDetails(documentId: string): unknown[] {
  return [{ type: DOCUMENT_REF_TYPE, resource: 'note', id: documentId, children: [{ text: '' }] }]
}

export function nodeBodyState(value: unknown, hasInlineContent: boolean): NodeBodyState {
  const documentId = documentRefOf(value)
  if (documentId) return { kind: 'linked', documentId }
  const block = referenceBlock(value)
  // Any other reserved reference (unresolved or malformed) must be re-linked.
  if (block) return { kind: 'unresolved', originId: typeof block.originId === 'string' ? block.originId : null }
  return hasInlineContent ? { kind: 'inline' } : { kind: 'none' }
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
