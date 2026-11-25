import { useEffect, useState } from 'react'
import { fetchReductionDocumentDetail, type ReductionDocumentDetailResponse, type ReductionDocumentRead } from '@/api/reductionDocuments'
import { errorMessage } from '@/api/httpErrors'

export function useReductionDetail(id: number | null, revision: number, indexing: boolean, onDocument: (document: ReductionDocumentRead) => void) {
  const [record, setRecord] = useState<{ id: number; detail?: ReductionDocumentDetailResponse; error: string } | null>(null)

  useEffect(() => {
    if (id === null) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout> | undefined
    let running = indexing

    async function fetchDetail() {
      if (id === null) return
      try {
        const detail = await fetchReductionDocumentDetail(id, signal)
        if (signal.aborted) return
        running = indexing || detail.latest_run?.status === 'running'
        setRecord({ id, detail, error: '' })
        onDocument(detail.document)
      } catch (reason) {
        if (signal.aborted) return
        setRecord(current => ({ id, detail: current?.id === id ? current.detail : undefined, error: errorMessage(reason) }))
      } finally {
        if (!signal.aborted && running) timer = setTimeout(fetchDetail, 1500)
      }
    }

    void fetchDetail()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [id, revision, indexing, onDocument])

  const current = record?.id === id ? record : null
  return { detail: current?.detail, detailError: current?.error ?? '', detailLoading: id !== null && !current }
}
