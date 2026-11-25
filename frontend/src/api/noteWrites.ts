import api from '@/api'
import { emptyPlateContent, type NoteBodyFormat } from '@/components/rich-text/plateDocument'
import type { NoteTypeAssignment } from '@/features/notes/nodeConfig'
import {
  deriveLegacySemanticsFromTaxonomy, deriveNoteTaxonomyFromLegacy,
  NOTE_CATEGORY_DEFAULT, NOTE_FORM_DEFAULT, NOTE_SCENE_DEFAULT,
} from '@/features/notes/noteSemantics'
import { normalizeInteger, normalizeNote, type NoteRef } from './noteModel'

export interface NoteCreateDraft {
  title: string
  content: string
  weight: number
  startAt?: number
  nodeType: string | null
  customFields: unknown[]
  privateLevel: number
  color: string | null
  weightMode: string | null
  noteKind: string | null
  noteTypes: NoteTypeAssignment[]
  noteCategories: NoteTypeAssignment[]
  primaryCategory: string | null
  noteForm: string | null
  noteScene: string | null
  completionProgressExpr: string | null
  format: NoteBodyFormat
}

export async function requestCreateNote(draft: NoteCreateDraft, signal?: AbortSignal) {
  const { nodeType, noteKind, noteTypes, noteCategories, primaryCategory, noteForm, noteScene } = draft
  const taxonomy = noteCategories.length > 0 || primaryCategory !== NOTE_CATEGORY_DEFAULT
    || noteForm !== NOTE_FORM_DEFAULT || noteScene !== (noteKind ?? NOTE_SCENE_DEFAULT)
    ? deriveLegacySemanticsFromTaxonomy(
      noteCategories, primaryCategory ?? (noteCategories.length ? NOTE_CATEGORY_DEFAULT : null),
      noteForm ?? NOTE_FORM_DEFAULT, noteScene ?? noteKind ?? NOTE_SCENE_DEFAULT,
    )
    : {
      ...deriveNoteTaxonomyFromLegacy(noteTypes, nodeType ?? 'note', noteKind ?? NOTE_SCENE_DEFAULT),
      note_types: noteTypes, node_type: nodeType, note_kind: noteKind,
    }
  const response = await api.post('/notes/', {
    title: draft.title,
    content: draft.format === 'plate' && !draft.content ? emptyPlateContent() : draft.content,
    format_type: draft.format,
    weight: draft.weight,
    node_type: taxonomy.node_type ?? nodeType,
    note_types: taxonomy.note_types ?? noteTypes,
    note_categories: taxonomy.note_categories,
    primary_category: taxonomy.primary_category,
    note_form: taxonomy.note_form,
    note_kind: taxonomy.note_kind ?? noteKind,
    note_scene: taxonomy.note_scene,
    color: draft.color,
    weight_mode: draft.weightMode,
    custom_fields: draft.customFields,
    completion_progress_expr: draft.completionProgressExpr,
    private_level: normalizeInteger(draft.privateLevel, 0),
    start_at: draft.startAt === undefined ? undefined : draft.startAt / 1000,
  }, { signal })
  return normalizeNote(response.data)
}

export async function requestCreateNoteEdge(source: NoteRef, target: NoteRef, options?: {
  sourceHandle?: string
  targetHandle?: string
  signal?: AbortSignal
}) {
  const response = await api.post('/notes/edges/', {
    source_id: source, target_id: target,
    source_handle: options?.sourceHandle, target_handle: options?.targetHandle,
  }, { signal: options?.signal })
  return response.data
}
