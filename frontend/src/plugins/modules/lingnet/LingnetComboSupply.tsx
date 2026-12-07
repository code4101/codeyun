import React, { useEffect, useState } from 'react'
import type { ComboResource } from '@lingnet/combosApi'
import { OTHER, familyOrder, resourceFamilies, resourceGroups } from '@lingnet/combosPresentation'
import { formatTime } from '@lingnet/messageFormat'
import { openKey, publicKey } from '@lingnet/keywire'
import { errorMessage } from '@/api/httpErrors'
import type { ComboViewProps } from './LingnetComboMatrix'
import { useComboReorder } from './useComboReorder'
import { ComboScroll } from './ComboScroll'
import { LingnetFamilyChoice } from './LingnetComboFamilies'
import { LingnetChannelEditor } from './LingnetChannelEditor'
import { ComboModelPreview } from './ComboModelPreview'

type Editor = { id?: string; sibling?: string }

function Balance({ balance }: { balance?: ComboResource['balance'] }) {
  if (!balance) return null
  return <span data-low={Boolean(balance.low)} title={`${formatTime(balance.observed_at)} 采集`}>
    {balance.url ? <a href={balance.url} target="_blank" rel="noopener noreferrer">{balance.text}</a> : balance.text}
  </span>
}

function Phase({ value }: { value?: ComboResource['availability'] }) {
  return value && <span className="combo-phase" data-peak={value.phase === 'peak'} title={value.phase_title}>{value.phase_label}</span>
}

function channelName(item: ComboResource, provider: string) {
  const label = item.label.replace(new RegExp(`^${provider.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*[·:/-]?\\s*`, 'i'), '')
  return label || (item.kind === 'account' || item.kind === 'builtin' ? item.label : 'api')
}

