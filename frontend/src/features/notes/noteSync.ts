/** Synchronize successful writes with other note views. */

import type { NoteNode } from '@/api/noteModel'

export const NOTE_SYNC_CHANNEL_NAME = 'codeyun.notes.sync.v1';
export const NOTE_SYNC_STORAGE_KEY = 'codeyun.notes.sync-message.v1';
export const NOTE_SYNC_SOURCE_ID = `${Date.now()}:${Math.random().toString(36).slice(2)}`;

export interface NoteSyncMessage {
  kind: 'note-updated';
  source: string;
  note: NoteNode;
  timestamp: number;
}

const localListeners = new Set<(note: NoteNode) => void>()

export function subscribeLocalNoteSync(listener: (note: NoteNode) => void) {
  localListeners.add(listener)
  return () => { localListeners.delete(listener) }
}

export const postNoteSyncMessage = (note: NoteNode, local = false) => {
  if (typeof window === 'undefined') return;
  const message: NoteSyncMessage = {
    kind: 'note-updated',
    source: NOTE_SYNC_SOURCE_ID,
    note: JSON.parse(JSON.stringify(note)),
    timestamp: Date.now()
  };
  if (local) for (const listener of [...localListeners]) listener(message.note);

  if (typeof BroadcastChannel !== 'undefined') {
    try {
      const channel = new BroadcastChannel(NOTE_SYNC_CHANNEL_NAME);
      channel.postMessage(message);
      channel.close();
    } catch (error) {
      console.warn('Failed to broadcast note sync message:', error);
    }
  }

  try {
    window.localStorage.setItem(NOTE_SYNC_STORAGE_KEY, JSON.stringify(message));
    window.localStorage.removeItem(NOTE_SYNC_STORAGE_KEY);
  } catch {
    // Ignore storage sync failures; BroadcastChannel or manual refresh can still work.
  }
};
