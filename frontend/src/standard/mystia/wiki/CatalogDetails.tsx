import React, { type ReactNode } from 'react'
import { assetUrl, cookerIcon, detailEntries, fieldLabel, formatProbability, imagePreviewStyle, itemIcon, itemPlate,
  normalizeDisplayText, previewImage, record, requestRows, requestWeightLabel, rowTitle, type Row, type TabConfig } from './catalogModel'

const text = normalizeDisplayText

export function CatalogDetails({ row, tab }: { row: Row; tab: TabConfig }) {
  const preview = previewImage(row, tab)
  const previewUrl = assetUrl(preview)
  const iconUrl = assetUrl(itemIcon(row)), plateUrl = assetUrl(itemPlate(row)), cookerUrl = assetUrl(cookerIcon(row))
  const audio = tab.assetMode === 'audio' ? assetUrl(row) : undefined
  const portraits = tab.kind === 'special_guests' ? requestRows(record(row.assets)?.portraits) : []
  const descriptions = tab.kind === 'special_guests' && Array.isArray(row.description_parts) && row.description_parts.length
    ? row.description_parts : row.description ? [row.description] : []
  return <div>
    <div className="detail-title"><span className="mono">#{text(row.id ?? row.path)}</span><h2>{rowTitle(row, tab)}</h2></div>
    {previewUrl && <div className="asset-preview"><img src={previewUrl} style={imagePreviewStyle(preview)} alt={rowTitle(row, tab)} /></div>}
    {iconUrl && plateUrl && <div className="asset-pair"><img src={iconUrl} alt="图标" /><img src={plateUrl} alt="餐盘" />
      {cookerUrl && <img src={cookerUrl} alt="厨具" />}</div>}
    {portraits.length > 0 && <div className="portrait-gallery">{portraits.map((portrait, index) => <figure key={`${portrait.path ?? ''}:${index}`}>
      <img src={assetUrl(portrait)} alt="" loading="lazy" /><figcaption>{text(portrait.name)}</figcaption>
    </figure>)}</div>}
    {audio && <audio className="audio-player" aria-label="素材试听" src={audio} controls preload="metadata" />}
    {descriptions.length > 0 && <div className="description-group">{descriptions.map((part, index) => <p key={index} className="description">{text(part)}</p>)}</div>}
    {tab.kind === 'special_guests' && <GuestDetails row={row} />}
    {tab.kind === 'locations' && <LocationDetails row={row} />}
    <dl>{detailEntries(row, tab.kind).map(([key, value], index) => <React.Fragment key={`${key}:${index}`}><dt>{key}</dt><dd>{value}</dd></React.Fragment>)}</dl>
  </div>
}

function RecordsTable({ title, columns, rows, classes, spawn = false }: {
  title: string; columns: string[]; rows: ReactNode[][]; classes?: string[]; spawn?: boolean
}) {
  if (rows.length === 0) return null
  return <section className={spawn ? 'spawn-section' : 'spell-section'}>
    <h3>{title}</h3>
    <table className={spawn ? 'spawn-table' : 'spell-table'} aria-label={title}>
      <thead><tr>{columns.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex} className={classes?.[cellIndex]}>{cell}</td>)}</tr>)}</tbody>
    </table>
  </section>
}

function GuestDetails({ row }: { row: Row }) {
  const spells = requestRows(row.spells).map(spell => [text(spell.type_label), text(spell.name), text(spell.description)])
  const orders = (value: unknown) => requestRows(value, true).map(request => [text(request.tag || '-'), requestWeightLabel(request.weight), text(request.line)])
  const favors = requestRows(row.requests).map(request => [
    `Lv${text(request.level)}`, text(request.kind_label), Array.isArray(request.lines) ? request.lines.map(text).join('\n') : '',
  ])
  const lines = Array.isArray(row.conversations) ? row.conversations.map(text) : []
  const evaluations = Object.entries(record(row.evaluations) ?? {})
  return <>
    <RecordsTable title="符卡" columns={['类型', '名称', '效果']} classes={['', 'name-cell', 'spell-description']} rows={spells} />
    <RecordsTable title="下单请求" columns={['标签', '权重', '台词']} classes={['name-cell', 'mono', 'spell-description']} rows={orders(row.food_tag_requests)} />
    <RecordsTable title="饮品点单请求" columns={['标签', '权重', '台词']} classes={['name-cell', 'mono', 'spell-description']} rows={orders(row.beverage_tag_requests)} />
    <RecordsTable title="好感请求" columns={['等级', '类型', '内容']} classes={['mono', '', 'spell-description']} rows={favors} />
    {lines.length > 0 && <section className="spell-section"><h3>闲聊台词</h3><ol className="line-list">
      {lines.map((line, index) => <li key={index}>{line}</li>)}</ol></section>}
    {evaluations.length > 0 && <section className="spell-section"><h3>评价台词</h3><dl className="line-dl">
      {evaluations.map(([key, value]) => <React.Fragment key={key}><dt>{fieldLabel(key, 'special_guests')}</dt><dd>{text(value)}</dd></React.Fragment>)}</dl></section>}
  </>
}

function LocationDetails({ row }: { row: Row }) {
  function icon(guest: Row) {
    const url = assetUrl(itemIcon(guest))
    return url ? <img src={url} alt="" loading="lazy" /> : null
  }

  const guests = requestRows(row.normal_guests).map(guest => [icon(guest), text(guest.name), text(guest.weight), formatProbability(guest.probability)])
  const special = requestRows(row.special_guests).map(guest => [icon(guest), text(guest.name), formatProbability(guest.probability),
    [guest.only_spawn_after_unlocking ? '解锁后' : '', guest.only_spawn_when_place_recorded ? '记录地点后' : ''].filter(Boolean).join('、')])
  return <div className="spawn-sections">
    <RecordsTable spawn title="普通客人" columns={['图', '客人', '权重', '抽取占比']} classes={['spawn-thumb', '', 'mono', 'mono']} rows={guests} />
    <RecordsTable spawn title="稀客" columns={['图', '角色', '每次抽取概率', '条件']} classes={['spawn-thumb', '', 'mono', '']} rows={special} />
  </div>
}
