import React, { useRef } from 'react'
import { MAX_COMPACT_DAY_ROWS, normalizeCompactDayRows } from './compactCalendarLayout'
import { calendarDaySortFields, defaultCalendarDaySort, type CalendarDaySortRule } from './calendarDaySort'
import { calendarWeightStyleViews } from './calendarWeightStyle'
import { nodeStyleOptions, type DiarySettings } from './diarySettings'

export function DiarySettingsPanel({ settings, update }: {
  settings: DiarySettings
  update: <K extends keyof DiarySettings>(field: K, value: DiarySettings[K]) => void
}) {
  const rules = settings.daySortRules
  const dragged = useRef<number | null>(null)
  function move(from: number, to: number) {
    if (from === to || !rules[from] || !rules[to]) return
    const next = rules.slice()
    next.splice(to, 0, next.splice(from, 1)[0]!)
    update('daySortRules', next)
  }
  function changeRule(index: number, patch: Partial<CalendarDaySortRule>) {
    update('daySortRules', rules.map((rule, position) => position === index ? { ...rule, ...patch } : rule))
  }
  function addRule() {
    const next = calendarDaySortFields.find(({ field }) => !rules.some(rule => rule.field === field))
    if (next) update('daySortRules', [...rules, { field: next.field, direction: 'asc' }])
  }
  return <>
    <label className="diary-setting">
      <span>月历每日行数上限</span>
      <input type="number" min={1} max={MAX_COMPACT_DAY_ROWS} step={1} key={settings.compactDayRows}
        defaultValue={settings.compactDayRows} onBlur={event => {
          const rows = event.target.valueAsNumber
          const value = Number.isFinite(rows) ? normalizeCompactDayRows(rows) : settings.compactDayRows
          event.target.value = String(value)
          update('compactDayRows', value)
        }} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
    </label>
    <div className="diary-setting" role="group" aria-label="日历节点样式">
      <span>节点样式</span>
      {nodeStyleOptions.map(({ key, label }) => <label className="diary-style-option" key={key}>
        <input type="checkbox" checked={settings.nodeStyles[key]} onChange={event => update('nodeStyles', {
          ...settings.nodeStyles, [key]: event.target.checked,
        })} />{label}
      </label>)}
    </div>
    <div className="diary-setting weight-style-starts" role="group" aria-label="显示权重扣减">
      <span title="原权重减去此值，显示最低为 -1；不影响排序和加载优先级">显示权重扣减</span>
      {calendarWeightStyleViews.map(({ value: view, label }) => {
        const saved = settings.weightStyleStarts[view]
        return <label className="diary-style-option" key={view}>{label}
          <input type="number" min={0} step={1} aria-label={`${label}视图显示权重扣减`}
            key={saved} defaultValue={saved} onBlur={event => {
              const number = event.target.valueAsNumber
              const value = Number.isSafeInteger(number) && number >= 0 ? number : saved
              event.target.value = String(value)
              update('weightStyleStarts', { ...settings.weightStyleStarts, [view]: value })
            }} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
        </label>
      })}
    </div>
    <div className="day-sort" role="group" aria-label="月历每日排序">
      <div className="day-sort-title">每日排序</div>
      {rules.map((rule, index) => <div className="day-sort-rule" key={rule.field}
        onDragOver={event => { if (dragged.current !== null) event.preventDefault() }}
        onDrop={event => {
          if (dragged.current === null) return
          event.preventDefault()
          move(dragged.current, index)
          dragged.current = null
        }}>
        {rules.length > 1 && <button type="button" draggable className="day-sort-grip"
          aria-label={`调整${index + 1}号排序规则的优先级`} title="拖动或用方向键排序"
          onDragStart={event => { dragged.current = index; event.dataTransfer.setData('text/x-codeyun-day-sort', String(index)) }}
          onDragEnd={() => { dragged.current = null }} onKeyDown={event => {
            if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
            event.preventDefault()
            move(index, index + (event.key === 'ArrowUp' ? -1 : 1))
          }}>⠿</button>}
        <select aria-label={`排序字段 ${index + 1}`} value={rule.field}
          onChange={event => changeRule(index, { field: event.target.value as CalendarDaySortRule['field'] })}>
          {calendarDaySortFields.map(option => <option key={option.field} value={option.field}
            disabled={option.field !== rule.field && rules.some(other => other.field === option.field)}>{option.label}</option>)}
        </select>
        <select aria-label={`排序方向 ${index + 1}`} value={rule.direction}
          onChange={event => changeRule(index, { direction: event.target.value as CalendarDaySortRule['direction'] })}>
          <option value="asc">升序</option><option value="desc">降序</option>
        </select>
        {rules.length > 1 && <button type="button" aria-label={`移除排序规则 ${index + 1}`}
          onClick={() => update('daySortRules', rules.filter((_, position) => position !== index))}>×</button>}
      </div>)}
      <div className="day-sort-actions">
        {rules.length < calendarDaySortFields.length && <button type="button" onClick={addRule}>＋ 添加规则</button>}
        <button type="button" onClick={() => update('daySortRules', defaultCalendarDaySort())}>恢复默认</button>
      </div>
    </div>
  </>
}
