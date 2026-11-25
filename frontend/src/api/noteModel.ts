/** Note identity, body shape and API normalization shared by all frontend hosts. */

import type { NoteBodyFormat } from '@/components/rich-text/plateDocument'
import { createEffectiveNoteTypes, type NoteTypeAssignment } from '@/features/notes/nodeConfig'
import { deriveLegacySemanticsFromTaxonomy, deriveNoteTaxonomyFromLegacy, NOTE_CATEGORY_DEFAULT, NOTE_FORM_DEFAULT, NOTE_SCENE_DEFAULT } from '@/features/notes/noteSemantics'
import { evaluateCompletionProgressExpr, getCompletionProgressExprFromCustomFields } from '@/features/notes/noteProgress'
import type { NoteDocResourceAccess } from './noteDocAccess'

export type NoteId = number;
export type NoteRef = NoteId | string;
export type NoteKey = string;

export const noteKey = (id: NoteRef | null | undefined): NoteKey => String(id ?? '').trim();


export interface NoteNode {
  id: NoteId;
  numeric_id?: number | null;
  user_id?: number;
  title: string;
  content?: string;
  format_type?: NoteBodyFormat;
  version: number;
  weight: number;
  node_type?: string | null;
  note_types?: NoteTypeAssignment[];
  note_categories?: NoteTypeAssignment[];
  primary_category?: string | null;
  note_form?: string | null;
  note_kind?: string | null;
  note_scene?: string | null;
  color?: string | null;
  weight_mode?: string | null;
  private_level: number;
  custom_fields?: any[];
  completion_progress_expr?: string | null;
  completion_progress?: number | null;
  inherited_fields?: {
    direct?: any[];
    ancestors?: any[];
  };
  created_at: number;
  updated_at: number;
  start_at: number;
  deleted_at?: number | null;
  deleted_by_user_id?: number | null;
  history?: { ts: number; f: string; v: any }[];
  edge_count?: number;
  out_degree?: number;
  can_edit?: boolean;
  access?: NoteDocResourceAccess | null;
}

export const isFiniteNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const API_TIMESTAMP_MS_THRESHOLD = 1_000_000_000_000;

export const normalizeApiTimestamp = (value: unknown): number => {
  const numeric = typeof value === 'string' && value.trim() ? Number(value) : value;
  if (!isFiniteNumber(numeric)) return 0;
  return Math.abs(numeric) < API_TIMESTAMP_MS_THRESHOLD ? numeric * 1000 : numeric;
};

export const normalizeNullableApiTimestamp = (value: unknown): number | null => {
  if (value === null || value === undefined || value === '') return null;
  const normalized = normalizeApiTimestamp(value);
  return normalized || null;
};

export const normalizeInteger = (value: unknown, fallback: number = 0) => {
  if (typeof value === 'number' && Number.isFinite(value)) return Math.trunc(value);
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return Math.trunc(parsed);
  }
  return fallback;
};

export const normalizeNoteId = (value: unknown): NoteId => normalizeInteger(value, 0);

export const normalizeNote = (raw: any): NoteNode => ({
  ...raw,
  ...(() => {
    const hasExplicitCategories = Array.isArray(raw.note_categories);
    const hasLegacyCategoryInput = (Array.isArray(raw.note_types) && raw.note_types.length > 0)
      || (typeof raw.node_type === 'string' && raw.node_type.trim() && !['note', 'doc', 'memo'].includes(raw.node_type.trim()));
    const hasNormalizedTaxonomyPayload = hasExplicitCategories
      && ('primary_category' in raw)
      && ('note_form' in raw)
      && ('note_scene' in raw || 'note_kind' in raw);
    const taxonomy = hasNormalizedTaxonomyPayload
      ? {
        note_types: createEffectiveNoteTypes(raw.note_types, raw.node_type ?? 'note', raw.color ?? null),
        note_categories: raw.note_categories,
        primary_category: raw.primary_category ?? null,
        note_form: raw.note_form ?? NOTE_FORM_DEFAULT,
        note_kind: raw.note_kind ?? null,
        note_scene: raw.note_scene ?? raw.note_kind ?? NOTE_SCENE_DEFAULT,
        node_type: raw.node_type ?? 'note',
      }
      : Array.isArray(raw.note_categories) || raw.primary_category
        ? deriveLegacySemanticsFromTaxonomy(
          raw.note_categories,
          raw.primary_category ?? (hasExplicitCategories ? null : NOTE_CATEGORY_DEFAULT),
          raw.note_form ?? NOTE_FORM_DEFAULT,
          raw.note_scene ?? raw.note_kind ?? NOTE_SCENE_DEFAULT,
        )
        : (raw.note_form || raw.note_scene) && !hasLegacyCategoryInput
          ? deriveLegacySemanticsFromTaxonomy(
            [],
            null,
            raw.note_form ?? NOTE_FORM_DEFAULT,
            raw.note_scene ?? raw.note_kind ?? NOTE_SCENE_DEFAULT,
          )
        : {
          ...deriveNoteTaxonomyFromLegacy(
            raw.note_types,
            raw.node_type ?? 'note',
            raw.note_kind ?? NOTE_SCENE_DEFAULT,
          ),
          note_types: createEffectiveNoteTypes(raw.note_types, raw.node_type ?? 'note', raw.color ?? null),
          node_type: raw.node_type ?? 'note',
          note_kind: raw.note_kind ?? null,
        };
    const rawCompletionProgressExpr = typeof raw.completion_progress_expr === 'string'
      ? raw.completion_progress_expr
      : null;
    const completionProgressExpr = rawCompletionProgressExpr ?? getCompletionProgressExprFromCustomFields(raw.custom_fields);

    return {
      id: normalizeNoteId(raw.id),
      numeric_id: raw.numeric_id == null ? null : normalizeInteger(raw.numeric_id, 0) || null,
      version: normalizeInteger(raw.version, 1) || 1,
      created_at: normalizeApiTimestamp(raw.created_at),
      updated_at: normalizeApiTimestamp(raw.updated_at),
      start_at: normalizeApiTimestamp(raw.start_at),
      deleted_at: normalizeNullableApiTimestamp(raw.deleted_at),
      deleted_by_user_id: raw.deleted_by_user_id ?? null,
      note_types: createEffectiveNoteTypes(taxonomy.note_types ?? raw.note_types, taxonomy.node_type ?? raw.node_type ?? 'note', raw.color ?? null),
      note_categories: taxonomy.note_categories,
      primary_category: taxonomy.primary_category,
      note_form: taxonomy.note_form,
      note_kind: taxonomy.note_kind ?? raw.note_kind ?? null,
      note_scene: taxonomy.note_scene,
      weight_mode: raw.weight_mode ?? null,
      private_level: normalizeInteger(raw.private_level, 0),
      completion_progress_expr: completionProgressExpr || null,
      completion_progress: evaluateCompletionProgressExpr(completionProgressExpr),
      can_edit: Boolean(raw.can_edit),
      access: raw.access ?? null
    };
  })()
});
