import React, { type CSSProperties } from 'react'
import type { ZaohuaAlchemyElementLimit, ZaohuaAlchemyItem, ZaohuaAlchemyMeta, ZaohuaAlchemyRecipe, ZaohuaAlchemyRecipePage, ZaohuaFurnace } from '@/api/zaohua'
import { StandardPagination } from '@/components/StandardPagination'
import { CatalogScroll } from '../components/CatalogScroll'
import { GradeMeter } from '../components/GradeMeter'
import { AlchemySolver } from './AlchemySolver'
import { alchemyMatrix, elementStyle, formatCraftingTime, formatPrice, mixedElementColor } from './alchemyModel'
import type { RecipeCriteria } from './useRecipeQueries'

function ItemIcon({ item }: { item: ZaohuaAlchemyItem }) {
  return item.icon_url && <img key={item.icon_url} src={item.icon_url} alt="" loading="lazy"
    onError={event => { event.currentTarget.style.visibility = 'hidden' }} />
}

function Elements({ items }: { items: ZaohuaAlchemyElementLimit[] }) {
  return items.length ? <span className="element-list">{items.map(item => <span key={item.element}
    className="element-value" style={elementStyle(item.element) as CSSProperties}>{item.label}{item.value}</span>)}</span> : <>—</>
}

export function RecipeMatrix({ meta, recipes, loading }: { meta: ZaohuaAlchemyMeta | null; recipes: ZaohuaAlchemyRecipe[]; loading: boolean }) {
  const rows = meta ? alchemyMatrix(meta.grades, recipes) : []
  return <CatalogScroll label="丹药归纳表" footer={loading && <p className="empty-state" role="status">正在读取丹药归纳表…</p>}>
    <table className="recipe-matrix zaohua-catalog-table" aria-label="丹药归纳表">
      <thead><tr><th scope="col">品级</th><th scope="col">品阶</th><th scope="col">炼丹时间</th>
        <th scope="col">每批经验</th><th scope="col">丹方数量</th><th scope="col">常见成丹</th>
        <th scope="col" title="当前所有产生耐药的丹药，每次服用均固定增加 1 点耐药">耐药上限</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.rank}>
        <td className="number-cell">{row.rank}</td><td><GradeMeter className="matrix-grade-meter" rank={row.rank} label={row.gradeName} /></td>
        <td className="number-cell"><strong>{formatCraftingTime(row.costDays)}</strong></td>
        <td className="number-cell"><strong>{row.craftingExp}</strong></td><td className="number-cell">{row.recipeCount}</td>
        <td className="number-cell">{row.commonCounts.join('、') || '—'}</td><td className="number-cell">{row.toleranceValues.join('/') || '—'}</td>
      </tr>)}</tbody>
    </table>
  </CatalogScroll>
}

export function RecipeList({ data, criteria, change, selected, onSelect, loading }: {
  data: ZaohuaAlchemyRecipePage | null; criteria: RecipeCriteria; change: (next: RecipeCriteria) => void
  selected?: number; onSelect: (item: ZaohuaAlchemyRecipe) => void; loading: boolean
}) {
  function sortHeader(field: RecipeCriteria['sort_by'], label: string) {
    const active = criteria.sort_by === field
    const ascending = criteria.sort_order === 'asc'
    return <th scope="col" aria-sort={active ? ascending ? 'ascending' : 'descending' : 'none'}>
      <button type="button" className={`sort-button${active ? ' active' : ''}`}
        onClick={() => change({ ...criteria, page: 1, sort_by: field, sort_order: active && ascending ? 'desc' : 'asc' })}>
        {label}<span className="sort-mark" aria-hidden="true">{active ? ascending ? '↑' : '↓' : '↕'}</span>
      </button>
    </th>
  }

  const status = loading ? '正在读取丹药明细…' : data?.items.length === 0 ? '没有匹配的丹药' : ''
  return <>
    <CatalogScroll label="丹药明细" footer={status && <p className="empty-state" role="status">{status}</p>}>
      <table className="recipe-table zaohua-catalog-table" aria-label="丹药明细">
        <thead><tr>{sortHeader('number', '编号')}<th scope="col" className="icon-column">图标</th><th scope="col">丹药</th>
          <th scope="col">成丹</th>{sortHeader('grade', '品级')}<th scope="col">价格</th><th scope="col">作用</th>
          <th scope="col">耐药</th><th scope="col">五行需求</th><th className="fill-column" aria-hidden="true" />
        </tr></thead>
        <tbody>{data?.items.map(recipe => {
          const { output } = recipe
          const active = recipe.recipe_id === selected
          return <tr key={recipe.recipe_id} className={active ? 'selected' : undefined} onClick={() => onSelect(recipe)}>
            <td className="number-cell">{recipe.recipe_id}</td><td className="icon-cell"><ItemIcon item={output} /></td>
            <td><button type="button" className="sort-button" aria-pressed={active}>
              <GradeMeter className="output-grade-meter" rank={output.grade_rank} label={output.name}
                textColor={mixedElementColor(recipe.attr_limits)} title={output.grade_name} />
            </button></td>
            <td className="number-cell">{output.count}</td><td className="number-cell">{output.grade_rank || '—'}</td>
            <td className="number-cell">{formatPrice(output.price)}</td><td className="effect-cell" title={output.effect_text}>{output.effect_text || '—'}</td>
            <td className="number-cell" title={output.drug_max ? `每次服用增加 ${output.add_drug_tolerance || 0} 点，累计达到 ${output.drug_max} 后耐药` : undefined}>{output.drug_max || '—'}</td>
            <td><Elements items={recipe.attr_limits} /></td><td className="fill-column" aria-hidden="true" />
          </tr>
        })}</tbody>
      </table>
    </CatalogScroll>
    <StandardPagination page={criteria.page} pageSize={criteria.page_size} total={data?.total ?? 0} pageSizeOptions={[20, 40, 80, 160]}
      disabled={!data} onPageChange={page => change({ ...criteria, page })} onPageSizeChange={pageSize => change({ ...criteria, page: 1, page_size: pageSize })} />
  </>
}

