import React from 'react'
import type { DeviceDuplicateFilterRule, DeviceDuplicateRule } from '@/api/deviceFiles'
import { defaults, matches, normalizeMinimum, readyFilters, ruleFields, sortModes, sources, type DuplicateSettings } from './duplicateSettings'

interface Props {
  settings: DuplicateSettings
  update: (changes: Partial<DuplicateSettings>) => void
  busy: boolean
  analyze: () => void
}

export function DuplicateControls({ settings, update, busy, analyze }: Props) {
  const { rules, filterRules, sortMode, source, minSizeMb } = settings
  function updateFilter(index: number, changes: Partial<DeviceDuplicateFilterRule>) {
    update({ filterRules: filterRules.map((rule, position) => position === index ? { ...rule, ...changes } : rule) })
  }
  return <section className="duplicate-toolbar" aria-label="重复文件分析设置">
    <fieldset>
      <legend>判重规则</legend>
      {Object.entries(ruleFields).map(([key, label]) => {
        const rule = key as DeviceDuplicateRule
        return <label key={rule}><input type="checkbox" checked={rules.includes(rule)} disabled={rule === 'size'}
          onChange={event => update({ rules: event.target.checked ? [...rules, rule] : rules.filter(field => field !== rule) })} />{label}</label>
      })}
    </fieldset>
    <label>最小大小（MB） <input type="number" min="0" max="1048576" value={minSizeMb}
      onChange={event => update({ minSizeMb: normalizeMinimum(event.target.value) })} /></label>
    <label>排序 <select value={sortMode} onChange={event => update({ sortMode: event.target.value as DuplicateSettings['sortMode'] })}>
      {Object.entries(sortModes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
    <label>来源 <select value={source} onChange={event => update({ source: event.target.value as DuplicateSettings['source'] })}>
      {Object.entries(sources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
    <details className="duplicate-filter">
      <summary>路径规则 {readyFilters(filterRules).filter(rule => rule.enabled).length}/{filterRules.length}</summary>
      <div className="duplicate-filter-panel">
        <div><button type="button" disabled={filterRules.length >= 50} onClick={() => update({
          filterRules: [...filterRules, { enabled: true, action: 'exclude', match: 'contains', value: '' }],
        })}>添加规则</button> <button type="button" onClick={() => update({ filterRules: defaults() })}>默认</button></div>
        {filterRules.map((rule, index) => <div className="duplicate-filter-rule" key={index}>
          <input type="checkbox" aria-label={`启用规则 ${index + 1}`} checked={rule.enabled}
            onChange={event => updateFilter(index, { enabled: event.target.checked })} />
          <select aria-label={`规则 ${index + 1} 动作`} value={rule.action}
            onChange={event => updateFilter(index, { action: event.target.value as DeviceDuplicateFilterRule['action'] })}>
            <option value="exclude">排除</option><option value="include">包含</option>
          </select>
          <select aria-label={`规则 ${index + 1} 匹配方式`} value={rule.match}
            onChange={event => updateFilter(index, { match: event.target.value as DeviceDuplicateFilterRule['match'] })}>
            {Object.entries(matches).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <input type="text" aria-label={`规则 ${index + 1} 路径`} value={rule.value} placeholder="$Recycle.Bin"
            onChange={event => updateFilter(index, { value: event.target.value })} />
          <button type="button" aria-label={`删除规则 ${index + 1}`}
            onClick={() => update({ filterRules: filterRules.filter((_, row) => row !== index) })}>−</button>
        </div>)}
      </div>
    </details>
    <button type="button" className="duplicate-analyze" disabled={busy} onClick={analyze}>{busy ? '分析中' : '分析'}</button>
  </section>
}
