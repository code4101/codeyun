import React from 'react'
import type { ComboApp, CombosView } from '@lingnet/combosApi'
import { appChoice, appLevels, groupModels, type AppLevel } from '@lingnet/combosPresentation'
import type { LingnetHostApi } from './lingnetHostApi'
import type { SaveCombo } from './useLingnetCombos'

const labels: Record<AppLevel, string> = { harness: 'Harness', model: '模型', resource: '供应' }

export function LingnetComboApps({ view, api, save, pending }: {
  view: CombosView; api: LingnetHostApi; save: SaveCombo; pending: boolean
}) {
  const groups = new Map<string, ComboApp[]>()
  for (const app of view.apps) {
    const name = app.host ? app.group || view.source || '宿主' : '灵网'
    groups.set(name, [...groups.get(name) ?? [], app])
  }
  function label(level: AppLevel, id: string) {
    if (level === 'harness') return view.harnesses.find(item => item.id === id)?.label ?? id
    if (level === 'resource') {
      const resource = view.resources.find(item => item.id === id)
      return resource?.supplier_label ?? resource?.label ?? id
    }
    return id
  }
  return <section className="combo-card combo-apps" aria-label="应用">
    <h3>应用</h3>
    {appLevels.map(level => <strong key={level} className="combo-label">{labels[level]}</strong>)}
    {[...groups].map(([group, items]) => <React.Fragment key={group}>
      {groups.size > 1 && <h4>{group}</h4>}
      {items.map(app => <React.Fragment key={app.id}>
        <span title={app.note}>{app.label}</span>
        {appLevels.map(level => {
          const items = (level === 'model' ? app.options.models ?? app.options.model : app.options[level]) ?? []
          const effective = app[level]
          const text = effective ? label(level, effective) : '—'
          const chosen = app.chosen[level]
          if (app.local && level !== 'harness') return <span key={level}>{level === 'model' ? effective || '本机默认' : '本机配置'}</span>
          if (items.length < 2 && (!chosen || (app.host && level === 'harness'))) return <span key={level}>{text}</span>
          const option = (id: string) => <option key={id} value={id}>{label(level, id)}</option>
          return <select key={level} aria-label={`${app.label} ${labels[level]}`} value="current"
            data-chosen={Boolean(chosen)} disabled={pending} onChange={event => {
              const value = event.currentTarget.value
              void save(async current => {
                const row = current.apps.find(item => item.id === app.id)
                if (row) await api.setComboApp(row.id, appChoice(row, level, value))
              })
            }}>
            <option value="current" hidden>{text}</option>
            {chosen && <option value="">恢复默认</option>}
            {level === 'model' ? groupModels(items, view.family_models, app.harness).map(group =>
              <optgroup key={group.family} label={group.family}>{group.items.map(option)}</optgroup>) : items.map(option)}
          </select>
        })}
        {app.error && <p className="combo-app-error">{app.error}</p>}
      </React.Fragment>)}
    </React.Fragment>)}
  </section>
}
