import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { createFanxiuLingquanQuestion, deleteFanxiuLingquanQuestion, getFanxiuLingquanQuestions,
  updateFanxiuLingquanQuestion, type FanxiuLingquanQuestion, type FanxiuLingquanQuestionInput,
  type FanxiuLingquanQuestionListResponse } from '@/api/fanxiu/questions'
import type { AccountSession } from '@/features/account/accountSession'

type Filter = { query: string; group_name: string }
type Editor = { id: string; fields: FanxiuLingquanQuestionInput }

export function QuestionBank({ account }: { account: AccountSession }) {
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!token) return <p>请登录后查看灵泉题库。</p>
  return <SignedInQuestionBank account={account} />
}

function SignedInQuestionBank({ account }: { account: AccountSession }) {
  const [draft, setDraft] = useState('')
  const [filter, setFilter] = useState<Filter>({ query: '', group_name: '' })
  const [data, setData] = useState<FanxiuLingquanQuestionListResponse | null>(null)
  const [pending, setPending] = useState(true)
  const [failure, setFailure] = useState('')
  const [revision, reload] = useState(0)
  const [editor, setEditor] = useState<Editor | null>(null)
  const [busy, setBusy] = useState(false)
  const [editorError, setEditorError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const mutation = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) controller.abort() })
    setPending(true)
    setFailure('')
    void getFanxiuLingquanQuestions(filter, controller.signal).then(result => {
      if (!controller.signal.aborted) setData(result)
    }).catch(error => {
      if (!controller.signal.aborted) setFailure(errorMessage(error))
    }).finally(() => { if (!controller.signal.aborted) setPending(false) })
    return () => { stop(); controller.abort() }
  }, [account, filter, revision])

  useLayoutEffect(() => () => mutation.current?.abort(), [])
  useEffect(() => {
    if (editor && !dialog.current?.open) dialog.current?.showModal()
  }, [editor !== null])

  function open(question?: FanxiuLingquanQuestion) {
    setEditorError('')
    setConfirmDelete(false)
    setEditor({ id: question?.id ?? '', fields: {
      group_name: question?.group_name ?? (filter.group_name || data?.groups[0]?.name || '游戏剧情'),
      question: question?.question ?? '', answer: question?.answer ?? '', order_index: question?.order_index ?? 0,
    } })
  }

  async function submit(remove = false) {
    if (!editor || mutation.current) return
    const payload = { ...editor.fields, group_name: editor.fields.group_name.trim(),
      question: editor.fields.question.trim(), answer: editor.fields.answer.trim() }
    if (!remove && (!payload.question || !payload.answer)) { setEditorError('题目和答案不能为空'); return }
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) controller.abort() })
    mutation.current = controller
    setBusy(true)
    setEditorError('')
    try {
      if (remove) await deleteFanxiuLingquanQuestion(editor.id, controller.signal)
      else if (editor.id) await updateFanxiuLingquanQuestion(editor.id, payload, controller.signal)
      else await createFanxiuLingquanQuestion(payload, controller.signal)
      if (!controller.signal.aborted) { setEditor(null); reload(value => value + 1) }
    } catch (error) {
      if (!controller.signal.aborted) setEditorError(errorMessage(error))
    } finally {
      stop()
      if (mutation.current === controller) mutation.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  function editField(key: 'group_name' | 'question' | 'answer', value: string) {
    setEditor(previous => previous && { ...previous, fields: { ...previous.fields, [key]: value } })
  }

  return <section className="wiki-question-bank" aria-label="灵泉题库" aria-busy={pending}>
    <form className="wiki-search" onSubmit={event => {
      event.preventDefault()
      setFilter(current => ({ ...current, query: draft.trim() }))
    }}>
      <input aria-label="题目或答案" type="search" placeholder="搜索题目或答案" value={draft}
        onChange={event => { setDraft(event.target.value); if (!event.target.value) setFilter(current => ({ ...current, query: '' })) }} />
      <button type="submit">搜索</button>
      <button type="button" className="wiki-primary" onClick={() => open()}>添加题目</button>
    </form>
    {failure && <p role="alert">{failure} <button type="button" onClick={() => reload(value => value + 1)}>重试</button></p>}
    <div className="wiki-question-groups" role="group" aria-label="题目分组">
      {['', ...(data?.groups.map(group => group.name) ?? [])].map(name => <button key={name} type="button"
        aria-pressed={filter.group_name === name} onClick={() => setFilter({ query: draft.trim(), group_name: name })}>
        {name || '全部'} {name && data?.groups.find(group => group.name === name)?.count}
      </button>)}
    </div>
    {pending && <p role="status">正在读取题库…</p>}
    {!pending && !failure && !data?.items.length && <p>没有匹配题目</p>}
    {data?.groups.filter(group => !filter.group_name || group.name === filter.group_name).map(group => {
      const items = data.items.filter(question => question.group_name === group.name)
      if (!items.length) return null
      return <section key={group.name} className="wiki-question-group">
        <h3>{group.name} <small>{items.length}</small></h3>
        <table>
          <thead><tr><th scope="col">题目</th><th scope="col">答案</th></tr></thead>
          <tbody>{items.map(question => <tr key={question.id} onDoubleClick={() => open(question)}>
            <th scope="row"><button type="button" onClick={() => open(question)}>{question.question}</button></th>
            <td>{question.answer}</td>
          </tr>)}</tbody>
        </table>
      </section>
    })}
    {editor && <dialog ref={dialog} className="wiki-question-editor" aria-labelledby="wiki-question-title"
      onCancel={event => { event.preventDefault(); if (!busy) setEditor(null) }}>
      <h3 id="wiki-question-title">{editor.id ? '编辑题目' : '添加题目'}</h3>
      <form onSubmit={event => { event.preventDefault(); void submit() }}>
        <fieldset disabled={busy || confirmDelete}>
          <label>分组<input value={editor.fields.group_name} onChange={event => editField('group_name', event.target.value)} /></label>
          <label>题目<textarea rows={3} value={editor.fields.question} onChange={event => editField('question', event.target.value)} /></label>
          <label>答案<input value={editor.fields.answer} onChange={event => editField('answer', event.target.value)} /></label>
        </fieldset>
        {editorError && <p role="alert">{editorError}</p>}
        {confirmDelete && <p>删除“{editor.fields.question}”？</p>}
        <footer>
          {confirmDelete ? <>
            <button type="button" disabled={busy} onClick={() => setConfirmDelete(false)}>返回编辑</button>
            <button type="button" disabled={busy} onClick={() => void submit(true)}>确认删除</button>
          </> : <>
            {editor.id && <button type="button" disabled={busy} onClick={() => setConfirmDelete(true)}>删除题目</button>}
            <button type="button" disabled={busy} onClick={() => setEditor(null)}>取消</button>
            <button type="submit" className="wiki-primary" disabled={busy}>保存</button>
          </>}
        </footer>
      </form>
    </dialog>}
  </section>
}
