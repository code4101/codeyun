/** Retry only read requests interrupted by a transient gateway/network failure. */
export async function requestNoteDetail<T>(request: () => Promise<T>, wait = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms))): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try { return await request(); }
    catch (error) {
      const failure = error as { response?: { status?: number }; code?: string };
      const transient = [502, 503, 504].includes(failure.response?.status ?? 0)
        || ['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].includes(failure.code ?? '');
      if (!transient || attempt >= 2) throw error;
      await wait(400 * (attempt + 1));
    }
  }
}
