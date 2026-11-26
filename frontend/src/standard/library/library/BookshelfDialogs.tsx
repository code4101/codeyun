import React, { useId, useState } from 'react'
import type { LibraryFolder, PdfLibraryBookshelf } from '@/api/pdfDocuments'
import type { OfflineDownloadTarget } from '@/features/reader/offline/download'
import { BookshelfDialog } from './BookshelfDialog'
import { OfflineBookDownload } from './OfflineBookDownload'
import { BookshelfMetadataDialog, type MetadataDialogModel } from './BookshelfMetadataDialogs'
import { BookshelfShareDialog, type ShareDialogModel } from './BookshelfShareDialog'

export type ArticleReadingMode = 'scroll' | 'paginated'
export type ArticleReadingModeOverride = ArticleReadingMode | 'inherit'
export interface FolderSettings {
  name: string
  color: string
  minThickness?: number
  fixedThickness?: number
}
export interface ShelfSettings {
  name: string
  readingMode: ArticleReadingMode
  pageTarget: number
}

interface Closable {
  onClose: () => void
}
interface Saving extends Closable {
  busy: boolean
  error?: string
}
type DeleteBookModel = Saving & {
  kind: 'delete'; title: string; shelf: string; canDeleteOriginal: boolean
  removeReference: () => void; removeOriginal: () => void
}
type CopyBookModel = Saving & {
  kind: 'copy'; shelves: Array<{ id: string; name: string }>; save: (shelf: string, notes: boolean) => void
}
type FolderContentsModel = Saving & {
  kind: 'folder'; name: string
  items: Array<{ id: string; title: string; open: (event: MouseEvent) => void; takeOut?: () => void }>
  remove?: () => void
}
type FolderSettingsModel = Saving & {
  kind: 'folder-settings'; folder: LibraryFolder; save: (settings: FolderSettings) => void
}
type ShelfSettingsModel = Saving & {
  kind: 'shelf-settings'; shelf: PdfLibraryBookshelf; save: (settings: ShelfSettings) => void
}
type CreateShelfModel = Saving & { kind: 'create-shelf'; save: (name: string) => void }
type CreateFolderModel = Saving & { kind: 'create-folder'; save: (name: string) => void }
type ConfirmCollectionModel = Saving & {
  kind: 'confirm-collection'; title: string; description: string; caption: string; confirm: () => void
}
type ReadingSettingsModel = Saving & {
  kind: 'reading-settings'; title: string; mode: ArticleReadingModeOverride; save: (mode: ArticleReadingModeOverride) => void
}

export type BookshelfDialogModel = (Closable & { kind: 'offline'; target: OfflineDownloadTarget })
  | DeleteBookModel | CopyBookModel | FolderContentsModel | FolderSettingsModel | ShelfSettingsModel | ReadingSettingsModel | CreateShelfModel
  | CreateFolderModel | ConfirmCollectionModel | MetadataDialogModel | ShareDialogModel

export function BookshelfDialogs({ dialogs }: { dialogs: BookshelfDialogModel[] }) {
  return <>{dialogs.map(model => {
    switch (model.kind) {
      case 'offline': return <OfflineBookDownload key={`offline-${model.target.kind}-${model.target.id}`} {...model} />
      case 'delete': return <DeleteBook key={model.kind} {...model} />
      case 'copy': return <CopyBook key={model.kind} {...model} />
      case 'folder': return <FolderContents key={model.kind} {...model} />
      case 'folder-settings': return <EditFolder key={`folder-settings-${model.folder.id}`} {...model} />
      case 'shelf-settings': return <EditShelf key={`shelf-settings-${model.shelf.id}`} {...model} />
      case 'create-shelf': return <CreateCollection key={model.kind} {...model} />
      case 'create-folder': return <CreateCollection key={model.kind} {...model} />
      case 'confirm-collection': return <ConfirmCollection key={model.title} {...model} />
      case 'reading-settings': return <EditReading key={model.kind} {...model} />
      case 'shelf-share': return <BookshelfShareDialog key={`share-${model.shelf.id}`} {...model} />
      case 'pdf-metadata':
      case 'ebook-metadata':
      case 'skill-metadata': return <BookshelfMetadataDialog key={model.kind} model={model} />
    }
  })}</>
}

function FormActions({ id, busy, onClose, caption = '保存', disabled }: Saving & {
  id: string; caption?: string; disabled?: boolean
}) {
  return <>
    <button type="button" disabled={busy} onClick={onClose}>取消</button>
    <button type="submit" form={id} className="primary" disabled={busy || disabled}>
      {busy ? `${caption}中…` : caption}
    </button>
  </>
}

