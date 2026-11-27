import React, { useId, useState } from 'react'

export interface AppChoiceOption { value: string; label: string }

export default function AiAppChoice({ label, value, options, placeholder, custom = false, disabled, onChange }: {
  label: string
  value: string
  options: AppChoiceOption[]
  placeholder: string
  custom?: boolean
  disabled: boolean
  onChange: (value: string) => void
}) {
  const id = useId()
  const [expanded, setExpanded] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const [active, setActive] = useState(-1)
  const selected = options.find(option => option.value === value)
  const query = draft?.trim() || ''
  const filtered = options.filter(option => option.label.toLowerCase().includes(query.toLowerCase()))
  if (custom && query && !options.some(option => option.value === query)) {
    filtered.unshift({ label: query, value: query })
  }
  function close() {
    setExpanded(false)
    setDraft(null)
    setActive(-1)
  }
  function choose(next: string) {
    close()
    if (next !== value) onChange(next)
  }

  return <div className="app-choice-field">
    <label htmlFor={id}>{label}</label>
    <div className="app-choice">
      <input id={id} role="combobox" autoComplete="off" disabled={disabled}
        aria-autocomplete="list" aria-expanded={expanded}
        aria-controls={expanded ? `${id}-choices` : undefined}
        aria-activedescendant={expanded && active >= 0 ? `${id}-choice-${active}` : undefined}
        value={draft ?? selected?.label ?? value} placeholder={placeholder}
        onFocus={event => { setExpanded(true); event.currentTarget.select() }}
        onClick={() => setExpanded(true)}
        onBlur={close}
        onChange={event => { setDraft(event.target.value); setActive(-1); setExpanded(true) }}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing) return
          if (event.key === 'Escape') {
            event.preventDefault()
            close()
          }
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            setExpanded(true)
            setActive(index => filtered.length ? Math.max(0, Math.min(filtered.length - 1,
              index + (event.key === 'ArrowDown' ? 1 : -1))) : -1)
          }
          if (event.key === 'Enter' && expanded) {
            event.preventDefault()
            const option = filtered[active >= 0 ? active : 0]
            if (option) choose(option.value)
          }
        }} />
      {custom && value && <button type="button" className="app-choice-clear" disabled={disabled}
        aria-label={`清除${label}`} title={`清除${label}`} onMouseDown={event => event.preventDefault()}
        onClick={() => choose('')}>×</button>}
      <span className="app-choice-arrow" aria-hidden="true" />
      {expanded && <ul id={`${id}-choices`} className="app-choice-list" role="listbox" aria-label={label}>
        {filtered.length ? filtered.map((option, index) => (
          <li key={option.value} id={`${id}-choice-${index}`} role="option" aria-selected={option.value === value}
            data-active={index === active} onMouseDown={event => event.preventDefault()}
            onClick={() => choose(option.value)}>{option.label}</li>
        )) : <li role="presentation" className="app-choice-empty">无匹配数据</li>}
      </ul>}
    </div>
  </div>
}
