import React, { useId, useState } from 'react'
import type { LinuxDoBookSummary } from '@/api/linuxDoBooks'
import type { PdfDocumentSummary } from '@/api/pdfDocuments'
import type { SkillBookCatalog } from '@/api/skillBooks'
import { BookshelfDialog } from './BookshelfDialog'

export interface BookMetadataValues {
  title: string; author: string; startDate: string; color: string
}
export interface PdfMetadataValues extends BookMetadataValues {
  subtitle: string; translator: string; edition: string; volume: string
  filename: string; tags: string; description: string
}

interface Editing { busy: boolean; error?: string; onClose: () => void }
type PdfModel = Editing & { kind: 'pdf-metadata'; book: PdfDocumentSummary; save: (values: PdfMetadataValues) => void }
type EbookModel = Editing & { kind: 'ebook-metadata'; book: LinuxDoBookSummary; save: (values: BookMetadataValues) => void }
type SkillModel = Editing & { kind: 'skill-metadata'; book: SkillBookCatalog; save: (format: string, date: string) => void }
export type MetadataDialogModel = PdfModel | EbookModel | SkillModel

export function BookshelfMetadataDialog({ model }: { model: MetadataDialogModel }) {
  if (model.kind === 'pdf-metadata') return <PdfMetadata key={model.book.id} {...model} />
  if (model.kind === 'ebook-metadata') return <EbookMetadata key={model.book.id} {...model} />
  return <SkillMetadata key={model.book.asset_id} {...model} />
}

const dateHint = 'YYYY / YYYY-MM / YYYY-MM-DD'
type TextField<T> = { key: keyof T; label: string; length?: number; placeholder?: string }
const bookFields: TextField<BookMetadataValues>[] = [
  { key: 'title', label: '书名', length: 80 }, { key: 'author', label: '作者', length: 60 },
  { key: 'startDate', label: '起始时间', length: 10, placeholder: dateHint },
]
const pdfFields: TextField<PdfMetadataValues>[] = [
  ...bookFields,
  { key: 'subtitle', label: '副标题', length: 120 }, { key: 'translator', label: '译者', length: 60 },
  { key: 'edition', label: '版本', length: 60, placeholder: '例如：第 3 版' },
  { key: 'volume', label: '卷册', length: 60, placeholder: '例如：上册' },
  { key: 'filename', label: '显示文件名', length: 512 },
]
const ebookFields = bookFields.map(field => ({
  ...field, length: field.key === 'title' ? 240 : field.key === 'author' ? 160 : field.length,
}))

function TextFields<T extends { [K in keyof T]: string }>({ fields, values, update }: {
  fields: TextField<T>[]; values: T; update: <K extends keyof T>(key: K, value: T[K]) => void
}) {
  return <>{fields.map(({ key, label, length, placeholder }) => <label key={String(key)}>
    {label}<input value={values[key]} maxLength={length} placeholder={placeholder} autoComplete="off"
      onChange={event => update(key, event.currentTarget.value as T[typeof key])} />
  </label>)}</>
}

function SpineColor({ value, reset, change }: { value: string; reset: string; change: (value: string) => void }) {
  return <div className="bookshelf-dialog-field">
    <label>书脊颜色<input type="color" value={/^#[\da-f]{6}$/i.test(value) ? value : '#294f6d'}
      onChange={event => change(event.currentTarget.value)} /></label>
    <button type="button" onClick={() => change(reset)}>{reset ? '恢复默认' : '自动取色'}</button>
  </div>
}

function MetadataForm({ title, width, busy, error, onClose, canSave, submit, children }: Editing & {
  title: string; width: number; canSave: boolean; submit: () => void; children: React.ReactNode
}) {
  const id = useId()
  return <BookshelfDialog title={title} width={width} busy={busy} error={error} onClose={onClose} actions={<>
    <button type="button" disabled={busy} onClick={onClose}>取消</button>
    <button type="submit" form={id} className="primary" disabled={busy || !canSave}>{busy ? '保存中…' : '保存'}</button>
  </>}>
    <form id={id} className="bookshelf-dialog-form bookshelf-metadata-form" onSubmit={event => {
      event.preventDefault()
      if (!busy && canSave) submit()
    }}>{children}</form>
  </BookshelfDialog>
}

function PdfMetadata({ book, save, ...dialog }: PdfModel) {
  const [values, setValues] = useState<PdfMetadataValues>(() => ({
    title: book.display_title ?? '', author: book.display_author ?? '', startDate: book.start_date ?? '',
    subtitle: book.display_subtitle ?? '', translator: book.display_translator ?? '', edition: book.display_edition ?? '',
    volume: book.display_volume ?? '', filename: book.title ?? '', tags: (book.tags ?? []).join('，'),
    description: book.description ?? '', color: book.appearance?.cover_color_override ?? '',
  }))
  const update = (key: keyof PdfMetadataValues, value: string) => setValues(old => ({ ...old, [key]: value }))
  return <MetadataForm title="编辑图书元数据" width={560} {...dialog} canSave={Boolean(values.title.trim())} submit={() => save(values)}>
    <TextFields fields={pdfFields} values={values} update={update} />
    <label>原始导入名<input disabled value={book.imported_filename ?? ''} title="仅用于追溯导入来源" /></label>
    <label>标签<input value={values.tags} placeholder="使用逗号分隔" onChange={event => update('tags', event.currentTarget.value)} /></label>
    <label>简介<textarea rows={2} maxLength={4000} value={values.description} onChange={event => update('description', event.currentTarget.value)} /></label>
    <SpineColor value={values.color} reset="" change={value => update('color', value)} />
  </MetadataForm>
}

function EbookMetadata({ book, save, ...dialog }: EbookModel) {
  const [values, setValues] = useState<BookMetadataValues>(() => ({
    title: book.title ?? '', author: book.author ?? '', startDate: book.start_date ?? '', color: book.cover_color ?? '',
  }))
  const update = (key: keyof BookMetadataValues, value: string) => setValues(old => ({ ...old, [key]: value }))
  return <MetadataForm title="编辑动态书本元数据" width={440} {...dialog}
    canSave={Boolean(values.title.trim())} submit={() => save(values)}>
    <TextFields fields={ebookFields} values={values} update={update} />
    <SpineColor value={values.color} reset="#294f6d" change={value => update('color', value)} />
  </MetadataForm>
}

function SkillMetadata({ book, save, ...dialog }: SkillModel) {
  const [format, setFormat] = useState(book.page_format ?? 'A4')
  const [date, setDate] = useState(book.start_date ?? '')
  const options = book.page_format_options ?? []
  return <MetadataForm title="编辑动态书本元数据" width={440} {...dialog} canSave={Boolean(format)} submit={() => save(format, date)}>
    <label>纸张规格<select value={format} onChange={event => setFormat(event.currentTarget.value)}>
      {!options.some(option => option.value === format) && <option value={format}>{format}</option>}
      {options.map(option => <option key={option.value} value={option.value}>
        {option.label}（{option.width_mm} × {option.height_mm} mm）
      </option>)}
    </select></label>
    <label>起始时间<input maxLength={10} placeholder={dateHint} value={date}
      onChange={event => setDate(event.currentTarget.value)} /></label>
  </MetadataForm>
}
