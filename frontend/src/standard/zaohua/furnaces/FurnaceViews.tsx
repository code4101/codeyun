import React from 'react'
import type { ZaohuaFurnace, ZaohuaFurnacePage, ZaohuaFurnaceQuery } from '@/api/zaohua'
import { StandardPagination } from '@/components/StandardPagination'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { GradeMeter } from '../components/GradeMeter'
import styles from './furnaces.module.css'

type Criteria = Required<ZaohuaFurnaceQuery>
const price = (value: number) => Number.isFinite(value) ? formatChineseCompactNumber(value) : '—'
const element = (item: ZaohuaFurnace) => item.element_key === 'none' ? '无属性' : `${item.element_name}系`

function gridSize(item: ZaohuaFurnace) {
  const yang = `${item.yang_grid_size.width}×${item.yang_grid_size.height}`
  const yin = `${item.yin_grid_size.width}×${item.yin_grid_size.height}`
  return yang === yin ? yang : `阳 ${yang} · 阴 ${yin}`
}

function Icon({ item }: { item: ZaohuaFurnace }) {
  return item.icon_url ? <img key={item.icon_url} src={item.icon_url} alt="" loading="lazy" onError={event => { event.currentTarget.style.visibility = 'hidden' }} /> : null
}

export function FurnaceTable({ data, loading, selectedId, criteria, select, change }: {
  data: ZaohuaFurnacePage | null
  loading: boolean
  selectedId?: number
  criteria: Criteria
  select: (item: ZaohuaFurnace) => void
  change: (criteria: Criteria) => void
}) {
  function sort(field: Criteria['sort_by']) {
    change({ ...criteria, sort_by: field, sort_order: criteria.sort_by === field && criteria.sort_order === 'asc' ? 'desc' : 'asc', page: 1 })
  }

  function sortHeader(field: Criteria['sort_by'], label: string) {
    const direction = criteria.sort_by === field ? criteria.sort_order === 'asc' ? 'ascending' : 'descending' : undefined
    return <th scope="col" aria-sort={direction}>
      <button type="button" onClick={() => sort(field)}>{label} <span aria-hidden="true">{direction === 'ascending' ? '↑' : direction === 'descending' ? '↓' : '↕'}</span></button>
    </th>
  }

  return <div className={styles.list} aria-busy={loading}>
    <div className={styles.tableScroll} role="region" aria-label="丹炉列表" tabIndex={0}>
      <div className={styles.tableTrack}>
        <table className="zaohua-catalog-table" aria-label="丹炉目录">
          <thead><tr>
            {sortHeader('number', '编号')}<th scope="col" className="zaohua-icon-column">图标</th><th scope="col">丹炉</th>
            {sortHeader('grade', '品级')}<th scope="col">五行</th><th scope="col">尺寸</th><th scope="col">加成</th><th scope="col">价格</th>
            <th className="zaohua-fill-column" aria-hidden="true" />
          </tr></thead>
          <tbody>{data?.items.map(item => <tr key={item.item_id} data-selected={selectedId === item.item_id} onClick={() => select(item)}>
            <td className="zaohua-number-cell">{item.display_order}</td>
            <td className="zaohua-icon-cell"><Icon item={item} /></td>
            <td><button className={styles.itemButton} type="button" aria-pressed={selectedId === item.item_id}>
              <GradeMeter rank={item.grade_rank} label={item.name} title={item.grade_name} />
            </button></td>
            <td className="zaohua-number-cell">{item.grade_rank}</td><td>{element(item)}</td><td>{gridSize(item)}</td>
            <td className={styles.effect}>{item.effect_description || '—'}</td><td className="zaohua-number-cell">{price(item.price)}</td>
            <td className="zaohua-fill-column" aria-hidden="true" />
          </tr>)}</tbody>
        </table>
      </div>
      {loading && <p className={styles.empty} role="status">正在读取丹炉列表…</p>}
      {data?.items.length === 0 && <p className={styles.empty}>没有匹配的丹炉</p>}
    </div>
    <StandardPagination page={criteria.page} pageSize={criteria.page_size} total={data?.total ?? 0} pageSizeOptions={[20, 40, 80]}
      disabled={!data} onPageChange={page => change({ ...criteria, page })}
      onPageSizeChange={pageSize => change({ ...criteria, page_size: pageSize, page: 1 })} />
  </div>
}

export function FurnaceDetail({ item }: { item: ZaohuaFurnace }) {
  return <article className={styles.detail}>
    <header className={styles.detailHead}><Icon item={item} /><div><h2>{item.name}</h2><p>{item.grade_name} · {element(item)}</p></div></header>
    <dl><dt>丹炉尺寸</dt><dd>{gridSize(item)}</dd><dt>加成</dt><dd>{item.effect_description || '—'}</dd>
      <dt>价格</dt><dd>{price(item.price)}</dd><dt>描述</dt><dd>{item.description || '—'}</dd></dl>
    <details key={item.item_id}>
      <summary>逆向来源</summary>
      <dl>{Object.entries(item.source_evidence).map(([key, value]) => <React.Fragment key={key}>
        <dt>{key}</dt><dd>{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
      </React.Fragment>)}<dt>content_hash</dt><dd>{item.content_hash}</dd></dl>
    </details>
  </article>
}
