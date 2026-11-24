import type { PublicAttendanceFeedbackCourseOption, PublicAttendanceFeedbackFormMeta } from '@/api/publicAttendanceFeedback'

export interface FeedbackDraft {
  course: string
  studentId: string
  studentName: string
  correctionRequest: string
  extraNote: string
}

const storageKey = 'codeyun-attendance-feedback-draft'
const CODEYUN_PUBLIC_HOST = 'code4101.com'

function normalizeStoredText(value: unknown) {
  return typeof value === 'string' ? value : ''
}

function getUrlHostname(url: URL) {
  return url.hostname.trim().toLowerCase().replace(/^\[|\]$/g, '')
}

function isLocalhostCodeyunHost(hostname: string) {
  return hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '::1'
}

function isLanIpv4Host(hostname: string) {
  const parts = hostname.split('.').map((part) => Number(part))
  if (parts.length !== 4 || parts.some((part) => !Number.isInteger(part) || part < 0 || part > 255)) {
    return false
  }
  const [first, second] = parts
  return first === 10 || first === 192 || (first === 172 && second >= 16 && second <= 31)
}

function shouldUsePublicCodeyunHost(url: URL) {
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    return false
  }
  const hostname = getUrlHostname(url)
  return isLocalhostCodeyunHost(hostname) || isLanIpv4Host(hostname)
}

export function normalizeProvidedCodeyunUrl(value: unknown) {
  const rawUrl = normalizeStoredText(value).trim()
  if (!rawUrl) {
    return rawUrl
  }

  try {
    const sourceUrl = new URL(rawUrl, window.location.href)
    if (!shouldUsePublicCodeyunHost(sourceUrl)) {
      return rawUrl
    }

    const targetUrl = new URL(sourceUrl.toString())
    targetUrl.protocol = 'https:'
    targetUrl.hostname = CODEYUN_PUBLIC_HOST
    targetUrl.port = ''
    return targetUrl.toString()
  } catch {
    return rawUrl
  }
}

function normalizeCourseMatchText(value: unknown) {
  return normalizeStoredText(value)
    .trim()
    .replace(/\s+/g, '')
    .replace(/[\/／\\|-]?考勤表$/u, '')
}

function normalizeCourseOption(value: PublicAttendanceFeedbackCourseOption) {
  return {
    name: normalizeStoredText(value.name).trim(),
    attendance_sheet_url: normalizeProvidedCodeyunUrl(value.attendance_sheet_url),
  }
}

export function resolveCoursePrefill(value: unknown, courseOptions: ReturnType<typeof getCourseOptions>) {
  const course = normalizeStoredText(value).trim()
  if (!course) {
    return ''
  }

  const exactMatch = courseOptions.find((option) => option.name === course)
  if (exactMatch) {
    return exactMatch.name
  }

  const courseKey = normalizeCourseMatchText(course)
  if (!courseKey) {
    return course
  }

  const fuzzyMatch = courseOptions.find((option) => normalizeCourseMatchText(option.name) === courseKey)
    ?? courseOptions.find((option) => {
      const optionKey = normalizeCourseMatchText(option.name)
      return optionKey.includes(courseKey) || courseKey.includes(optionKey)
    })
  return fuzzyMatch?.name ?? course
}

export function getCourseOptions(meta: PublicAttendanceFeedbackFormMeta | null) {
  if (meta?.course_options?.length) return meta.course_options.map(normalizeCourseOption).filter(item => item.name)
  return (meta?.course_names ?? []).map(name => ({ name, attendance_sheet_url: '' }))
}

export function readInitialDraft(): FeedbackDraft {
  let studentId = '', studentName = ''
  try {
    const saved = JSON.parse(window.localStorage.getItem(storageKey) ?? 'null')
    studentId = normalizeStoredText(saved?.studentId)
    studentName = normalizeStoredText(saved?.studentName)
  } catch { /* Storage can be unavailable. Query prefills still apply. */ }
  const query = new URLSearchParams(window.location.search)
  const prefill = (...keys: string[]) => {
    for (const key of keys) if (query.has(key)) return query.get(key)?.trim() ?? ''
    return undefined
  }
  return {
    course: prefill('course', 'courseName', 'course_name') ?? '',
    studentId: prefill('studentId', 'student_id', 'student_id_text') ?? studentId,
    studentName: prefill('studentName', 'student_name', 'name') ?? studentName,
    correctionRequest: '', extraNote: '',
  }
}

export function persistStudent(studentId: string, studentName: string) {
  try { window.localStorage.setItem(storageKey, JSON.stringify({ studentId, studentName })) }
  catch { /* A successful response remains successful without local persistence. */ }
}

export function normalizeDraft(draft: FeedbackDraft): FeedbackDraft {
  return {
    course: draft.course.trim(), studentId: draft.studentId.trim(), studentName: draft.studentName.trim(),
    correctionRequest: draft.correctionRequest.trim(), extraNote: draft.extraNote.trim(),
  }
}

