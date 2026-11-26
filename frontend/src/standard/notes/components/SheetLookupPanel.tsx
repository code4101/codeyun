import React, { useId, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { createRoot } from 'react-dom/client'
import type { AttendanceWjxDataItem } from '@/api/attendance'
import './sheetLookupPanel.css'

type LookupOption = { key: string; label: string; secondaryLabel: string; archived: boolean }
type LookupRecord = {
  key: string
  title: string
  current: boolean
  sections: readonly {
    title: string
    items: readonly {
      columnIndex: number
      marker: string
      label: string
      value: string
      empty: boolean
      valueStyle?: (Omit<CSSProperties, 'textAlign'> & { textAlign?: string }) | null
      link?: { url: string } | null
    }[]
  }[]
}
type FeedbackHistory = {
  ready: boolean
  loading: boolean
  error: string
  items: readonly AttendanceWjxDataItem[]
  total: number
}
type FeedbackForm = {
  course: string
  studentId: string
  studentName: string
  nickname: string
  example: string
  draft: string
  submitting: boolean
  submittedDraft: boolean
  submittedAt: string
  error: string
  change: (value: string) => void
  submit: () => void
  close: () => void
}

export interface SheetLookupPanelProps {
  group: string
  groups: readonly string[]
  changeGroup: (group: string) => void
  selection: string
  options: readonly LookupOption[]
  changeSelection: (selection: string) => void
  questionnaire: boolean
  placeholder: string
  records: readonly LookupRecord[]
  canOpenFeedback: boolean
  openFeedback: () => void
  history: FeedbackHistory | null
  feedback: FeedbackForm | null
}

function SequenceField({ value, options, change, placeholder }: {
  value: string
  options: readonly LookupOption[]
  change: (value: string) => void
  placeholder: string
}) {
  const listId = useId()
  const [draft, setDraft] = useState(value)
  useLayoutEffect(() => { setDraft(value) }, [value])
  return <>
    <input className="sheet-student-lookup-student-select" list={listId} value={draft}
      placeholder={placeholder} disabled={!options.length}
      onChange={event => {
        const next = event.currentTarget.value
        setDraft(next)
        if ((event.nativeEvent as InputEvent).inputType === 'insertReplacementText') change(next.trim())
      }}
      onBlur={event => change(event.currentTarget.value.trim())}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
        event.preventDefault()
        change(event.currentTarget.value.trim())
      }} />
    <datalist id={listId}>{options.map((option, index) => <option key={`${option.key}:${index}`} value={option.key}>
      {option.secondaryLabel}
    </option>)}</datalist>
  </>
}

function LookupDetails({ records, questionnaire }: { records: readonly LookupRecord[]; questionnaire: boolean }) {
  if (!records.length) {
    return questionnaire ? <div className="sheet-student-lookup-empty">选择序号后显示完整信息</div> : null
  }
  return <div className={`sheet-student-lookup-detail${questionnaire ? ' is-questionnaire' : ''}`}>
    {records.map(record => <article key={record.key} className={`sheet-student-lookup-record${record.current ? ' is-current' : ''}`}>
      {record.title && <div className="sheet-student-lookup-record-title">
        <span>{record.title}</span>
        {record.current && <span className="sheet-student-lookup-record-current">当前</span>}
      </div>}
      {record.sections.map((section, index) => <section key={`${section.title}:${index}`} className="sheet-student-lookup-section">
        {section.title && <div className="sheet-student-lookup-section-title">{section.title}</div>}
        <div className="sheet-student-lookup-items">
          {section.items.map(item => <div key={item.columnIndex} className={`sheet-student-lookup-item${item.empty ? ' is-empty' : ''}`}>
            <div className="sheet-student-lookup-key">
              <span className="sheet-student-lookup-marker">{item.marker}</span>
              <span className="sheet-student-lookup-item-label">{item.label}</span>
            </div>
            <div className="sheet-student-lookup-value" style={item.valueStyle as CSSProperties | undefined}>
              {item.link ? <a href={item.link.url} target="_blank" rel="noreferrer">{item.value || item.link.url}</a>
                : <span>{item.value || '--'}</span>}
            </div>
          </div>)}
        </div>
      </section>)}
    </article>)}
  </div>
}

function LookupFeedbackHistory({ ready, loading, error, items, total }: FeedbackHistory) {
  if (!ready && !loading && !items.length) return null
  return <section className="sheet-student-feedback-history">
    <div className="history-header">
      <h2>历史提问与回复</h2>
      {items.length > 0 && <span className="history-count">
        {total > items.length ? `最近 ${items.length} 条 / 共 ${total} 条` : `共 ${items.length} 条`}
      </span>}
    </div>
    {error ? <p className="history-empty" role="alert">{error}</p>
      : !items.length && <p className="history-empty" role="status">
        {loading ? '正在查询历史反馈...' : '暂未查到这个学员的历史反馈。'}
      </p>}
    {items.length > 0 && <div className="history-list">
      {items.map(item => <article className="history-record" key={`${item.activity_id}-${item.seq}-${item.id}`}>
        <div className="record-head">
          <span className="record-seq">序号 {item.seq}</span>
          {item.submitted_at_text && <span>{item.submitted_at_text}</span>}
        </div>
        <dl className="history-fields">
          {item.correction_request?.trim() && <><dt>修正需求</dt><dd>{item.correction_request}</dd></>}
          {item.extra_note?.trim() && <><dt>补充说明</dt><dd>{item.extra_note}</dd></>}
          <dt>处理回复</dt><dd>{item.process_status?.trim() || '待处理'}</dd>
          {item.process_note?.trim() && item.process_note !== item.process_status && <><dt>处理备注</dt><dd>{item.process_note}</dd></>}
        </dl>
      </article>)}
    </div>}
  </section>
}

