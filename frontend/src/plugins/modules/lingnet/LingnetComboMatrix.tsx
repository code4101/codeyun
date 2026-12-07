import React, { useEffect, useState } from 'react'
import type { CombosView, Harness } from '@lingnet/combosApi'
import { FAMILY, chosenChannels, familyOf, familyOrder, isFamily, matrixGroups, orderBy } from '@lingnet/combosPresentation'
import type { LingnetHostApi } from './lingnetHostApi'
import type { SaveCombo } from './useLingnetCombos'
import { useComboReorder } from './useComboReorder'
import { ComboScroll } from './ComboScroll'
import { LingnetComboDialog } from './LingnetComboDialog'
import { LingnetComboCell } from './LingnetComboCell'
import { LingnetFamilyCatalog, LingnetFamilyChoice, LingnetAddComboRow } from './LingnetComboFamilies'

export type ComboViewProps = {
  view: CombosView; api: LingnetHostApi; save: SaveCombo; pending: boolean; active: boolean
}
type Popup = { type: 'families' | 'add' } | { type: 'catalog'; family: string }
  | { type: 'cell'; model: string; harness: Harness; address: string }

const protocols: Record<string, string> = { openai: 'OpenAI', anthropic: 'Anthropic', gemini: 'Gemini' }
function matrixColumn(index: number) {
  let label = ''
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) label = String.fromCharCode(65 + (n - 1) % 26) + label
  return label
}

export function LingnetComboMatrix(props: ComboViewProps & { report: (text: string) => void; fail: (text: string) => void }) {
  const { view, api, save, pending, active } = props
  const [popup, setPopup] = useState<Popup>()
  const drag = useComboReorder()
  const groups = matrixGroups(view)
  const harnesses = orderBy(view.harnesses.filter(harness => harness.installed), view.layout?.harnesses ?? [], harness => harness.id)
  const close = () => setPopup(undefined)
  useEffect(() => { if (!active) setPopup(undefined) }, [active])

  function reorder(slot: 'rows' | 'harnesses', list: string[]) {
    void save(async current => {
      await api.setComboLayout(slot, [...list, ...(current.layout?.[slot] ?? []).filter(value => !list.includes(value))])
    })
  }

  return <section className="combo-card" aria-label="搭配">
    <header><h3>搭配</h3><button type="button" onClick={() => setPopup({ type: 'families' })}>
      模型家族 {view.families.length}/{familyOrder(view).length}
    </button></header>
    <ComboScroll className="combo-scroll" axis="x" label="模型搭配表">
      <table className="combo-matrix">
        <thead>
          {/* 列字母单独一格，和下面的标题、数据一样落在网格里 */}
          <tr className="combo-coord-row">
            <th scope="col" className="combo-corner" aria-hidden="true" />
            <th scope="col">A</th>
            {harnesses.map((harness, column) => <th key={harness.id} scope="col">{matrixColumn(column + 1)}</th>)}
          </tr>
          <tr>
            <th scope="col" className="combo-corner" aria-hidden="true" />
            <th scope="col" className="combo-model-head">模型</th>
            {harnesses.map((harness, column) => {
              const families = groups.filter(group => (view.served[harness.id] ?? []).some(model => familyOf(model) === group.family))
              return <th key={harness.id} scope="col" className="combo-harness-head" {...drag('harnesses', harness.id, harnesses.map(item => item.id), pending, list => reorder('harnesses', list))}>
                <span title={[harness.version, harness.path, harness.protocols.map(protocol => protocols[protocol] ?? protocol).join(' / ')].filter(Boolean).join('\n')}>
                  {harness.label}
                </span>
                <select aria-label={`${harness.label} 默认家族`} value={view.harness_families[harness.id] ?? ''} disabled={pending || !families.length}
                  onChange={event => {
                    const family = event.currentTarget.value
                    void save(async () => { await api.setHarnessFamily(harness.id, family) })
                  }}>
                  <option value="" disabled>选择家族</option>
                  {families.map(group => <option key={group.family} value={group.family}>{group.family}</option>)}
                </select>
              </th>
            })}
          </tr>
        </thead>
        <tbody>
          {groups.flatMap(group => [FAMILY + group.family, ...group.items].map(model => ({ group, model }))).map(({ group, model }, index) => {
            const family = isFamily(model)
            const ids = family ? groups.map(item => FAMILY + item.family) : group.items
            const row = index + 1
            return <tr key={model} data-family={family}>
              <th scope="row" className="combo-row-number" title="拖动排序" {...drag('rows', model, ids, pending, list => reorder('rows', list))}>{row}</th>
              <th scope="row" className="combo-model-cell" {...drag('rows', model, ids, pending, list => reorder('rows', list))}>
                {family ? <button type="button" onClick={() => setPopup({ type: 'catalog', family: group.family })}>{group.family}</button> : model}
                {(!family || view.routes[model]) && <button type="button" className="combo-remove" aria-label={`移除 ${model}`} disabled={pending} onClick={() => {
                  if (window.confirm(family ? `清空 ${group.family} 家族行的配置？` : `去掉 ${model} 这一行？之后沿用家族配置。`)) {
                    void save(async () => { await api.deleteRoute(model) })
                  }
                }}>×</button>}
              </th>
              {harnesses.map((harness, column) => {
                const address = `${matrixColumn(column + 1)}${row}`
                const ids = chosenChannels(view, model, harness.id)
                const options = view.options[model]?.[harness.id] ?? []
                const inherited = !family && !ids.length
                  ? chosenChannels(view, FAMILY + group.family, harness.id).filter(id => options.some(option => option.resource === id)) : []
                const labels = (ids.length ? ids : inherited).map(id => {
                  const resource = view.resources.find(item => item.id === id)
                  return resource?.supplier_label ?? resource?.label ?? id
                })
                return <td key={harness.id}><button type="button" className="combo-cell" data-inherited={Boolean(inherited.length)}
                  aria-label={`${model} · ${harness.label} · ${address}`} onClick={() => setPopup({ type: 'cell', model, harness, address })}>
                  {labels.length ? <ol>{labels.map((label, index) => <li key={index}>{label}</li>)}</ol>
                    : options.some(option => option.status === 'ok')
                      ? <span className="combo-cell-add">+</span> : <span className="combo-cell-none">—</span>}
                </button></td>
              })}
            </tr>
          })}
        </tbody>
      </table>
    </ComboScroll>
    <button type="button" disabled={pending} onClick={() => setPopup({ type: 'add' })}>+ 家族或单配模型</button>
    {active && popup?.type === 'families' && <LingnetFamilyChoice {...props} close={close} />}
    {active && popup?.type === 'catalog' && <LingnetFamilyCatalog {...props} family={popup.family} close={close} />}
    {active && popup?.type === 'add' && <LingnetComboDialog title="家族或单配模型" close={close}>
      <LingnetAddComboRow {...props} close={close} />
    </LingnetComboDialog>}
    {active && popup?.type === 'cell' && <LingnetComboCell {...props} {...popup} close={close} />}
  </section>
}
