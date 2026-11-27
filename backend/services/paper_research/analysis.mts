import type { JsonBodyProjection } from '../web/forward-python.mts'
import { stripPythonWhitespace } from '../web/python-text.mts'

export const paperAnalysisPath = /^\/api\/paper-research\/papers\/[^/]+\/analysis$/

type AnalysisSnapshot = {
  template: object
  questions: { id: string; question: string }[]
  answers: Record<string, { answer: string; evidence: string[] }>
  analyzed_at: string
  basis: string[]
  used_highlights: number
}

/** Assemble the presentation from the selected, authorized analysis. */
export const paperAnalysisProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.paper-analysis-snapshot+json',
  nativeHeader: 'X-CodeYun-Paper-Analysis',
  maxBytes: 2 * 1024 * 1024,
  loopbackOnly: true,
  transform(body) {
    const snapshot = body as AnalysisSnapshot
    const questions = snapshot.questions.map((question, index) => {
      const value = snapshot.answers[question.id]
      return {
        ...question,
        number: index + 1,
        answer: stripPythonWhitespace(value?.answer ?? ''),
        evidence: (value?.evidence ?? []).map(stripPythonWhitespace).filter(Boolean),
      }
    })
    return {
      template: snapshot.template,
      available: Boolean(snapshot.analyzed_at && questions.every(question => question.answer)),
      analyzed_at: snapshot.analyzed_at,
      basis: snapshot.basis.filter(item => stripPythonWhitespace(item)),
      used_highlights: Math.max(0, snapshot.used_highlights),
      questions,
    }
  },
}
