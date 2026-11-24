import React, { type CSSProperties } from 'react'
import type { ZaohuaHerb, ZaohuaHerbPage } from '@/api/zaohua'
import { StandardPagination } from '@/components/StandardPagination'
import type { RouteNavigation } from '@/router/reactRoute'
import { RouteLink } from '@/router/RouteLink'
import { CatalogScroll } from '../components/CatalogScroll'
import { GradeMeter } from '../components/GradeMeter'
import { HerbShapePreview } from '../components/HerbShapePreview'
import { craftingAttributeColor, elementColor, elementLabel, elementStyle, formatCultivationEfficiency, formatGridEfficiency, formatNumber, formatPrice, herbCultivationEfficiency, herbGridEfficiency } from './herbPresentation'
import type { HerbCriteria } from './useHerbQueries'

function Attributes({ item }: { item: ZaohuaHerb }) {
  return item.crafting_attributes.length ? <span className="crafting-attributes">
    {item.crafting_attributes.map(attribute => <span key={attribute.element}
      style={elementStyle(attribute.element) as CSSProperties}
      className={`crafting-attribute${attribute.value < 0 ? ' negative' : ''}`} title={attribute.value < 0 ? '负值' : undefined}>
      {attribute.label}{Math.abs(attribute.value)}
    </span>)}
  </span> : <>—</>
}

function HerbIcon({ item }: { item: ZaohuaHerb }) {
  return item.icon_url && <img key={item.icon_url} src={item.icon_url} alt="" loading="lazy"
    onError={event => { event.currentTarget.style.visibility = 'hidden' }} />
}

export function HerbList({ data, criteria, change, selected, onSelect, loading }: {
  data: ZaohuaHerbPage | null; criteria: HerbCriteria; change: (next: HerbCriteria) => void
  selected?: number; onSelect: (herb: ZaohuaHerb) => void; loading: boolean
}) {
  function sortHeader(field: HerbCriteria['sort_by'], label: string) {
    const active = criteria.sort_by === field
    const ascending = criteria.sort_order === 'asc'
    return <th scope="col" aria-sort={active ? ascending ? 'ascending' : 'descending' : 'none'}>
      <button type="button" className={`sort-button${active ? ' active' : ''}`}
        onClick={() => change({ ...criteria, page: 1, sort_by: field, sort_order: active && ascending ? 'desc' : 'asc' })}>
        {label}<span className="sort-mark" aria-hidden="true">{active ? ascending ? '↑' : '↓' : '↕'}</span>
      </button>
    </th>
  }

  const empty = loading ? '正在读取药材明细…' : data?.items.length === 0 ? '没有匹配的药材' : ''
  return <>
    <CatalogScroll label="药材明细" footer={empty && <p className="empty-state" role="status">{empty}</p>}>
      <table className="herb-table zaohua-catalog-table" aria-label="药材明细">
        <thead><tr>{sortHeader('number', '编号')}<th scope="col" className="icon-column">图标</th><th scope="col">药材</th>
          {sortHeader('grade', '品级')}<th scope="col">炼丹属性</th><th scope="col">灵气</th><th scope="col">价格</th>
          <th scope="col">用于丹药</th><th aria-hidden="true" className="fill-column" />
        </tr></thead>
        <tbody>{data?.items.map(item => <tr key={item.item_id} className={selected === item.item_id ? 'selected' : undefined} onClick={() => onSelect(item)}>
          <td className="number-cell">{item.display_order}</td><td className="icon-cell"><HerbIcon item={item} /></td>
          <td><button type="button" className="sort-button" aria-pressed={selected === item.item_id}>
            <GradeMeter className="herb-grade-meter" rank={item.grade_rank} label={item.name} title={item.grade_name}
              textColor={craftingAttributeColor(item.crafting_attributes, item.element_key)} />
          </button></td>
          <td className="number-cell">{item.grade_rank || '—'}</td><td><Attributes item={item} /></td>
          <td className="number-cell">{formatNumber(item.lingqi)}</td><td className="number-cell">{formatPrice(item.price)}</td>
          <td className="number-cell">{item.recipe_count || ''}</td><td className="fill-column" aria-hidden="true" />
        </tr>)}</tbody>
      </table>
    </CatalogScroll>
    <StandardPagination page={criteria.page} pageSize={criteria.page_size} total={data?.total ?? 0}
      pageSizeOptions={[20, 40, 80, 160]} disabled={!data}
      onPageChange={page => change({ ...criteria, page })}
      onPageSizeChange={pageSize => change({ ...criteria, page: 1, page_size: pageSize })} />
  </>
}

export function HerbDetail({ item, navigation }: { item: ZaohuaHerb; navigation: RouteNavigation }) {
  const grid = herbGridEfficiency(item)
  const cultivation = herbCultivationEfficiency(item)
  const color = { '--element-color': craftingAttributeColor(item.crafting_attributes, item.element_key) } as CSSProperties
  return <article className="detail-pane">
    <header className="detail-head">
      <div className="detail-title"><HerbIcon item={item} /><div>
        <h2 className="element-text" style={color}>{item.name}</h2>
        <p><span className="element-text" style={elementStyle(item.element_key) as CSSProperties}>{elementLabel(item.element_key, item.element_name)}</span>
          {' · '}<span className="grade-text" style={{ '--grade-color': item.grade_color_hex || '#757575' } as CSSProperties}>{item.grade_name || '未标品阶'}</span></p>
      </div></div>
    </header>
    <dl className="detail-fields">
      <dt>炼丹属性</dt><dd><Attributes item={item} /></dd>
      <dt>种效</dt><dd className="efficiency-detail"><strong>{formatCultivationEfficiency(item)}</strong>
        <span>{cultivation ? `每30日属性：${cultivation.attributeTotal} ÷ ${cultivation.plantingDays}日 × 30` : '缺少炼丹属性或种植时间'}</span></dd>
      <dt>格效</dt><dd className="efficiency-detail"><strong>{formatGridEfficiency(item)}</strong>
        <span>{grid ? `每格属性：${grid.attributeTotal} ÷ ${grid.cellCount}格` : '缺少炼丹属性或占格数据'}</span></dd>
      <dt>灵气</dt><dd>{formatNumber(item.lingqi)}</dd><dt>价格</dt><dd>{formatPrice(item.price)}</dd>
      <dt>描述</dt><dd>{item.description || '—'}</dd>
      {item.effect_description && <><dt>附加说明</dt><dd>{item.effect_description}</dd></>}
      <dt>用于丹药</dt><dd>{item.recipes.length ? <div className="recipe-links">
        {item.recipes.map(recipe => <RouteLink key={recipe.recipe_id} navigation={navigation} to={`/zaohua/alchemy?recipe_id=${recipe.recipe_id}`}>
          {recipe.output_name} ×{recipe.required_count}
        </RouteLink>)}
      </div> : '当前丹方示例中未使用'}</dd>
      <dt className="shape-heading">占格形状{item.shape?.name && <span className="shape-name">{item.shape.name}</span>}</dt>
      <dd className="shape-field"><HerbShapePreview shape={item.shape} label={item.name} color={elementColor(item.element_key)} /></dd>
    </dl>
    <details className="source-evidence" key={item.item_id}>
      <summary>逆向来源</summary>
      <dl>{Object.entries(item.source_evidence).map(([key, value]) => <React.Fragment key={key}>
        <dt>{key}</dt><dd>{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
      </React.Fragment>)}<dt>content_hash</dt><dd>{item.content_hash}</dd></dl>
    </details>
  </article>
}
