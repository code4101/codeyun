import React, { lazy, Suspense, useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import { PlateEditor } from '@/components/rich-text/PlateEditor'
import type { createNodeDetailsController } from './nodeDetailsController'
import './nodeDetailsPanel.css'

const LinkedEditor = lazy(() => import('@/features/notes/components/NoteDocumentEditor')
  .then(module => ({ default: module.NoteDocumentEditor })))

export function NodeDetailsPanel({ controller }: { controller: ReturnType<typeof createNodeDetailsController> }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const root = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => { if (root.current) controller.mount(root.current) }, [controller])

  const { node, body, documentId, editing, pendingShown, pendingActive } = view
  const inline = body.kind === 'inline'
  return <div ref={root} className="node-details" onDoubleClick={event => void controller.readingDblclick(event.nativeEvent)}
    onPointerEnter={controller.watchFrames}>
    {view.switchError && <p role="alert">{view.switchError}</p>}
    {view.readOnlyReason && <p className="details-readonly-reason" role="status">{view.readOnlyReason}</p>}
    {!!node?.writers?.length && <p className="details-writers" role="status">{node.writers.join('、')} 在写正文</p>}
    {node?.lockedBy && body.kind !== 'linked' && <p>{node.lockedBy} 正在编辑此对象</p>}
    <div className="linked-slot" style={pendingShown ? { display: 'none' } : undefined}>
      {view.linkedNeeded && <div className="linked-document" style={documentId ? undefined : { display: 'none' }}>
        <Suspense fallback={null}>
          <LinkedEditor ref={controller.setLinked} documentRef={documentId} reading={!editing} readonly={!view.graphWritable}
            compact onState={controller.setLinkedState} onLoaded={controller.documentLoaded} />
        </Suspense>
      </div>}
    </div>
    {node && body.kind === 'unresolved' && <div className="document-start" role="status">
      <p>导入的正文文档未能恢复{body.originId ? `（原文档 #${body.originId}）` : ''}，未与本地任何文档绑定。</p>
    </div>}
    {view.pendingFailed
      ? <p className="pending-failed" role="alert">未保存 · <button type="button" onClick={controller.retryPending}>重试</button></p>
      : pendingActive && view.pendingStatus === 'retrying' && <p className="pending-retrying" role="status">网络波动，正在自动重试保存…</p>}
    {view.inlineNeeded && <div className="inline-slot" style={node && (pendingShown || inline) ? undefined : { display: 'none' }}>
      <PlateEditor ref={controller.setPlate} modelValue={view.content}
        contentKey={pendingShown ? `${node?.id}:pending` : inline ? node?.id ?? '' : ''}
        readOnly={!editing || (pendingShown ? !pendingActive || !view.graphWritable : !inline || !view.canEditGraph)}
        onScopedChange={controller.inlineChange} />
    </div>}
  </div>
}
