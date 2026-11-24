import { useEffect, useMemo, useRef, useState } from 'react'
import {
  fetchPublicAttendanceFeedbackFormMeta, fetchPublicAttendanceFeedbackHistory, submitPublicAttendanceFeedback,
  type PublicAttendanceFeedbackFormMeta, type PublicAttendanceFeedbackHistoryResponse,
} from '@/api/publicAttendanceFeedback'
import { getCourseOptions, normalizeDraft, persistStudent, readInitialDraft, resolveCoursePrefill, type FeedbackDraft } from './model'

interface FeedbackStatus { kind: 'success' | 'warning' | 'error'; message: string }
const emptyHistory: PublicAttendanceFeedbackHistoryResponse = { items: [], total: 0 }

export function useFeedbackForm() {
  const [draft, setDraft] = useState(readInitialDraft)
  const [meta, setMeta] = useState<PublicAttendanceFeedbackFormMeta | null>(null)
  const [loadingMeta, setLoadingMeta] = useState(true)
  const [status, setStatus] = useState<FeedbackStatus | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [lastSubmitted, setLastSubmitted] = useState('')
  const [historyRefresh, refreshHistory] = useState(0)
  const [history, setHistory] = useState<{ key: string; result: PublicAttendanceFeedbackHistoryResponse }>()
  const pending = useRef(false)

  const courses = useMemo(() => getCourseOptions(meta), [meta])
  const selectedCourse = courses.some(course => course.name === draft.course) ? draft.course : ''
  const normalized = normalizeDraft(draft)
  const { studentId, studentName } = normalized
  const historyReady = Boolean(selectedCourse && (studentId || studentName))
  const historyKey = JSON.stringify([selectedCourse, studentId, studentName, historyRefresh])
  const draftKey = JSON.stringify(normalized)
  const hasSubmitted = lastSubmitted === draftKey

  useEffect(() => {
    let active = true
    void fetchPublicAttendanceFeedbackFormMeta().then(data => {
      if (!active) return
      setMeta(data)
      const options = getCourseOptions(data)
      setDraft(previous => {
        const course = resolveCoursePrefill(previous.course, options)
        return { ...previous, course: options.some(option => option.name === course) ? course : '' }
      })
    }).catch((error: unknown) => {
      if (active) setStatus({ kind: 'error', message: error instanceof Error ? error.message : '加载课程清单失败' })
    }).finally(() => { if (active) setLoadingMeta(false) })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!loadingMeta) persistStudent(draft.studentId, draft.studentName)
  }, [loadingMeta, draft.studentId, draft.studentName])

  useEffect(() => {
    if (!historyReady) return
    const request = new AbortController()
    const timer = window.setTimeout(async () => {
      let result = emptyHistory
      try {
        result = await fetchPublicAttendanceFeedbackHistory({
          course_name: selectedCourse, student_id_text: studentId, student_name: studentName, limit: 8,
        }, request.signal)
      } catch { /* Keep the form usable when history is unavailable. */ }
      if (!request.signal.aborted) setHistory({ key: historyKey, result })
    }, 300)
    return () => { window.clearTimeout(timer); request.abort() }
  }, [historyKey, historyReady, selectedCourse, studentId, studentName])

  function update(field: keyof FeedbackDraft, value: string) {
    setDraft(previous => ({ ...previous, [field]: value }))
    setStatus(previous => previous?.kind === 'error' ? previous : null)
  }

  async function submit() {
    if (pending.current || hasSubmitted) return
    const required = [
      [selectedCourse, '请先选择所属课程'], [studentId, '请填写学号'],
      [studentName, '请填写姓名'], [normalized.correctionRequest, '请填写修正需求'],
    ]
    const missing = required.find(([value]) => !value)
    if (missing) {
      setStatus({ kind: 'warning', message: missing[1] })
      return
    }

    pending.current = true
    setSubmitting(true)
    try {
      const saved = await submitPublicAttendanceFeedback({
        course_name: selectedCourse, student_id_text: studentId, student_name: studentName,
        correction_request: normalized.correctionRequest, extra_note: normalized.extraNote,
      })
      const time = saved.submitted_at_text || new Date().toLocaleString('zh-CN', { hour12: false })
      setLastSubmitted(draftKey)
      setDraft(previous => JSON.stringify(normalizeDraft(previous)) === draftKey ? normalized : previous)
      setStatus({ kind: 'success', message: `${time} 已提交` })
      refreshHistory(value => value + 1)
    } catch (error) {
      setStatus({ kind: 'error', message: error instanceof Error ? error.message : '提交失败' })
    } finally {
      pending.current = false
      setSubmitting(false)
    }
  }

  return { draft, meta, courses, loadingMeta, status, submitting, hasSubmitted, historyReady,
    history: historyReady && history?.key === historyKey ? history.result : emptyHistory,
    loadingHistory: historyReady && history?.key !== historyKey,
    update, submit,
  }
}
