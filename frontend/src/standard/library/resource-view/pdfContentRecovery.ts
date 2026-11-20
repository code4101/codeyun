/** PDF.js 后续字节范围仍使用初始化时的签名 URL；阅读租约心跳不能续该 URL。 */
export function createPdfContentRecovery(now = () => Date.now()) {
  let renewAt = Infinity
  let attempts: number[] = []
  return {
    renewed(expiresInSeconds: number) {
      const lifetime = Math.max(1000, expiresInSeconds * 1000)
      renewAt = now() + lifetime - Math.min(60000, lifetime / 5)
    },
    due() { return now() >= renewAt },
    delay() { return Math.max(0, renewAt - now()) },
    reset() { renewAt = Infinity; attempts = [] },
    recover(error: unknown) {
      if (!isPdfContentRequestError(error)) return false
      const time = now()
      attempts = attempts.filter(at => time - at < 120000)
      // 双页可能同时失败；只更新一次运行时，持续故障也不能无限重载。
      if (attempts.length >= 3 || attempts.some(at => time - at < 5000)) return false
      attempts.push(time)
      return true
    },
  }
}

export function isPdfContentRequestError(error: unknown): boolean {
  const e = error as { status?: number; message?: string } | null
  const status = e?.status ?? Number(e?.message?.match(/(?:response|HTTP)\s*\(?\s*(\d{3})/i)?.[1])
  return [401, 403, 408, 429, 500, 502, 503, 504].includes(status)
    || /failed to fetch|network.?error|network request|connection|fetch failed/i.test(e?.message || '')
}
