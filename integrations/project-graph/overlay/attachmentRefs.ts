/** Externalized attachments: graph objects may hold {$attachment, sha256, size, mime}
 * (the shared content-addressed store served at /static/attachments) instead of
 * inline base64. Blobs are fetched once per file and remember their reference,
 * so capturing the canvas reproduces the same reference rather than re-inlining. */
export type AttachmentRef = { $attachment: string; sha256: string; size: number; mime: string };
export const isAttachmentRef = (value: unknown): value is AttachmentRef =>
  !!value && typeof value === 'object' && typeof (value as AttachmentRef).$attachment === 'string';
export const attachmentUrl = (ref: AttachmentRef) => `/static/attachments/${encodeURIComponent(ref.$attachment)}`;

export function createAttachmentCache(fetcher: (url: string) => Promise<Response> = url => fetch(url, { credentials: 'same-origin' })) {
  const byName = new Map<string, Blob>(), refs = new WeakMap<Blob, AttachmentRef>(), loading = new Map<string, Promise<void>>();
  function load(ref: AttachmentRef) {
    if (byName.has(ref.$attachment)) return Promise.resolve();
    let task = loading.get(ref.$attachment);
    if (!task) {
      task = fetcher(attachmentUrl(ref)).then(async response => {
        if (!response.ok) throw new Error(`附件读取失败（${response.status}）：${ref.$attachment}`);
        const blob = new Blob([await response.arrayBuffer()], { type: ref.mime || 'application/octet-stream' });
        if (blob.size !== ref.size) throw new Error(`附件大小与引用不一致：${ref.$attachment}`);
        byName.set(ref.$attachment, blob); refs.set(blob, ref);
      }).finally(() => loading.delete(ref.$attachment));
      loading.set(ref.$attachment, task);
    }
    return task;
  }
  return {
    /** Fetch every referenced attachment in `objects` before they are applied. */
    async prefetch(objects: Record<string, unknown>) {
      await Promise.all(Object.entries(objects).filter(([id, value]) => id.startsWith('@attachment:') && isAttachmentRef(value))
        .map(([, value]) => load(value as AttachmentRef)));
    },
    blob: (ref: AttachmentRef) => byName.get(ref.$attachment),
    ref: (blob: Blob) => refs.get(blob),
    /** Upload-first: a new blob is stored before any object refers to it; later captures reuse the reference. */
    async upload(blob: Blob, name: string, send: (blob: Blob, name: string) => Promise<AttachmentRef>) {
      const known = refs.get(blob);
      if (known) return known;
      const ref = await send(blob, name);
      if (!isAttachmentRef(ref) || ref.size !== blob.size) throw new Error('附件上传结果无效');
      refs.set(blob, ref); byName.set(ref.$attachment, blob);
      return ref;
    },
  };
}
export const attachmentCache = createAttachmentCache();
