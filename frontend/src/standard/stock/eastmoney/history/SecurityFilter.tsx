import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'

export function SecurityFilter({ options, selected, loading, error, retry, select, close }: {
  options: { code: string; name: string }[]; selected: string; loading: boolean; error: string; retry: () => void
  select: (code: string) => void; close: () => void
}) {
  const modal = useRef<HTMLDialogElement>(null)
  const searchInput = useRef<HTMLInputElement>(null)
  const title = useId()
  const [search, setSearch] = useState('')
  const needle = search.trim().toLocaleLowerCase()
  const visible = options.filter(option => option.code.toLocaleLowerCase().includes(needle) || option.name.toLocaleLowerCase().includes(needle))
  useLayoutEffect(() => {
    const element = modal.current
    element?.showModal()
    searchInput.current?.focus()
    return () => { if (element?.open) element.close() }
  }, [])

  return <dialog ref={modal} className="trade-filter-dialog" aria-labelledby={title}
    onClose={event => { if (!event.currentTarget.open) close() }}>
    <header className="trade-history-actions">
      <h2 id={title}>筛选证券</h2>
      <button type="button" onClick={() => modal.current?.close()}>关闭</button>
    </header>
    <input ref={searchInput} type="search" value={search} placeholder="搜索名称或代码" aria-label="搜索名称或代码"
      onChange={event => setSearch(event.currentTarget.value)} />
    {loading && <p role="status">正在读取证券选项</p>}
    {error && <p role="alert">{error}{' '}<button type="button" onClick={retry}>重试</button></p>}
    <CatalogViewport className="trade-filter-options" label="证券选项">
      <div className="trade-options-list">
        <button type="button" aria-pressed={!selected} onClick={() => select('')}>全部证券</button>
        {visible.map(option => <button key={option.code} type="button" aria-pressed={selected === option.code}
          onClick={() => select(option.code)}>{option.name || option.code}{option.name && <small>{option.code}</small>}</button>)}
      </div>
      {!loading && !error && !visible.length && <p>没有匹配的证券</p>}
    </CatalogViewport>
  </dialog>
}
