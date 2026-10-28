/** Plate `uploadImage` option: a pasted/dropped/picked image (a data URL read by
 * Plate) goes to the host's attachment upload and the value keeps only the URL.
 * A failure is reported to the host (shown as a toast there) and rethrown, so
 * Plate inserts nothing and no data URL ever enters the value. */
export type ImageUploader = (dataUrl: string) => Promise<string>;
export type FailureReporter = (reason: string) => void;

export function createImageUpload(current: () => { upload?: ImageUploader; report?: FailureReporter }) {
  return async function uploadImage(dataUrl: string | ArrayBuffer): Promise<string> {
    if (typeof dataUrl !== 'string' || !dataUrl.startsWith('data:')) return String(dataUrl);
    const { upload, report } = current();
    try {
      if (!upload) throw new Error('图片上传不可用');
      return await upload(dataUrl);
    } catch (error) {
      report?.(error instanceof Error ? error.message : String(error));
      throw error;
    }
  };
}
