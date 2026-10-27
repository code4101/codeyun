/** Request/response bookkeeping for the iframe -> host bridge.
 * `timeoutMs: null` means the host owns completion (e.g. a write whose server
 * commit cannot be cancelled): the request stays pending until the host answers
 * or the frame is disposed, so a late success is never reported as a failure. */
type Pending = { resolve: (value: any) => void; reject: (error: Error) => void; timer?: ReturnType<typeof setTimeout> };

export function createHostRequests(post: (type: string, payload: unknown, id: string) => void, timeoutMessage = '宿主响应超时，请重试或导出备份') {
  const pending = new Map<string, Pending>();
  let disposed: Error | undefined;
  function request(type: string, payload: unknown = {}, timeoutMs: number | null = 15000): Promise<any> {
    if (disposed) return Promise.reject(disposed);
    const id = crypto.randomUUID();
    return new Promise((resolve, reject) => {
      const timer = timeoutMs === null ? undefined : setTimeout(() => { pending.delete(id); reject(new Error(timeoutMessage)); }, timeoutMs);
      pending.set(id, { resolve, reject, timer });
      post(type, payload, id);
    });
  }
  /** Settle a host `response`; returns false for unknown/expired ids. */
  function settle(id: string, payload: unknown, error?: string) {
    const item = pending.get(id);
    if (!item) return false;
    clearTimeout(item.timer); pending.delete(id);
    if (error) item.reject(new Error(error)); else item.resolve(payload);
    return true;
  }
  function dispose(reason = '编辑器已关闭') {
    disposed = new Error(reason);
    for (const item of pending.values()) { clearTimeout(item.timer); item.reject(disposed); }
    pending.clear();
  }
  return { request, settle, dispose, get size() { return pending.size; } };
}
