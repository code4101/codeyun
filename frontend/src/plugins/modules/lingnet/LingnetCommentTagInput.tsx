import React, { useId, useState } from 'react'
import './lingnetCommentTagInput.css'

function tagOptions(tags: string[], value: string) {
  const cut = Math.max(value.lastIndexOf(','), value.lastIndexOf('，'), value.lastIndexOf('、'))
  const prefix = value.slice(0, cut + 1)
  const query = value.slice(cut + 1).trim()
  const used = new Set(prefix.split(/[,，、]/).map(tag => tag.trim()))
  const pool = tags.filter(tag => !used.has(tag))
  const matches = pool.filter(tag => tag.includes(query))
  return (matches.length > 1 || (matches.length === 1 && matches[0] !== query) ? matches : pool).map(tag => prefix + tag)
}

export function LingnetCommentTagInput({ tags, value, disabled, change }: {
  tags: string[]; value: string; disabled: boolean; change(value: string): void
}) {
  const id = useId()
  const [index, setIndex] = useState(-1)
  const [suggest, setSuggest] = useState(false)
  const suggestions = suggest && !disabled ? tagOptions(tags, value) : []
  function select(option: string) { change(option); setSuggest(false) }

  return <div className="lingnet-comment-tags">
    <input role="combobox" aria-label="标签" aria-autocomplete="list" aria-expanded={suggestions.length > 0}
      aria-controls={suggestions.length ? id : undefined} aria-activedescendant={suggestions[index] ? `${id}-${index}` : undefined}
      placeholder="标签" maxLength={40} value={value} readOnly={disabled}
      title="分类标签：下拉选用过的（按次数排），也可以直接输入新的；多个标签用逗号隔开"
      onFocus={() => { setIndex(-1); setSuggest(true) }} onBlur={() => setSuggest(false)}
      onChange={event => { change(event.currentTarget.value); setIndex(-1); setSuggest(true) }}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing || disabled) return
        if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && suggestions.length) {
          event.preventDefault()
          setIndex(current => event.key === 'ArrowDown' ? Math.min(current + 1, suggestions.length - 1) : Math.max(0, current - 1))
        } else if (event.key === 'Enter' && !event.ctrlKey && !event.metaKey) {
          event.preventDefault()
          if (suggestions[index]) select(suggestions[index])
          else setSuggest(false)
        }
      }} />
    <span className="tag-caret" aria-hidden="true" />
    {suggestions.length > 0 && <ul role="listbox" id={id}>
      {suggestions.map((option, entry) => <li key={option} id={`${id}-${entry}`} role="option"
        aria-selected={entry === index} onMouseDown={event => event.preventDefault()} onClick={() => select(option)}>{option}</li>)}
    </ul>}
  </div>
}
