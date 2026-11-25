import React from 'react'
import { createPortal } from 'react-dom'
import type { NoteProgramChannel } from '@/api/noteRepository'
import { NoteProgramBar } from '@/features/notes/components/NoteProgramBar'
import type { NoteProgramFields } from '@/features/notes/components/noteProgramEditor'

interface ProgramControl {
  value: NoteProgramChannel
  change: (value: NoteProgramChannel) => void
  apply: () => void
  reset: () => void
}

export interface StarGraphFiltersProps {
  target: HTMLElement
  active: boolean
  loading: boolean
  fields: NoteProgramFields
  data: ProgramControl
  view: ProgramControl
}

/** The dock owns where filters appear. The graph root owns their interaction and tab lifetime. */
export function StarGraphFilters({ target, active, loading, fields, data, view }: StarGraphFiltersProps) {
  return createPortal(<div hidden={!active} data-star-graph-filters>
    <div className="star-graph-filter-section">
      <NoteProgramBar title="后端筛选" hintText="" applyText="执行" enableFullText loading={loading}
        helpText="决定从后端加载哪些节点，点击“执行”后生效并保存；规则按顺序执行，后面的添加/移除/筛选可以覆盖前面的结果。"
        fieldOptions={fields} modelValue={data.value} onChange={data.change} onApply={data.apply} onReset={data.reset} />
    </div>
    <div className="star-graph-filter-section star-graph-front-filter">
      <NoteProgramBar title="前端筛选" hintText="" applyText="即时生效"
        helpText="基于后端筛选的数据源实时筛选并渲染当前星系，修改后立即生效并保存。"
        fieldOptions={fields} modelValue={view.value} onChange={view.change} onApply={view.apply} onReset={view.reset} />
    </div>
  </div>, target)
}