export function RecipeDetail({ recipe, furnaces, furnaceError, retry }: {
  recipe: ZaohuaAlchemyRecipe; furnaces: ZaohuaFurnace[] | null; furnaceError: string; retry: () => void
}) {
  const { output } = recipe
  const gradeStyle = { '--grade-color': output.grade_color_hex || '#757575' } as CSSProperties
  return <article className="detail-pane">
    <header className="detail-head"><div className="detail-title"><ItemIcon item={output} /><div>
      <div className="detail-name-row">
        <h2 className="grade-text" style={gradeStyle}>{output.name}</h2>
        {output.grade_name ? <span className="grade-label" style={gradeStyle}><i aria-hidden="true" />{output.grade_name}</span>
          : <span className="ungraded-label">未标品阶</span>}
      </div>
      <p>成丹 {output.count}</p>
    </div></div></header>
    <dl className="detail-fields">
      <dt>作用</dt><dd>{output.effect_text || '—'}</dd><dt>说明</dt><dd>{output.description || '—'}</dd>
      <dt>耐药性</dt><dd>{output.drug_max || '无'}</dd>
      <dt>五行需求</dt><dd><ul className="detail-element-list">{recipe.attr_limits.map(item => <li key={item.element}
        style={elementStyle(item.element) as CSSProperties}>
        <span className="element-text">{item.label}系</span><span className="element-text element-number">{item.value}</span>
      </li>)}</ul></dd>
      <dt>炼丹药材</dt><dd><ul className="plain-list">{recipe.example_items.map(item => <li key={item.item_id}>
        <span className="ingredient-name"><ItemIcon item={item} /><span className="ingredient-text">
          <GradeMeter className="ingredient-grade-meter" rank={item.grade_rank} label={item.name}
            textColor={mixedElementColor(item.crafting_attributes ?? [])} title={item.grade_name} />
          <em>{item.count}</em>
        </span></span>
      </li>)}</ul></dd>
      <dt>炉内规则</dt><dd><ul className="rule-list">{recipe.state_rules.map(rule =>
        <li key={rule.state_id}>{rule.name || '未命名规则'}</li>)}</ul></dd>
      <dt>炼丹时间</dt><dd>{formatCraftingTime(recipe.cost_days)}</dd>
      <AlchemySolver key={`${recipe.source_build_id}:${recipe.recipe_id}:${recipe.content_hash}`}
        recipe={recipe} furnaces={furnaces} furnaceError={furnaceError} retry={retry} />
    </dl>
    <details className="source-evidence" key={recipe.recipe_id}>
      <summary>逆向来源</summary>
      <dl>{Object.entries(recipe.source_evidence).map(([key, value]) => <React.Fragment key={key}>
        <dt>{key}</dt><dd>{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
      </React.Fragment>)}<dt>content_hash</dt><dd>{recipe.content_hash}</dd></dl>
    </details>
  </article>
}