function DeleteBook({ title, shelf, canDeleteOriginal, busy, error, onClose, removeReference, removeOriginal }: DeleteBookModel) {
  return <BookshelfDialog title="删除图书" width={520} busy={busy} error={error} onClose={onClose} actions={<>
    <button type="button" disabled={busy} onClick={onClose}>取消</button>
    <button type="button" disabled={busy} onClick={removeReference}>删除引用</button>
    <button type="button" className="danger" disabled={busy || !canDeleteOriginal} onClick={removeOriginal}>删除原文件</button>
  </>}>
    <div className="bookshelf-dialog-list">
      <strong>《{title}》</strong>
      <p><strong>删除引用</strong>　只从书柜“{shelf}”移除这本书。原文件、原拥有者的数据和笔记均保留。</p>
      <p><strong>删除原文件</strong>　{canDeleteOriginal
        ? '永久删除图书资源，同时删除所有书柜引用、阅读进度、笔记和分享权限。'
        : '仅图书资源所有者可以删除原文件。'}</p>
    </div>
  </BookshelfDialog>
}

function CopyBook({ shelves, busy, error, onClose, save }: CopyBookModel) {
  const id = useId()
  const [target, setTarget] = useState(shelves[0]?.id ?? '')
  const [notes, setNotes] = useState(true)
  const valid = shelves.some(shelf => shelf.id === target)
  return <BookshelfDialog title="复制到我的书柜" width={420} busy={busy} error={error} onClose={onClose}
    actions={<FormActions id={id} busy={busy} onClose={onClose} caption="复制" disabled={!valid} />}>
    <form id={id} className="bookshelf-dialog-form" onSubmit={event => {
      event.preventDefault()
      if (!busy && valid) save(target, notes)
    }}>
      <label>目标书柜<select value={target} onChange={event => setTarget(event.currentTarget.value)}>
        {shelves.map(shelf => <option key={shelf.id} value={shelf.id}>{shelf.name}</option>)}
      </select></label>
      <label><input type="checkbox" checked={notes} onChange={event => setNotes(event.currentTarget.checked)} />
        同时复制原书主人的笔记快照</label>
      <small>复制后成为你的独立藏书。原分享撤销后仍可阅读，笔记也停止同步。</small>
    </form>
  </BookshelfDialog>
}

function FolderContents({ name, items, remove, busy, error, onClose }: FolderContentsModel) {
  const [confirm, setConfirm] = useState(false)
  const confirming = confirm && Boolean(remove)
  return <BookshelfDialog title={confirming ? '删除资料夹' : name} width={620} busy={busy} error={error}
    onClose={confirming ? () => setConfirm(false) : onClose} actions={confirming ? <>
      <button type="button" disabled={busy} onClick={() => setConfirm(false)}>取消</button>
      <button type="button" className="danger" disabled={busy} onClick={remove}>确认删除</button>
    </> : <>
      {remove && <button type="button" className="danger" onClick={() => setConfirm(true)}>删除空资料夹</button>}
      <button type="button" onClick={onClose}>关闭</button>
    </>}>
    {confirming ? <p>确定删除空资料夹“{name}”？</p> : items.length
      ? <div className="bookshelf-dialog-list">{items.map(item => <div className="bookshelf-dialog-book" key={item.id}>
        <button type="button" disabled={busy} onClick={event => item.open(event.nativeEvent)}>{item.title}</button>
        {item.takeOut && <button type="button" disabled={busy} onClick={item.takeOut}>取出到当前书层</button>}
      </div>)}</div> : <p>空资料夹</p>}
  </BookshelfDialog>
}