function FeedbackDialog({ form, history }: { form: FeedbackForm; history: FeedbackHistory | null }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const startedOutside = useRef(false)
  const titleId = useId()
  const helpId = useId()
  const limitId = useId()
  const [draft, setDraft] = useState(form.draft)
  useLayoutEffect(() => { setDraft(form.draft) }, [form.draft])
  useLayoutEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [])
  return createPortal(<dialog ref={dialog} className="sheet-student-feedback-dialog" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); if (!form.submitting) form.close() }}
    onPointerDown={event => { startedOutside.current = event.target === event.currentTarget }}
    onClick={event => { if (startedOutside.current && event.target === event.currentTarget && !form.submitting) form.close() }}>
    <form className="sheet-student-feedback-form" onSubmit={event => { event.preventDefault(); form.submit() }}>
      <header><h2 id={titleId}>反馈问题</h2>
        <button type="button" aria-label="关闭" disabled={form.submitting} onClick={form.close}>×</button>
      </header>
      <div className="sheet-student-feedback-context">
        <div className="sheet-student-feedback-context-item"><span>课程</span><strong>{form.course || '--'}</strong></div>
        <div className="sheet-student-feedback-context-item"><span>学员</span>
          <strong className="sheet-student-feedback-student">
            {([['学号', form.studentId], ['姓名', form.studentName], ['昵称', form.nickname]] as const).map(([label, value]) =>
              <span key={label} className="sheet-student-feedback-student-field">
                <span className="sheet-student-feedback-student-label">{label}</span><span>{value || '--'}</span>
              </span>)}
          </strong>
        </div>
      </div>
      <label className="sheet-student-feedback-field">
        <span className="sheet-student-feedback-label">修正需求</span>
        <span className="sheet-student-feedback-help" id={helpId}>{form.example}</span>
        <textarea aria-label="修正需求" aria-describedby={`${helpId} ${limitId}`} rows={4} maxLength={400}
          value={draft} readOnly={form.submitting} placeholder="请直接写需要修正或核对的内容"
          onChange={event => { setDraft(event.currentTarget.value); form.change(event.currentTarget.value) }} />
        <span id={limitId} className="sheet-student-feedback-length">{draft.length} / 400</span>
      </label>
      {form.error && <p className="sheet-student-feedback-error" role="alert">{form.error}</p>}
      <div className="sheet-student-feedback-actions">
        <button type="button" disabled={form.submitting} onClick={form.close}>取消</button>
        <button type="submit" disabled={form.submitting || form.submittedDraft}>{form.submitting ? '正在提交…' : '提交反馈'}</button>
      </div>
      {form.submittedAt && <div className="sheet-student-feedback-submit-status" role="status">
        {form.submittedAt} 已提交{form.submittedDraft ? '，修改内容后可再次提交' : '，当前内容已变更，可重新提交'}
      </div>}
      {!!history?.items.length && <LookupFeedbackHistory {...history} />}
    </form>
  </dialog>, document.body)
}

export function SheetLookupPanel(props: SheetLookupPanelProps) {
  const { group, groups, changeGroup, selection, options, changeSelection, questionnaire, placeholder,
    records, canOpenFeedback, openFeedback, history, feedback } = props
  return <>
    <div className="sheet-student-lookup-controls">
      {!questionnaire && groups.length > 0 && <label className="sheet-student-lookup-field">
        <span className="sheet-student-lookup-label">分组</span>
        <select className="sheet-student-lookup-group-select" value={group} onChange={event => changeGroup(event.currentTarget.value)}>
          <option value="">全部分组</option>
          {groups.map(option => <option key={option} value={option}>{option}</option>)}
        </select>
      </label>}
      <label className="sheet-student-lookup-field sheet-student-lookup-field-main">
        <span className="sheet-student-lookup-label">{questionnaire ? '序号' : '学员'}</span>
        {questionnaire ? <SequenceField value={selection} options={options} change={changeSelection} placeholder={placeholder} />
          : <select className="sheet-student-lookup-student-select" value={selection} disabled={!options.length}
            onChange={event => changeSelection(event.currentTarget.value)}>
            <option value="">{placeholder}</option>
            {options.map(option => <option key={option.key} value={option.key} className={option.archived ? 'is-archived' : undefined}>
              {option.label}{option.secondaryLabel ? ` · ${option.secondaryLabel}` : ''}
            </option>)}
          </select>}
      </label>
      {!questionnaire && <button type="button" className="sheet-student-lookup-feedback-button" disabled={!canOpenFeedback}
        onClick={openFeedback}>我要反馈问题</button>}
    </div>
    <LookupDetails records={records} questionnaire={questionnaire} />
    {history && <LookupFeedbackHistory {...history} />}
    {feedback && <FeedbackDialog form={feedback} history={history} />}
  </>
}

export function mountSheetLookupPanel(host: HTMLElement) {
  const root = createRoot(host)
  return {
    render(props: SheetLookupPanelProps) { root.render(<SheetLookupPanel {...props} />) },
    dispose() { root.unmount() },
  }
}
