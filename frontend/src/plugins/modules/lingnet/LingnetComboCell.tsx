import React from 'react'
import type { ComboOption, CombosView, Harness } from '@lingnet/combosApi'
import { FAMILY, chosenChannels, familyOf, isFamily, verificationLabel } from '@lingnet/combosPresentation'
import { canonicalModel } from '@lingnet/modelAliases'
import type { ComboViewProps } from './LingnetComboMatrix'
import { LingnetComboDialog } from './LingnetComboDialog'
import { useComboReorder } from './useComboReorder'
import { ComboScroll } from './ComboScroll'

function concreteModel(view: CombosView, model: string, harness: string, resource: string) {
  const known = view.options[model]?.[harness]?.find(option => option.resource === resource)?.verification_model
  if (known || !isFamily(model)) return known || model
  const models = view.resources.find(item => item.id === resource)?.models ?? []
  return view.family_models[model.slice(1)]?.find(item => item.enabled && models.some(raw => canonicalModel(raw) === item.id))?.id
}

export function LingnetComboCell({ view, api, save, pending, model, harness, address, close, report, fail }: ComboViewProps & {
  model: string; harness: Harness; address: string; close: () => void; report: (text: string) => void; fail: (text: string) => void
}) {
  const drag = useComboReorder()
  const chosen = chosenChannels(view, model, harness.id)
  const opts = view.options[model]?.[harness.id] ?? []
  const supply = new Map(view.resources.map((row, index) => [row.id, { label: row.supplier_label ?? row.label, rank: index }]))
  const optionRank = (option: ComboOption) => supply.get(option.resource)?.rank ?? supply.size
  const options: ComboOption[] = [...chosen.map(resource => opts.find(option => option.resource === resource) ?? { resource, status: 'missing' as const }),
    ...opts.filter(option => option.status === 'ok' && !chosen.includes(option.resource)).sort((a, b) => optionRank(a) - optionRank(b))]
  const inherited = !isFamily(model) && !chosen.length && chosenChannels(view, FAMILY + familyOf(model), harness.id)
    .some(resource => opts.some(option => option.resource === resource))

  function update(view: CombosView, ids: string[]) {
    const cells = { ...view.routes[model]?.cells, [harness.id]: ids }
    return api.saveRoute(model, { cells: Object.fromEntries(Object.entries(cells).filter(([, ids]) => ids.length)) })
  }

  function toggle(resource: string, enabled: boolean) {
    void save(async current => {
      const previous = chosenChannels(current, model, harness.id)
      const option = current.options[model]?.[harness.id]?.find(item => item.resource === resource)
      if (enabled && option?.verification !== 'passed') {
        const concrete = concreteModel(current, model, harness.id, resource)
        if (!concrete) throw new Error('该供应没有这个家族的可测试模型')
        const result = await api.tryCombo(concrete, harness.id, resource)
        if (!result.ok) throw new Error(result.detail || '验证未通过')
      }
      await update(current, enabled ? [...new Set([...previous, resource])] : previous.filter(id => id !== resource))
    })
  }

  function verify(resource: string) {
    void save(async current => {
      const concrete = concreteModel(current, model, harness.id, resource)
      if (!concrete) throw new Error('没有可测试的具体模型')
      const result = await api.tryCombo(concrete, harness.id, resource, true)
      if (!result.ok) throw new Error(`不能用：${result.detail.slice(0, 200)}`)
      return `${harness.label} + ${supply.get(resource)?.label ?? resource} 能用，${result.seconds} 秒`
    })
  }

  return <LingnetComboDialog title={`${address} · ${isFamily(model) ? model.slice(1) : model} · ${harness.label}`} close={close}>
    {!options.length && <p>暂无可用供应商</p>}
    {chosen.length > 1 && <p>拖动排序，优先使用排在前面的供应商</p>}
    {inherited && <p>未选择时沿用 {familyOf(model)} 的供应商</p>}
    <ComboScroll className="combo-option-list">{options.map(option => {
      const id = option.resource, selected = chosen.includes(id), state = verificationLabel(option)
      return <div className="combo-option" key={id} {...drag(address, id, chosen, pending || !selected, ids => {
        void save(async current => { await update(current, ids) })
      })}>
        <label><input type="checkbox" checked={selected} disabled={pending || (!selected && option.verification === 'incompatible')}
          onChange={event => toggle(id, event.currentTarget.checked)} />{supply.get(id)?.label ?? id}</label>
        <button type="button" disabled={pending || option.status !== 'ok' || option.verification === 'testing'}
          data-passed={option.verification === 'passed'} title={option.verification_reason || option.verification_model}
          onClick={() => { if (option.verification !== 'passed') verify(id) }}
          onDoubleClick={() => { if (option.verification === 'passed') verify(id) }}
          onKeyDown={event => { if (option.verification === 'passed' && event.key === 'Enter') verify(id) }}>{state}</button>
      </div>
    })}</ComboScroll>
    {!isFamily(model) && chosen.length > 0 && <button type="button" onClick={() => {
      void navigator.clipboard.writeText(`${view.cli} combo run ${model} --harness ${harness.id}${harness.group === 'api' ? ' -- <你的命令>' : ''}`)
        .then(() => report('启动命令已复制'), () => fail('复制失败'))
    }}>复制启动命令</button>}
  </LingnetComboDialog>
}
