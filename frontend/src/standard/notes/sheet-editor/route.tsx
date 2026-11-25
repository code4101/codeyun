import React, { useRef, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { NoteSheetGrid } from '../components/NoteSheetGrid'
import type { NoteSheetGridHandle } from '../components/noteSheetGridContract'
import { useSheetFlushGuard } from '../components/useSheetFlushGuard'
import { normalizeWorkbookView } from '../workbook-view/workbookTarget'
import '../sheets-manager/workbookWorkspace.css'

export default function SheetEditorRoute(services: ReactRouteServices) {
  const { account, route } = services
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const id = Number(route.params.sheetId)
  if (!token) return null
  if (!Number.isInteger(id) || id < 1) return <main className="react-sheet-editor">
    <p role="alert">工作表地址无效</p>
    <a href={services.navigation.resolve('/notes/sheets')}>返回星云表格</a>
  </main>
  return <SheetEditor key={`${account.getGeneration()}:${id}`} services={services} id={id} />
}

function SheetEditor({ services, id }: { services: ReactRouteServices; id: number }) {
  const { navigation, route } = services
  const grid = useRef<NoteSheetGridHandle>(null)
  const [error, setError] = useState('')
  const [title, setTitle] = useState('')
  const [missing, setMissing] = useState(false)
  useSheetFlushGuard(navigation, grid, setError)
  return <main className="react-sheet-editor">
    <header>
      <button type="button" onClick={() => navigation.push('/notes/sheets')}>返回星云表格</button>
      {title && <strong>{title}</strong>}
    </header>
    {error && <p role="alert" className="sheet-workspace-error">{error}</p>}
    {!missing && <NoteSheetGrid ref={grid} services={services} sheetId={id}
      initialWorkspaceView={normalizeWorkbookView(route.query.view ?? route.query.mode ?? route.query.sheetView)}
      onMissing={() => { setMissing(true); setError('表格不存在或已删除') }}
      onLoadError={detail => setError(detail.message || (detail.status === 403 ? '没有访问该工作表的权限' : '加载工作表失败'))}
      onSheetSync={sheet => { setTitle(sheet.title); setError('') }} />}
  </main>
}
