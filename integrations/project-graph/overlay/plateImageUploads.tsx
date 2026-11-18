import { useEffect, useSyncExternalStore } from 'react';
import { insertImage } from '@platejs/media';
import type { SlateEditor } from 'platejs';
import { useEditorRef } from 'platejs/react';
import { createImageUpload, type ImageUploader, type FailureReporter } from './imageUpload';

let host: { upload?: ImageUploader; report?: FailureReporter } = {};
export function setImageUploader(upload: ImageUploader, report?: FailureReporter) { host = { upload, report }; }
const upload = createImageUpload(() => host);
export { upload as uploadImage };
type Task = { id: string; preview: string; file: File; error: string; busy: boolean; cancel: () => void; retry: () => void };
class Uploads {
  tasks: Task[] = [];
  previews = new Map<string, string>();
  listeners = new Set<() => void>();
  alive = true;
  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };
  snapshot = () => this.tasks;
  publish() { this.tasks = [...this.tasks]; this.listeners.forEach(fn => fn()); }
  dispose() {
    this.alive = false;
    for (const task of [...this.tasks]) task.cancel();
    for (const url of this.previews.values()) URL.revokeObjectURL(url);
    this.previews.clear();
  }
}
const stores = new WeakMap<SlateEditor, Uploads>();
function store(editor: SlateEditor) {
  let value = stores.get(editor);
  if (!value) { value = new Uploads(); stores.set(editor, value); }
  return value;
}
export function waitForImageUploads(editor: SlateEditor): Promise<void> {
  const state = store(editor);
  if (!state.tasks.some(task => task.busy)) return Promise.resolve();
  return new Promise(resolve => {
    const stop = state.subscribe(() => {
      if (state.tasks.some(task => task.busy)) return;
      stop();
      resolve();
    });
  });
}
const dataUrl = (file: File) => new Promise<string>((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result));
  reader.onerror = () => reject(new Error('图片读取失败'));
  reader.readAsDataURL(file);
});

/** Transient previews never enter Slate, snapshots or saved documents. Range
 * refs follow edits while uploading; deleting their destination cancels insert.
 * Completed previews stay local until editor disposal to avoid downloading the
 * just-uploaded bytes through the public tunnel again. */
export function insertOptimisticImages(editor: SlateEditor, files: FileList) {
  const state = store(editor);
  for (const file of Array.from(files).filter(file => file.type.startsWith('image/'))) {
    const range = editor.selection ?? editor.api.end([]);
    if (!range) continue;
    const ref = editor.api.rangeRef('path' in range ? { anchor: range, focus: range } : range, { affinity: 'forward' });
    let cancelled = false;
    const task: Task = { id: crypto.randomUUID(), file, preview: URL.createObjectURL(file), error: '', busy: false,
      cancel: () => {
        cancelled = true; ref.unref(); URL.revokeObjectURL(task.preview);
        state.tasks = state.tasks.filter(item => item !== task); state.publish();
      }, retry: () => { void run(); } };
    const run = async () => {
      if (task.busy || cancelled || !state.alive) return;
      task.busy = true; task.error = ''; state.publish();
      try {
        const url = await upload(await dataUrl(file));
        if (cancelled || !state.alive) return;
        const at = ref.unref();
        if (!at) { task.cancel(); return; }
        const previous = state.previews.get(url);
        if (previous) URL.revokeObjectURL(previous);
        state.previews.set(url, task.preview);
        editor.tf.withNewBatch(() => insertImage(editor, url, { at, select: false }));
        state.tasks = state.tasks.filter(item => item !== task);
      } catch (error) { task.error = error instanceof Error ? error.message : String(error); }
      finally { task.busy = false; if (state.alive) state.publish(); }
    };
    state.tasks.push(task); state.publish(); void run();
  }
}
let hostPreviews: Record<string, string> = {};
const previewListeners = new Set<() => void>();
function subscribePreviews(listener: () => void) {
  previewListeners.add(listener);
  return () => { previewListeners.delete(listener); };
}
export function setHostImagePreviews(previews: Record<string, string>) {
  hostPreviews = previews;
  previewListeners.forEach(listener => listener());
}
export function useLocalImagePreview(editor: SlateEditor, url: string) {
  const previews = useSyncExternalStore(subscribePreviews, () => hostPreviews);
  return store(editor).previews.get(url) ?? previews[url] ?? url;
}

/** Mounted once per shared document editor; the card remains visible even when
 * the caret scrolls away. Switching documents disposes pending insertions. */
export function ImageUploadPreviews() {
  const editor = useEditorRef(), state = store(editor);
  const tasks = useSyncExternalStore(state.subscribe, state.snapshot);
  useEffect(() => { state.alive = true; return () => state.dispose(); }, [state]);
  if (!tasks.length) return null;
  return <aside contentEditable={false} aria-label="图片上传" style={{ position: 'fixed', bottom: 12, right: 12, zIndex: 100,
    maxHeight: '60vh', overflow: 'auto', width: 260, padding: 10, background: 'var(--background)', color: 'var(--foreground)',
    border: '1px solid var(--border)', borderRadius: 6, boxShadow: '0 4px 16px #0004' }}>
    <div style={{ fontSize: 12, marginBottom: 8 }}>上传完成前请保持当前文档打开</div>
    {tasks.map(task => <div key={task.id} style={{ marginBottom: 8 }}>
      <img src={task.preview} alt="待上传图片预览" style={{ maxWidth: '100%', maxHeight: 180, objectFit: 'contain' }} />
      <div role="status">{task.error ? `上传失败：${task.error}` : '正在上传，可继续编辑…'}</div>
      {task.error && <button type="button" onClick={task.retry}>重试上传</button>}
      <button type="button" onClick={task.cancel} style={{ marginLeft: 10 }}>取消上传</button>
    </div>)}
  </aside>;
}