function EditFolder({ folder, busy, error, onClose, save }: FolderSettingsModel) {
  const id = useId()
  const [name, setName] = useState(folder.name)
  const [color, setColor] = useState(folder.color_override ?? '')
  const [minThickness, setMin] = useState(folder.min_thickness_mm?.toString() ?? '')
  const [fixedThickness, setFixed] = useState(folder.fixed_thickness_mm?.toString() ?? '')
  return <BookshelfDialog title="资料夹设置" width={440} busy={busy} error={error} onClose={onClose}
    actions={<FormActions id={id} busy={busy} onClose={onClose} disabled={!name.trim()} />}>
    <form id={id} className="bookshelf-dialog-form" onSubmit={event => {
      event.preventDefault()
      if (busy || !name.trim()) return
      save({ name, color, minThickness: minThickness ? Number(minThickness) : undefined,
        fixedThickness: fixedThickness ? Number(fixedThickness) : undefined })
    }}>
      <label>名称<input value={name} onChange={event => setName(event.currentTarget.value)} required /></label>
      <div className="bookshelf-dialog-field"><label>颜色<input type="color"
        value={/^#[\da-f]{6}$/i.test(color) ? color : '#536b83'}
        onChange={event => setColor(event.currentTarget.value)} /></label>
      <button type="button" onClick={() => setColor('')}>恢复默认</button></div>
      <label>最小厚度（毫米）<input type="number" min=".1" max="200" step="any" value={minThickness}
        onChange={event => setMin(event.currentTarget.value)} /></label>
      <div className="bookshelf-dialog-field"><label>固定厚度（毫米）<input type="number" min=".1" max="200" step="any"
        value={fixedThickness} onChange={event => setFixed(event.currentTarget.value)} /></label>
        <button type="button" onClick={() => setFixed('')}>按内容自动</button></div>
    </form>
  </BookshelfDialog>
}

function ReadingModeOptions<T extends ArticleReadingModeOverride>({ name, label, value, modes, onChange }: {
  name: string; label: string; value: T; modes: readonly T[]; onChange: (value: T) => void
}) {
  const labels = { inherit: '跟随书柜', scroll: '连续滚动', paginated: '翻页' }
  return <fieldset><legend>{label}</legend>
    {modes.map(mode => <label key={mode}><input type="radio" name={name} value={mode}
      checked={value === mode} onChange={() => onChange(mode)} />{labels[mode]}</label>)}</fieldset>
}

function EditShelf({ shelf, busy, error, onClose, save }: ShelfSettingsModel) {
  const id = useId()
  const [name, setName] = useState(shelf.name)
  const [mode, setMode] = useState<ArticleReadingMode>(shelf.article_reading_mode || 'scroll')
  const [pageTarget, setPageTarget] = useState(String(shelf.logical_page_target_characters || 1600))
  return <BookshelfDialog title="书柜设置" width={420} busy={busy} error={error} onClose={onClose}
    actions={<FormActions id={id} busy={busy} onClose={onClose} disabled={!name.trim()} />}>
    <form id={id} className="bookshelf-dialog-form" onSubmit={event => {
      event.preventDefault()
      if (!busy && name.trim()) save({ name, readingMode: mode, pageTarget: Number(pageTarget) || 1600 })
    }}>
      <label>名称<input value={name} maxLength={80} onChange={event => setName(event.currentTarget.value)} required /></label>
      <ReadingModeOptions<ArticleReadingMode> name={`${id}-mode`} label="默认阅读方式" value={mode}
        modes={['scroll', 'paginated']} onChange={setMode} />
      {mode === 'paginated' && <label>每页目标字数<input type="number" min="500" max="5000" step="1"
        value={pageTarget} onChange={event => setPageTarget(event.currentTarget.value)} required /></label>}
    </form>
  </BookshelfDialog>
}

function CreateCollection({ kind, busy, error, onClose, save }: CreateShelfModel | CreateFolderModel) {
  const id = useId()
  const folder = kind === 'create-folder'
  const [name, setName] = useState(folder ? '资料夹' : '')
  return <BookshelfDialog title={folder ? '新建资料夹' : '新建书柜'} width={420} busy={busy} error={error} onClose={onClose}
    actions={<FormActions id={id} busy={busy} onClose={onClose} disabled={!name.trim()} caption="新建" />}>
    <form id={id} className="bookshelf-dialog-form" onSubmit={event => {
      event.preventDefault()
      if (!busy && name.trim()) save(name)
    }}>
      {folder && <p>资料夹用于收纳较薄的一批文件。</p>}
      <label>名称<input value={name} maxLength={80} onChange={event => setName(event.currentTarget.value)} required /></label>
    </form>
  </BookshelfDialog>
}

function ConfirmCollection({ title, description, caption, confirm, busy, error, onClose }: ConfirmCollectionModel) {
  return <BookshelfDialog title={title} width={440} busy={busy} error={error} onClose={onClose} actions={<>
    <button type="button" disabled={busy} onClick={onClose}>取消</button>
    <button type="button" className="danger" disabled={busy} onClick={confirm}>{caption}</button>
  </>}>
    <p>{description}</p>
  </BookshelfDialog>
}

function EditReading({ title, mode: initialMode, busy, error, onClose, save }: ReadingSettingsModel) {
  const id = useId()
  const [mode, setMode] = useState(initialMode)
  return <BookshelfDialog title={`阅读方式 · ${title}`} width={440} busy={busy} error={error} onClose={onClose}
    actions={<FormActions id={id} busy={busy} onClose={onClose} />}>
    <form id={id} className="bookshelf-dialog-form" onSubmit={event => {
      event.preventDefault()
      if (!busy) save(mode)
    }}>
      <ReadingModeOptions name={`${id}-mode`} label="阅读方式" value={mode}
        modes={['inherit', 'scroll', 'paginated']} onChange={setMode} />
    </form>
  </BookshelfDialog>
}
