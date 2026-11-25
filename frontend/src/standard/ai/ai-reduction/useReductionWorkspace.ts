import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  deleteReductionDocument, fetchReductionDocuments, indexReductionDocument, queryReductionDocument, uploadReductionDocument,
  type ReductionDocumentIndexRequest, type ReductionDocumentIndexResponse, type ReductionDocumentQueryResponse, type ReductionDocumentRead,
} from '@/api/reductionDocuments'
import { useReductionDetail } from './useReductionDetail'

type Action = 'upload' | 'index' | 'query' | 'delete'

export function useReductionWorkspace() {
  const [documents, setDocuments] = useState<ReductionDocumentRead[]>([])
  const [selectedId, setSelected] = useState<number | null>(null)
  const [loadingDocuments, setLoadingDocuments] = useState(true)
  const [listError, setListError] = useState('')
  const [operation, setOperation] = useState<{ action: Action; documentId?: number } | null>(null)
  const [error, setError] = useState('')
  const [summary, setSummary] = useState<ReductionDocumentIndexResponse | null>(null)
  const [answer, setAnswer] = useState<ReductionDocumentQueryResponse | null>(null)
  const [question, setQuestion] = useState('')
  const [revision, setRevision] = useState(0)
  const listRequest = useRef<AbortController | null>(null)
  const mutation = useRef<AbortController | null>(null)

  const updateDocument = useCallback((document: ReductionDocumentRead) => {
    setDocuments(current => current.map(item => item.id === document.id ? document : item))
  }, [])
  const selected = documents.find(document => document.id === selectedId)
  const indexing = operation?.action === 'index' && operation.documentId === selected?.id
  const detail = useReductionDetail(selected?.id ?? null, revision, indexing, updateDocument)

  const reload = useCallback(async () => {
    listRequest.current?.abort()
    const controller = listRequest.current = new AbortController()
    setLoadingDocuments(true)
    setListError('')
    try {
      const next = await fetchReductionDocuments(controller.signal)
      if (controller.signal.aborted) return
      setDocuments(next)
      setSelected(current => next.some(row => row.id === current) ? current : next[0]?.id ?? null)
      setRevision(current => current + 1)
    } catch (reason) {
      if (!controller.signal.aborted) setListError(errorMessage(reason))
    } finally {
      if (!controller.signal.aborted) setLoadingDocuments(false)
    }
  }, [])

  useEffect(() => { void reload() }, [reload])
  useLayoutEffect(() => () => { listRequest.current?.abort(); mutation.current?.abort() }, [])

  function select(id: number) {
    if (id === selectedId) return
    setSelected(id)
    setSummary(null)
    setAnswer(null)
    setQuestion('')
    setError('')
  }

  function act(action: Action, run: (signal: AbortSignal) => Promise<void>, documentId?: number) {
    if (mutation.current) return
    const controller = mutation.current = new AbortController()
    setError('')
    setOperation({ action, documentId })
    void run(controller.signal).catch(reason => {
      if (!controller.signal.aborted) setError(errorMessage(reason))
    }).finally(() => {
      if (controller.signal.aborted) return
      mutation.current = null
      setOperation(null)
    })
  }

  const upload = (file: File) => act('upload', async signal => {
    const document = await uploadReductionDocument(file, signal)
    if (signal.aborted) return
    setDocuments(current => [document, ...current.filter(row => row.id !== document.id)])
    select(document.id)
    await reload()
  })

  const runIndex = (id: number, config: ReductionDocumentIndexRequest) => act('index', async signal => {
    setAnswer(null)
    try {
      const result = await indexReductionDocument(id, config, signal)
      if (signal.aborted) return
      setSummary(result)
      updateDocument(result.document)
    } finally {
      if (!signal.aborted) await reload()
    }
  }, id)

  const ask = (id: number, runId: string, config: ReductionDocumentIndexRequest) => act('query', async signal => {
    const result = await queryReductionDocument(id, { ...config, query: question.trim(), run_id: runId }, signal)
    if (signal.aborted) return
    setAnswer(result)
    await reload()
  }, id)

  const remove = (id: number) => act('delete', async signal => {
    await deleteReductionDocument(id, signal)
    if (signal.aborted) return
    setDocuments(current => current.filter(row => row.id !== id))
    if (selectedId === id) {
      setAnswer(null)
      setSummary(null)
      setQuestion('')
    }
    await reload()
  }, id)

  return { documents, selectedId, selected, loadingDocuments, listError, operation, error, ...detail,
    summary: selected && summary?.document.id === selected.id ? summary : null,
    answer: selected && answer?.document_id === selected.id ? answer : null,
    question, setQuestion, select, reload, refreshDetail: () => setRevision(current => current + 1), upload, runIndex, ask, remove }
}
