import React from 'react'
import './activityToolbar.css'

export function ActivityToolbar({ activities, value, onSelect, label = '选择历史活动', wide = false, collection }: {
  activities: readonly { id: string; label: string }[]
  value: string
  onSelect: (id: string) => void
  label?: string
  wide?: boolean
  collection?: { disabled: boolean; pending: boolean; onCollect: () => void }
}) {
  return <header className="fanxiu-activity-toolbar">
    <div className={wide ? 'fanxiu-activity-select wide' : 'fanxiu-activity-select'}>
      <select aria-label={label} value={value} disabled={collection?.pending}
        onChange={event => onSelect(event.target.value)}>
        {(!value || !activities.length) && <option value="">{label}</option>}
        {activities.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select>
    </div>
    {collection && <button type="button" className="fanxiu-activity-collect" disabled={collection.disabled || collection.pending}
      onClick={collection.onCollect}>
      {collection.pending && <span className="fanxiu-activity-spinner" aria-hidden="true" />}从游戏更新
    </button>}
  </header>
}
