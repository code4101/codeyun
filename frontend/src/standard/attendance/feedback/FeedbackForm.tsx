import React from 'react'
import type { PublicAttendanceWjxDataItem } from '@/api/publicAttendanceFeedback'
import { attendanceFeedbackCorrectionExample } from '@/features/attendance/attendanceFeedbackExamples'
import { normalizeProvidedCodeyunUrl } from './model'
import { useFeedbackForm } from './useFeedbackForm'
import css from './feedback.module.css'

function HistoryRecord({ item }: { item: PublicAttendanceWjxDataItem }) {
  const correction = item.correction_request?.trim()
  const extra = item.extra_note?.trim()
  const note = item.process_note !== item.process_status && item.process_note?.trim()
  const status = item.process_status?.trim() || '待处理'
  const statusClass = status.includes('已') ? css['is-resolved'] : !item.process_status?.trim() ? css['is-pending'] : ''
  return (
    <article className={css['history-record']}>
      <div className={css['record-head']}>
        <span className={css['record-seq']}>序号 {item.seq}</span>
        {item.submitted_at_text && <span className={css['record-time']}>{item.submitted_at_text}</span>}
        <span className={`${css['record-status']} ${statusClass}`}>{status}</span>
      </div>
      {correction && !extra && !note ? <div className={css['history-primary-text']}>{item.correction_request}</div> : (
        <dl className={css['history-fields']}>
          {correction && <><dt>修正需求</dt><dd>{item.correction_request}</dd></>}
          {extra && <><dt>补充说明</dt><dd>{item.extra_note}</dd></>}
          {note && <><dt>处理备注</dt><dd>{item.process_note}</dd></>}
        </dl>
      )}
    </article>
  )
}

export default function FeedbackForm() {
  const { draft, meta, courses, loadingMeta, status, submitting, hasSubmitted, historyReady,
    history, loadingHistory, update, submit } = useFeedbackForm()
  const dataSheet = normalizeProvidedCodeyunUrl(meta?.data_sheet_url)
  const { items, total } = history

  return (
    <main className={css['collect-page']}>
      <section className={css['feedback-card']}>
        <header className={css['card-banner']}>
          <div className={css['banner-copy']}><h1>考勤问题反馈表</h1></div>
          {dataSheet && <div className={css['banner-links']}>
            <a className={css['banner-sheet-link']} href={dataSheet} target="_blank" rel="noopener noreferrer">问卷数据</a>
          </div>}
        </header>
        <form className={css['card-body']} onSubmit={event => { event.preventDefault(); void submit() }}>
          <section className={css['question-block']} aria-labelledby="feedback-course-label">
            <div className={css['question-title']} id="feedback-course-label">
              <span className={css['required-star']}>*</span><span>1. 所属课程</span>
            </div>
            {loadingMeta ? <div className={css['course-empty']} role="status">正在加载课程清单...</div> : courses.length ? (
              <div className={css['course-list']}>
                {courses.map(course => <div className={`${css['course-option']} ${draft.course === course.name ? css['is-selected'] : ''}`} key={course.name}>
                  <button type="button" className={css['course-select-button']} aria-pressed={draft.course === course.name}
                    onClick={() => update('course', course.name)}>
                    <span className={css['course-dot']} /><span className={css['course-name']}>{course.name}</span>
                  </button>
                  {course.attendance_sheet_url && <a className={css['course-attendance-link']} href={course.attendance_sheet_url}
                    target="_blank" rel="noopener noreferrer">考勤表链接</a>}
                </div>)}
              </div>
            ) : <div className={css['course-empty']}>暂无未完结课程。</div>}
          </section>
          <section className={css['question-block']}>
            <label className={css['question-title']} htmlFor="student-id">
              <span className={css['required-star']}>*</span><span>2. 学号</span>
              <span className={css['question-help']}>例如 `123`、`1-23`、`1_23`</span>
            </label>
            <input id="student-id" className={css['feedback-input']} value={draft.studentId} aria-required="true"
              placeholder="例如 2-17" maxLength={64} autoComplete="off" onChange={event => update('studentId', event.target.value)} />
          </section>
          <section className={css['question-block']}>
            <label className={css['question-title']} htmlFor="student-name">
              <span className={css['required-star']}>*</span><span>3. 姓名</span>
            </label>
            <input id="student-name" className={css['feedback-input']} value={draft.studentName} aria-required="true"
              placeholder="请输入姓名" maxLength={64} autoComplete="name" onChange={event => update('studentName', event.target.value)} />
          </section>
          {historyReady && <section className={css['feedback-history']} aria-labelledby="feedback-history-title">
            <header className={css['history-header']}>
              <h2 id="feedback-history-title">历史反馈</h2>
              {items.length > 0 && <span className={css['history-count']}>
                最近 {items.length} 条{total > items.length && ` / 共 ${total} 条`}
              </span>}
            </header>
            {items.length > 0 ? <div className={css['history-list']}>
              {items.map(item => <HistoryRecord key={`${item.activity_id}-${item.seq}-${item.id}`} item={item} />)}
            </div> : <div className={css['history-empty']} role="status">
              {loadingHistory ? '正在查询历史反馈...' : '暂未查到这个学员的历史反馈。'}
            </div>}
          </section>}
          <section className={css['question-block']}>
            <label className={css['question-title']} htmlFor="correction-request">
              <span className={css['required-star']}>*</span><span>4. 修正需求</span>
              <span className={css['question-help']}>{attendanceFeedbackCorrectionExample(draft.course)}</span>
            </label>
            <textarea id="correction-request" className={css['feedback-textarea']} value={draft.correctionRequest} aria-required="true"
              placeholder="请把需要修正的内容直接写清楚" rows={4} maxLength={400} onChange={event => update('correctionRequest', event.target.value)} />
            <div className={css['word-count']}>{draft.correctionRequest.length} / 400</div>
          </section>
          <section className={css['question-block']}>
            <label className={css['question-title']} htmlFor="extra-note"><span>5. 补充说明</span></label>
            <textarea id="extra-note" className={css['feedback-textarea']} value={draft.extraNote}
              placeholder="可选填写" rows={5} maxLength={600} onChange={event => update('extraNote', event.target.value)} />
            <div className={css['word-count']}>{draft.extraNote.length} / 600</div>
          </section>
          <div className={css['action-row']}>
            <button className={css['submit-button']} type="submit" disabled={submitting || hasSubmitted}>
              {submitting ? '提交中...' : '提交'}
            </button>
          </div>
          {status && <div className={`${css['submit-status']} ${css[`is-${status.kind}`]}`} role="status">
            {status.message}{status.kind === 'success' && (hasSubmitted ? '，修改内容后可再次提交' : '，当前内容已变更，可重新提交')}
          </div>}
        </form>
      </section>
    </main>
  )
}
