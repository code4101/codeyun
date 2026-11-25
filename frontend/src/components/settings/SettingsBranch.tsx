import React, { useState, type FocusEvent } from 'react'
import type { SettingNode } from './settingsTree'

function NumberSetting({ node }: { node: Extract<SettingNode, { kind: 'number' }> }) {
  const [draft, setDraft] = useState<string | null>(null)
  function commit(event: FocusEvent<HTMLInputElement>) {
    const value = event.currentTarget.valueAsNumber
    if (draft !== null && Number.isFinite(value)) node.write(Math.min(node.max, Math.max(node.min, value)))
    setDraft(null)
  }
  return <input type="number" min={node.min} max={node.max} step={node.step ?? 1}
    value={draft ?? node.read()} onChange={event => setDraft(event.currentTarget.value)} onBlur={commit}
    onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
}

export function SettingsBranch({ nodes }: { nodes: readonly SettingNode[] }) {
  return <div className="settings-branch">
    {nodes.map(node => {
      if (node.kind === 'group') return <details key={node.id} open>
        <summary>{node.label}</summary>
        {node.description && <p className="description">{node.description}</p>}
        <SettingsBranch nodes={node.children} />
      </details>
      if (node.kind === 'action') return <button key={node.id} type="button" className="action" onClick={node.run}>{node.label}</button>
      return <label key={node.id} className="setting">
        <span>{node.label}{node.description && <small>{node.description}</small>}</span>
        {node.kind === 'boolean' && <input type="checkbox" checked={node.read()} onChange={event => node.write(event.currentTarget.checked)} />}
        {node.kind === 'number' && <NumberSetting node={node} />}
        {node.kind === 'select' && <select value={node.read()} onChange={event => node.write(event.currentTarget.value)}>
          {node.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>}
      </label>
    })}
  </div>
}
