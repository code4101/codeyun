/** 人物笔记的前端契约；请求由统一 api 客户端发送。 */
import api from '@/api';
import type { NoteNode } from '../noteRepository';
import { loadFanxiuNoteHelpers } from './noteAccess';


export const getFanxiuChars = (signal?: AbortSignal) => {
  return loadFanxiuNoteHelpers().then(({ normalizeFanxiuNote }) => (
    api.get<NoteNode[]>('/fanxiu/chars', { signal }).then(res => (res.data || []).map(normalizeFanxiuNote))
  ));
};

export const getFanxiuCharDetail = (charName: string) => {
  return loadFanxiuNoteHelpers().then(({ normalizeFanxiuNote }) => (
    api.get<NoteNode>(`/fanxiu/chars/${charName}`).then(res => normalizeFanxiuNote(res.data))
  ));
};

export const updateFanxiuChar = (charName: string, data: Partial<NoteNode>, signal?: AbortSignal) => {
  return loadFanxiuNoteHelpers().then(({ normalizeFanxiuNote, toFanxiuPayload }) => (
    api.put<NoteNode>(`/fanxiu/chars/${encodeURIComponent(charName)}`, toFanxiuPayload(data), { signal }).then(res => normalizeFanxiuNote(res.data))
  ));
};
