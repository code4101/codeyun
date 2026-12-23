import React, { useEffect, useMemo, useState } from 'react'
import {
  fetchBenchTaskDiff, fetchBenchTaskVersions,
  type BenchTaskDiff, type BenchTaskDiffFile, type BenchTaskDiffStatus,
  type BenchTaskVersionHistory,
} from './benchApi'
import { BenchSelect, type BenchSelectOption } from './BenchRunEditor'
import type { BenchTask } from './benchData'
import { readBenchTaskView, writeBenchTaskView } from './benchViewState'

const diffStatusLabel: Record<BenchTaskDiffStatus, string> = {
  added: '新增',
  modified: '修改',
  deleted: '删除',
  renamed: '重命名',
}

function apiError(error: unknown, fallback: string): string {
  if (typeof error === 'object' && error && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    const detail = response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
  }
  return error instanceof Error && error.message ? error.message : fallback
}

function isCanceled(error: unknown): boolean {
  const code = typeof error === 'object' && error && 'code' in error
    ? (error as { code?: string }).code
    : undefined
  return code === 'ERR_CANCELED' || (error instanceof Error && error.name === 'CanceledError')
}

function versionDateLabel(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  const monthDay = `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
  const year = date.getFullYear()
  return year === new Date().getFullYear() ? monthDay : `${year}-${monthDay}`
}

function diffLineKind(line: string): 'hunk' | 'add' | 'del' | 'meta' | 'context' {
  if (line.startsWith('@@')) return 'hunk'
  if (line.startsWith('+')) return 'add'
  if (line.startsWith('-')) return 'del'
  if (line.startsWith('\\')) return 'meta'
  return 'context'
}

function DiffFileCard({ file, defaultOpen }: { file: BenchTaskDiffFile; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen)
  const lines = useMemo(() => file.patch ? file.patch.split('\n') : [], [file.patch])
  return <details className="bench-diff-file" open={open}
    onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="bench-diff-file-head">
      <span className={`bench-diff-status is-${file.status}`}>{diffStatusLabel[file.status]}</span>
      <span className="bench-diff-path">{file.path}</span>
      {file.oldPath && <span className="bench-diff-oldpath">原 {file.oldPath}</span>}
      <span className="bench-diff-file-stats">
        {file.additions > 0 && <span className="bench-diff-add">+{file.additions}</span>}
        {file.deletions > 0 && <span className="bench-diff-del">-{file.deletions}</span>}
        {file.additions === 0 && file.deletions === 0 && <span>{file.binary ? '二进制变化' : '无文本变化'}</span>}
      </span>
    </summary>
    <div className="bench-diff-file-body">
      {file.patch
        ? <div className="bench-diff-pre" tabIndex={0} role="region" aria-label={`${file.path} 差异内容`}>
          {lines.map((line, index) => <div key={index} className={`bench-diff-line is-${diffLineKind(line)}`}>
            {line || ' '}
          </div>)}
        </div>
        : <p className="bench-muted">{file.binary ? '二进制文件已变化，不做文本展开。' : '文件元数据发生变化，内容未变。'}</p>}
      {file.truncated && <p className="bench-diff-truncated">文件差异较大，仅显示前一部分。</p>}
    </div>
  </details>
}

/** 题目内部视图：比较同一题目的两个已提交版本，展示类似 Git 的文件级差异。 */
export function BenchVersionsView({ task }: { task: BenchTask }) {
  const [history, setHistory] = useState<BenchTaskVersionHistory>()
  const [versionsLoading, setVersionsLoading] = useState(true)
  const [versionsError, setVersionsError] = useState('')
  const [versionsReload, setVersionsReload] = useState(0)
  const [fromNumber, setFromNumber] = useState(0)
  const [toNumber, setToNumber] = useState(0)
  const [diff, setDiff] = useState<BenchTaskDiff>()
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffError, setDiffError] = useState('')
  const [diffReload, setDiffReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setVersionsLoading(true)
    setVersionsError('')
    fetchBenchTaskVersions(task.id, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return
        const rows = [...(data.versions ?? [])].sort((left, right) => left.versionNumber - right.versionNumber)
        const normalized = { ...data, versions: rows }
        setHistory(normalized)
        const numbers = new Set(rows.map(row => row.versionNumber))
        const latest = rows.length ? rows[rows.length - 1].versionNumber : 0
        const saved = readBenchTaskView(task.id).versions
        const pick = (value: number | undefined, fallback: number) => value && numbers.has(value) ? value : fallback
        const nextTo = pick(saved?.to, latest)
        const earlier = rows.filter(row => row.versionNumber < nextTo)
        const previous = earlier.length ? earlier[earlier.length - 1].versionNumber : nextTo
        setToNumber(nextTo)
        setFromNumber(pick(saved?.from, previous))
      })
      .catch(error => {
        if (!controller.signal.aborted && !isCanceled(error)) {
          setVersionsError(apiError(error, '版本历史读取失败，请重试。'))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setVersionsLoading(false)
      })
    return () => controller.abort()
  }, [task.id, versionsReload])

  useEffect(() => {
    if (!history || history.versions.length < 2 || !fromNumber || !toNumber) return
    writeBenchTaskView(task.id, { versions: { from: fromNumber, to: toNumber } })
  }, [task.id, history, fromNumber, toNumber])

  useEffect(() => {
    if (!history || !fromNumber || !toNumber) return
    setDiff(undefined)
    setDiffError('')
    if (fromNumber === toNumber) {
      setDiffLoading(false)
      return
    }
    const controller = new AbortController()
    setDiffLoading(true)
    fetchBenchTaskDiff(task.id, `v${fromNumber}`, `v${toNumber}`, controller.signal)
      .then(data => {
        if (!controller.signal.aborted) setDiff(data)
      })
      .catch(error => {
        if (!controller.signal.aborted && !isCanceled(error)) {
          setDiffError(apiError(error, '版本差异读取失败，请重试。'))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setDiffLoading(false)
      })
    return () => controller.abort()
  }, [task.id, history, fromNumber, toNumber, diffReload])

  const versions = history?.versions ?? []
  const versionOptions: BenchSelectOption[] = versions.map(item => ({
    value: String(item.versionNumber),
    label: `${item.versionLabel} · ${versionDateLabel(item.date)}`,
  }))
  const sameVersion = fromNumber > 0 && fromNumber === toNumber
  const textFiles = useMemo(() => (diff?.files ?? []).filter(file => !file.binary), [diff])
  const binaryFiles = useMemo(() => (diff?.files ?? []).filter(file => file.binary), [diff])
  const openLimit = textFiles.length <= 3 ? textFiles.length : 1
  const dirty = history?.current.dirty || false

  function reloadVersions() {
    setVersionsReload(current => current + 1)
  }

  function reloadDiff() {
    setDiffReload(current => current + 1)
  }

  return <div className="bench-doc-scroll">
    <article className="bench-doc bench-versions-doc">
      <header className="bench-doc-head">
        <h1>版本对比</h1>
        <p className="bench-muted">比较同一题目的两个已提交版本，按文件查看类似 Git 的新增、修改和删除。</p>
      </header>

      {versionsLoading
        ? <p className="bench-form-message">正在读取版本历史…</p>
        : versionsError
          ? <div className="bench-version-error" role="alert">
            <p className="bench-form-message is-error">{versionsError}</p>
            <button type="button" className="bench-action" onClick={reloadVersions}>重试</button>
          </div>
          : versions.length === 0
            ? <p className="bench-form-message">这个题目还没有可对比的 Git 版本。</p>
            : <>
              {dirty && <p className="bench-versions-note">当前工作区有未提交修改；对比只包含已提交版本。</p>}
              {versions.length === 1
                ? <div className="bench-version-empty">
                  <span className="bench-version-pill">{versions[0].versionLabel}</span>
                  <p>该题目目前只有 {versions[0].versionLabel}，提交新版本后即可在这里查看差异。</p>
                </div>
                : <>
                  <div className="bench-version-toolbar" role="group" aria-label="选择对比版本">
                    <div className="bench-field bench-version-field">
                      <span>旧版本</span>
                      <BenchSelect label="旧版本" value={fromNumber ? String(fromNumber) : ''}
                        options={versionOptions} onChange={value => setFromNumber(Number(value))} />
                    </div>
                    <button type="button" className="bench-action bench-version-swap"
                      aria-label="交换旧版本和新版本" title="交换对比方向"
                      disabled={!fromNumber || !toNumber || sameVersion}
                      onClick={() => {
                        setFromNumber(toNumber)
                        setToNumber(fromNumber)
                      }}>⇄</button>
                    <div className="bench-field bench-version-field">
                      <span>新版本</span>
                      <BenchSelect label="新版本" value={toNumber ? String(toNumber) : ''}
                        options={versionOptions} onChange={value => setToNumber(Number(value))} />
                    </div>
                  </div>
                  {sameVersion
                    ? <p className="bench-form-message">当前选择了同一个版本，没有差异。选择不同的版本即可查看变化。</p>
                    : diffLoading
                      ? <p className="bench-form-message">正在计算差异…</p>
                      : diffError
                        ? <div className="bench-version-error" role="alert">
                          <p className="bench-form-message is-error">{diffError}</p>
                          <button type="button" className="bench-action" onClick={reloadDiff}>重试</button>
                        </div>
                        : diff
                          ? <>
                            <section className="bench-diff-overview" aria-label="差异摘要">
                              <div className="bench-diff-pair">
                                <span className="bench-version-pill">{diff.from.versionLabel}</span>
                                <span aria-hidden="true">→</span>
                                <span className="bench-version-pill">{diff.to.versionLabel}</span>
                              </div>
                              <div className="bench-diff-stats">
                                <span>{diff.summary.files} 个文件变化</span>
                                <span className="bench-diff-add">+{diff.summary.additions}</span>
                                <span className="bench-diff-del">-{diff.summary.deletions}</span>
                                {diff.summary.binary > 0 && <span>{diff.summary.binary} 个二进制文件</span>}
                              </div>
                            </section>
                            {diff.truncated && <p className="bench-versions-note">差异较大，统计已完整保留，部分补丁内容仅显示前一段。</p>}
                            {diff.files.length === 0
                              ? <p className="bench-form-message">两个版本之间的题目包内容相同。</p>
                              : <>
                                {textFiles.length > 0 && <section className="bench-diff-files" aria-label="文本文件差异">
                                  {textFiles.map((file, index) => <DiffFileCard
                                    key={`${diff.from.versionNumber}-${diff.to.versionNumber}-${file.path}`}
                                    file={file} defaultOpen={index < openLimit} />)}
                                </section>}
                                {binaryFiles.length > 0 && <details className="bench-diff-binary">
                                  <summary>
                                    <span className="bench-diff-status is-binary">二进制</span>
                                    <span>{binaryFiles.length} 个二进制文件变化</span>
                                  </summary>
                                  <ul className="bench-diff-binary-list">
                                    {binaryFiles.map(file => <li key={`${diff.from.versionNumber}-${diff.to.versionNumber}-${file.path}`}>
                                      <span className={`bench-diff-status is-${file.status}`}>{diffStatusLabel[file.status]}</span>
                                      <span className="bench-diff-binary-path" title={file.path}>{file.path}</span>
                                    </li>)}
                                  </ul>
                                </details>}
                              </>}
                          </>
                          : null}
                </>}
            </>}
    </article>
  </div>
}
