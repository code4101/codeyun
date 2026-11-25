import React, { memo, useDeferredValue, useMemo, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { COLOR_GROUPS, getGroupPalette, matchesStandardColorKeyword, type ColorGroupId } from '@/features/color-tools/colorToolkit'
import { colorCardStyle, secondaryColorName } from './colorWorkspace'

export const ColorPalette = memo(function ColorPalette({ hex, onSelect, copy }: {
  hex: string; onSelect: (hex: string) => void; copy: (text: string) => void
}) {
  const [group, setGroup] = useState<ColorGroupId>('core-zh')
  const [search, setSearch] = useState('')
  const keyword = useDeferredValue(search.trim())
  const rows = useMemo(() => getGroupPalette(group).filter(color => !keyword || matchesStandardColorKeyword(color, keyword)), [group, keyword])

  return <section className="panel-card palette-card" id="palette" aria-label="标准色卡">
    <header className="panel-header panel-header-wrap"><h2>标准色卡</h2>
      <input type="search" aria-label="筛选当前色卡" className="palette-search" placeholder="按 HEX 或中英文名筛选当前色卡"
        value={search} onChange={event => setSearch(event.target.value)} />
    </header>
    <div className="panel-body">
      <div className="palette-group" role="group" aria-label="标准色卡分组">
        {COLOR_GROUPS.map(item => <button key={item.id} type="button" aria-pressed={group === item.id} onClick={() => setGroup(item.id)}>
          {item.shortLabel} ({getGroupPalette(item.id).length})</button>)}
      </div>
      <div className="palette-toolbar"><span>当前展示 {rows.length} 个颜色</span></div>
      <CatalogViewport key={group} label="当前色卡" className="palette-scroll">
        {rows.length === 0 ? <p>当前筛选条件下没有匹配颜色</p> : <div className="palette-list">
          {rows.map(color => <div key={color.hex} className={`palette-item-row${color.hex === hex ? ' active' : ''}`} style={colorCardStyle(color.hex, color)}>
            <button type="button" className="palette-row-main" aria-pressed={color.hex === hex} onClick={() => onSelect(color.hex)}>
              <span className="palette-name">{color.displayName}</span>
              {secondaryColorName(color) && <span className="palette-en">{secondaryColorName(color)}</span>}
            </button>
            <button type="button" className="similarity-copy-btn" onClick={() => copy(color.hex)}>复制 {color.hex}</button>
          </div>)}
        </div>}
      </CatalogViewport>
    </div>
  </section>
})
