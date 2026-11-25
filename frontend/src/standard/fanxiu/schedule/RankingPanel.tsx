import React, { type ReactNode } from 'react'

interface RankingOption<Type extends string> {
  label: string
  value: Type
}

export function RankingPanel<Type extends string>({ title, activities, selected, onSelect, empty, children }: {
  title: string
  activities: readonly RankingOption<Type>[]
  selected: Type | null
  onSelect: (value: Type) => void
  empty?: string
  children?: ReactNode
}) {
  return <section className="schedule-ranking-panel" aria-label={title}>
    <header>
      <h3>{title}</h3>
      {selected && <select aria-label={`选择${title}活动类型`} value={selected} onChange={event => {
        const option = activities.find(item => item.value === event.target.value)
        if (option) onSelect(option.value)
      }}>
        {activities.map(({ label, value }) => <option key={value} value={value}>{label}</option>)}
      </select>}
    </header>
    {selected ? children : <p>{empty}</p>}
  </section>
}
