import React, { useCallback, useId, useLayoutEffect, useRef, useState } from 'react'
import { fetchClusterServiceDocs } from '@/api/services'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'

const connectionNames: Record<string, string> = { local: '本机', lan: '局域网', public: '公网' }
const examples = [['python', 'Python'], ['curl', 'curl'], ['javascript', 'JavaScript']] as const
type Language = typeof examples[number][0]

export function ServiceDocs({ entryId, onClose }: { entryId: string; onClose: () => void }) {
  const title = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const [language, setLanguage] = useState<Language>('python')
  const read = useCallback((signal: AbortSignal) => fetchClusterServiceDocs(entryId, signal), [entryId])
  const docs = useCatalogResource(read)

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => {
      if (element?.open) element.close()
    }
  }, [])

  return <dialog ref={dialog} className="services-docs" aria-labelledby={title} onClose={event => {
    if (!event.currentTarget.open) onClose()
  }}>
    <header className="services-heading">
      <h2 id={title}>OCR 使用文档</h2>
      <button type="button" onClick={() => dialog.current?.close()}>关闭</button>
    </header>
    <CatalogViewport label="文档内容">
      {docs.loading && <p role="status">正在读取文档</p>}
      {docs.error && <p role="alert">{docs.error}{' '}<button type="button" onClick={docs.retry}>重试</button></p>}
      {docs.data && <>
        <h3>连接方式</h3>
        <dl className="services-connections">
          {docs.data.connections.map(connection => <div key={`${connection.kind}:${connection.url || connection.label}`}>
            <dt>{connectionNames[connection.kind] ?? connection.label}</dt>
            <dd>{connection.url ? <code>{connection.url}</code> : '入口未配置'}</dd>
          </div>)}
        </dl>
        <h3>调用示例</h3>
        <div className="services-actions" role="group" aria-label="示例语言">
          {examples.map(([value, label]) => <button type="button" key={value} aria-pressed={value === language}
            onClick={() => setLanguage(value)}>{label}</button>)}
        </div>
        <CatalogViewport label="调用示例" className="services-example">
          <pre>{docs.data.examples[language]}</pre>
        </CatalogViewport>
      </>}
    </CatalogViewport>
  </dialog>
}
