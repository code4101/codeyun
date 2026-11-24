import { errorMessage } from '@/api/httpErrors'

export type CatalogResult<T> = { data: T } | { error: string }
export type CatalogResponse<T> = { revision: number; result: CatalogResult<T> }

export function readCatalog<T>(request: (signal: AbortSignal) => Promise<T>, finish: (result: CatalogResult<T>) => void) {
  const controller = new AbortController()
  const { signal } = controller
  void request(signal).then(data => {
    if (!signal.aborted) finish({ data })
  }, error => {
    if (!signal.aborted) finish({ error: errorMessage(error) })
  })
  return () => controller.abort()
}

export async function readCatalogPages<T>(pageRequest: (page: number) => Promise<{ items: T[]; total: number }>, signal: AbortSignal) {
  const items: T[] = []
  for (let page = 1; ; page += 1) {
    signal.throwIfAborted()
    const response = await pageRequest(page)
    items.push(...response.items)
    if (response.items.length === 0 || items.length >= response.total) return items
  }
}

export function currentCatalogResponse<T>(record: CatalogResponse<T> | null, revision: number) {
  return record?.revision === revision ? record.result : null
}