export function LingnetComboSupply(props: ComboViewProps & {
  signal: AbortSignal; report: (text: string) => void; fail: (text: string) => void
}) {
  const { view, api, save, pending, active, signal, report, fail } = props
  const [editor, setEditor] = useState<Editor>()
  const [familyResource, setFamilyResource] = useState<string>()
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set())
  const drag = useComboReorder()
  const groups = resourceGroups(view.resources)
  const providers = groups.map(group => group.id)
  const order = familyOrder(view)
  const editing = view.resources.find(item => item.id === editor?.id)
  const sibling = view.resources.find(item => item.id === editor?.sibling)
  useEffect(() => {
    if (!active) { setEditor(undefined); setFamilyResource(undefined) }
  }, [active])

  function reorder(next: string[], provider?: string) {
    void save(async current => {
      if (!current.editable) return
      const groups = resourceGroups(current.resources)
      const ids = (provider ? groups.map(group => group.id) : next).flatMap(id => id === provider ? next
        : groups.find(group => group.id === id)?.items.map(item => item.id) ?? [])
      await api.reorderChannels(ids)
    })
  }

  function collapse(id: string) {
    setCollapsed(previous => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  async function copyKey(item: ComboResource) {
    if (signal.aborted || item.disabled) return
    try {
      const envelope = await api.channelKey(item.id, await publicKey())
      const key = await openKey(envelope.parts)
      signal.throwIfAborted()
      await navigator.clipboard.writeText(key)
      if (!signal.aborted) report(`已复制 ${item.supplier_label || item.label} 的 Key`)
    } catch (error) { if (!signal.aborted) fail(errorMessage(error)) }
  }

  function models(item: ComboResource) {
    const list = new Map<string, string[]>()
    for (const row of resourceFamilies(item)) {
      const group = row.enabled && view.families.includes(row.family) ? row.family : OTHER
      list.set(group, [...list.get(group) ?? [], ...row.models])
    }
    const rank = (family: string) => family === OTHER ? Infinity : order.indexOf(family)
    return [...list].sort(([a], [b]) => rank(a) - rank(b))
  }

  return <section className="combo-card" aria-label="供应">
    <header><span className="combo-label">{view.source ? `在 ${view.source} 统一保存，各设备同步` : '本机管理'}</span></header>
    <ComboScroll className="combo-scroll" axis="x" label="供应列表"><table className="combo-supply">
      <thead><tr>{['启用', '供应', 'Key', '额度', '模型'].map(title => <th key={title} scope="col">{title}</th>)}</tr></thead>
      <tbody>{groups.map(group => {
        const many = group.items.length > 1
        const groupToggle = group.toggleable && <input type="checkbox" role="switch" aria-label={`${group.label} 启用`}
          title={group.reason || '切换状态会保留正在运行的调用'} checked={!group.disabled} disabled={pending || !view.editable}
          onChange={event => {
            const enabled = event.currentTarget.checked
            void save(async () => { await api.setProviderEnabled(group.toggleProvider, enabled) })
          }} />
        const providerDrag = drag('providers', group.id, providers, pending || !view.editable, next => reorder(next))
        return <React.Fragment key={group.id}>
          {many && <tr data-provider="true" data-disabled={group.disabled} {...providerDrag}>
            <td>{groupToggle}</td><th scope="row" colSpan={2}>
              <button type="button" aria-expanded={!collapsed.has(group.id)} onClick={() => collapse(group.id)}>
                <svg className="combo-chevron" viewBox="0 0 12 12" aria-hidden="true" style={{ transform: collapsed.has(group.id) ? 'rotate(-90deg)' : undefined }}>
                  <path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>
                </svg>{group.label} <span className="combo-label">{group.items.length}</span>
              </button><Phase value={group.availability} />
            </th><td><Balance balance={group.balance} /></td><td /></tr>}
          {(!many || !collapsed.has(group.id)) && group.items.map(item => {
            const fixed = item.kind === 'account' || item.kind === 'builtin'
            const localName = item.supplier_name || channelName(item, group.label)
            const name = many ? localName : item.supplier_label || (fixed ? item.label : group.label)
            const fullName = item.supplier_label || name
            const itemToggle = item.kind !== 'account' && <input type="checkbox" role="switch" aria-label={`${fullName} 启用`}
              title={item.disabled_reason || '切换状态会保留正在运行的调用'} checked={!item.disabled} disabled={pending || !view.editable}
              onChange={event => {
                const enabled = event.currentTarget.checked
                void save(async () => { await api.setProviderEnabled(item.provider, enabled) })
              }} />
            const families = models(item)
            return <tr key={item.id} data-disabled={Boolean(item.disabled)} {...(many
              ? drag(`channels:${group.id}`, item.id, group.items.map(value => value.id), pending || !view.editable, list => reorder(list, group.id))
              : providerDrag)}>
              <td>{(!many || !group.toggleable) && itemToggle}</td><th scope="row" title={item.disabled_reason || item.id}>
                {fixed ? name : <button type="button" disabled={!view.editable} onClick={() => setEditor({ id: item.id })}>{name}</button>}
                {(!many || !group.availability) && <Phase value={item.availability} />}
              </th>
              <td>{!fixed && <button type="button" data-key aria-label={`复制 ${fullName} 的 Key`} title="双击复制 Key" disabled={Boolean(item.disabled)}
                onDoubleClick={() => void copyKey(item)} onKeyDown={event => {
                  if (event.key === 'Enter') void copyKey(item)
                }}>•••</button>}</td>
              <td><Balance balance={group.balance ? undefined : item.balance} /></td>
              <td className="combo-family-tags">{families.length ? families.map(([family, models]) =>
                <ComboModelPreview key={family} family={family} models={models} active={active && !familyResource && !editor}
                  choose={() => setFamilyResource(item.id)} />)
                : <button type="button" onClick={() => setFamilyResource(item.id)}>{item.model_catalog?.error ? '目录待核实' : '选择家族'}</button>}</td>
            </tr>
          })}
        </React.Fragment>
      })}</tbody>
    </table></ComboScroll>
    {view.editable && <button type="button" disabled={pending} onClick={() => setEditor({})}>+ 新增</button>}
    {active && familyResource && <LingnetFamilyChoice {...props} resourceId={familyResource} close={() => setFamilyResource(undefined)} />}
    {active && editor && <LingnetChannelEditor key={editing?.id || sibling?.id || 'new'} {...props} resource={editing} sibling={sibling}
      close={() => setEditor(undefined)} addKey={id => setEditor({ sibling: id })} />}
  </section>
}
