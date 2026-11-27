/** HTTP transport for independent note documents. */

import api from '@/api'
import { normalizeNote, type NoteNode } from './noteModel'

// Document bodies include pasted images and can approach the site's 50 MiB
// limit. The ordinary API's 10 s budget is too short over the public tunnel.
const NOTE_DOC_REQUEST_TIMEOUT_MS = 120_000;

export async function fetchNoteDoc(noteRef: string, signal?: AbortSignal): Promise<NoteNode | null> {
  try {
    const response = await api.get(`/note-docs/${encodeURIComponent(noteRef)}`, {
      timeout: NOTE_DOC_REQUEST_TIMEOUT_MS,
      signal,
    });
    return normalizeNote(response.data);
  } catch (error: any) {
    const status = error?.response?.status;
    if (status === 403 || status === 404) {
      return null;
    }
    throw error;
  }
}

export type NoteDocUpdatePayload = Partial<Pick<
  NoteNode,
  | 'title'
  | 'content'
  | 'weight'
  | 'start_at'
  | 'note_categories'
  | 'primary_category'
  | 'note_form'
  | 'note_scene'
  | 'color'
  | 'private_level'
  | 'custom_fields'
>> & {
  base_version?: number;
  expected_fields?: Record<string, unknown>;
  mutation_id?: string;
  client_instance_id?: string;
  completion_progress_expr?: string | null;
}

export function serializeNoteDocUpdate(data: NoteDocUpdatePayload): NoteDocUpdatePayload {
  const updateData = { ...data };
  if (typeof updateData.start_at === 'number' && updateData.start_at > 10000000000) {
    updateData.start_at /= 1000;
  }
  if (typeof updateData.expected_fields?.start_at === 'number' && updateData.expected_fields.start_at > 10000000000) {
    updateData.expected_fields = { ...updateData.expected_fields, start_at: updateData.expected_fields.start_at / 1000 };
  }
  return updateData;
}

export async function updateNoteDoc(noteRef: string, data: NoteDocUpdatePayload, signal?: AbortSignal): Promise<NoteNode> {
  const response = await api.put(`/note-docs/${encodeURIComponent(noteRef)}`, serializeNoteDocUpdate(data), {
    timeout: NOTE_DOC_REQUEST_TIMEOUT_MS,
    signal,
  });
  return normalizeNote(response.data);
}
