interface DownloadedPdf {
  getDownloadInfo(): Promise<{ length: number }>
  getData(): Promise<Uint8Array>
}

/** PDF.js downloadInfo is a passive completion notification. Never call getData
 * before it resolves: doing so requests every unread range and defeats lazy
 * reading. A fully received file may be persisted within the cache size limit.
 */
export async function cacheDownloadedPdf(
  document: DownloadedPdf,
  isCurrent: () => boolean,
  save: (data: Uint8Array) => Promise<void>,
  maxBytes = 100 * 1024 * 1024,
): Promise<void> {
  const { length } = await document.getDownloadInfo()
  if (!isCurrent() || length <= 0 || length > maxBytes) return
  const data = await document.getData()
  if (isCurrent()) await save(data)
}
