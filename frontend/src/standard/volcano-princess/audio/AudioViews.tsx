import React from 'react'
import type { VolcanoPrincessAudioEntry } from '@/api/volcanoPrincess'
import { categories, type AudioSort } from './audioQuery'

function formatDuration(seconds: number) {
  const rounded = Math.max(0, Math.round(seconds))
  return [Math.floor(rounded / 60), rounded % 60].map(part => String(part).padStart(2, '0')).join(':')
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

const columns = [['path_id', '对象 ID'], ['name', '名称'], ['', '分组'], ['duration', '时长'], ['', '播放']] as const

export function AudioTable({ rows, selected, playing, sort, order, loading, sortRows, select, toggle }: {
  rows: VolcanoPrincessAudioEntry[]; selected: number | null; playing: number | null; sort: AudioSort; order: 'asc' | 'desc'; loading: boolean
  sortRows: (sort: AudioSort) => void; select: (entry: VolcanoPrincessAudioEntry) => void; toggle: (entry: VolcanoPrincessAudioEntry) => void
}) {
  return <table aria-label="音频列表" aria-busy={loading}>
    <colgroup><col className="id-col" /><col className="name-col" /><col className="category-col" /><col className="duration-col" /><col className="playback-col" /><col className="fill-col" /></colgroup>
    <thead><tr>{columns.map(([key, label]) => <th scope="col" key={label} className={label === '播放' ? 'playback-head' : undefined}
      aria-sort={sort === key ? (order === 'asc' ? 'ascending' : 'descending') : undefined}>
      {key ? <button type="button" onClick={() => sortRows(key)}>{label}{sort === key && <span aria-hidden="true"> {order === 'asc' ? '↑' : '↓'}</span>}</button> : label}
    </th>)}<td aria-hidden="true" /></tr></thead>
    <tbody>{rows.map(entry => {
      const active = selected === entry.path_id
      const pause = playing === entry.path_id
      return <tr key={entry.path_id} className={active ? 'selected' : undefined} onClick={() => select(entry)}>
        <td className="mono">{entry.path_id}</td><td className="entry-name"><button type="button" className="entry-select" title={entry.name}
          aria-pressed={active} onClick={event => { event.stopPropagation(); select(entry) }}>{entry.name}</button></td>
        <td><span className="category-label">{categories[entry.category]}</span></td><td className="mono">{formatDuration(entry.duration_seconds)}</td>
        <td className="playback-cell"><button type="button" className={`inline-play-button${pause ? ' active' : ''}`} aria-label={`${pause ? '暂停' : '播放'} ${entry.name}`}
          onClick={event => { event.stopPropagation(); toggle(entry) }}><span aria-hidden="true">{pause ? 'Ⅱ' : '▶'}</span></button></td><td aria-hidden="true" />
      </tr>
    })}
    {!rows.length && !loading && <tr><td className="empty-row" colSpan={6}>没有符合条件的音频</td></tr>}</tbody>
  </table>
}

export function AudioDetails({ entry }: { entry: VolcanoPrincessAudioEntry }) {
  return <>
    <dl className="detail-fields">
      <div><dt>时长</dt><dd>{formatDuration(entry.duration_seconds)}</dd></div>
      <div><dt>声道</dt><dd>{entry.channels}</dd></div>
      <div><dt>采样率</dt><dd>{entry.frequency_hz.toLocaleString()} Hz</dd></div>
      <div><dt>预览大小</dt><dd>{formatBytes(entry.media_bytes)}</dd></div>
    </dl>
    <details className="source-evidence">
      <summary>逆向来源</summary>
      <dl>
        <div><dt>源资产</dt><dd>{entry.source_asset}</dd></div>
        <div><dt>对象键</dt><dd>{entry.id}</dd></div>
        <div><dt>媒体 SHA-256</dt><dd className="hash">{entry.media_sha256}</dd></div>
      </dl>
    </details>
  </>
}
