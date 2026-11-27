import React, { useEffect, useMemo, useState } from 'react'
import {
  getFanxiuPlayerProfiles, getFanxiuServerRelations, type FanxiuPlayerProfileRecordListResponse,
  type FanxiuServerRelationGroup,
} from '@/api/fanxiu/players'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { stableHash32 } from '@/utils/stableVisualColor'
import { formatFanxiuGameNumber } from '../numberFormat'
import { rankingError } from '../schedule/rankingError'
import { NativeCatalogSearch, wikiQueryValue } from './NativeCatalogSearch'
import {
  currentPlayerProfiles, isPlayerProfileMetricFreshToday, playerProfileBattleValue, playerProfileCultivationText,
  playerProfileServerText, playerProfileTimestamp, playerProfileUserKey, rankPlayerProfiles, type PlayerProfileSort,
} from './playerProfile'
import './playerProfilePanel.css'

const pageSize = 50
const colors = ['#b42318', '#b54708', '#027a48', '#047481', '#175cd3', '#5925dc',
  '#c11574', '#7a2e0e', '#2663a6', '#6a1b9a', '#0f766e', '#9f1239']
const realms = ['炼气', '筑基', '结丹', '元婴', '化神', '炼虚', '合体', '大乘', '真仙', '金仙']

function observedTime(value: string) {
  const match = value.trim().match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/)
  if (!match) return value.trim() || '-'
  const [, year, month, day, hour, minute] = match
  const now = new Date()
  if (Number(year) !== now.getFullYear()) return `${year}-${month}-${day}`
  if (Number(month) === now.getMonth() + 1 && Number(day) === now.getDate()) return `${hour}:${minute}`
  return `${month}-${day}`
}

function ServerRelations({ groups }: { groups: FanxiuServerRelationGroup[] }) {
  return <section className="player-server-relation-tree" aria-label="区服关系">
    <header><strong>区服关系</strong><span>越靠上越友好、越受保护</span></header>
    <ul>{groups.map(group => <li key={group.key}>
      <div className="player-server-relation-group">{group.label}</div>
      <ul>{group.children.map(child => <li key={child.key}>
        <div>{child.label}</div>
        {!!child.servers?.length && <ul>{child.servers.map(server => <li key={server.server_id}>
          <div><span>{server.server_order}</span>{server.server_name}</div>
        </li>)}</ul>}
      </li>)}</ul>
    </li>)}</ul>
  </section>
}

export default function PlayerProfilePanel({ account, route }: Pick<ReactRouteServices, 'account' | 'route'>) {
  const routeQuery = wikiQueryValue(route.query.q)
  const [query, setQuery] = useState(routeQuery)
  const [snapshot, setSnapshot] = useState<FanxiuPlayerProfileRecordListResponse>()
  const [groups, setGroups] = useState<FanxiuServerRelationGroup[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [sort, setSort] = useState<PlayerProfileSort>('battle_desc')
  const [page, setPage] = useState(1)

  useEffect(() => { setQuery(routeQuery); setPage(1) }, [routeQuery])
  useEffect(() => {
    const generation = account.getGeneration()
    let cancelled = false
    let timer: number | undefined
    const current = () => !cancelled && account.getGeneration() === generation
    async function read(initial: boolean) {
      try {
        const [profiles, relations] = await Promise.all([getFanxiuPlayerProfiles(), getFanxiuServerRelations()])
        if (!current()) return
        setSnapshot(profiles)
        setGroups(relations.groups ?? [])
        setError('')
      } catch (cause) {
        if (initial && current()) setError(rankingError(cause, '读取玩家面板快照失败'))
      } finally {
        if (current()) {
          if (initial) setLoading(false)
          timer = window.setTimeout(() => { void read(false) }, 15000)
        }
      }
    }
    void read(true)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [account])

  const rows = useMemo(() => currentPlayerProfiles(snapshot?.records ?? [], snapshot?.daily_records ?? [],
    snapshot?.xianlv_team_records ?? []), [snapshot])
  const ranked = useMemo(() => rankPlayerProfiles(rows, query, sort), [rows, query, sort])
  const maxPage = Math.max(1, Math.ceil(ranked.length / pageSize))
  const currentPage = Math.min(page, maxPage)
  useEffect(() => { if (page > maxPage) setPage(maxPage) }, [page, maxPage])
  const displayed = ranked.slice((currentPage - 1) * pageSize, currentPage * pageSize)
  const latest = rows.reduce<typeof rows[number] | undefined>((value, row) =>
    !value || playerProfileTimestamp(row) > playerProfileTimestamp(value) ? row : value, undefined)

  function filter(value: string) { setQuery(value); setPage(1) }
  function choose(value: PlayerProfileSort) { setSort(value); setPage(1) }
  function sortButton(label: string, value: PlayerProfileSort) {
    return <button type="button" aria-pressed={sort === value} onClick={() => choose(value)}>
      {label}{sort === value && value !== 'battle_desc' ? ' ↑' : ''}
    </button>
  }

  return <>
    <NativeCatalogSearch tab="player_profile" query={query} placeholder="搜索玩家 / 角色ID / 区服 / 日期" loading={loading}
      total={ranked.length} resultUnit="条面板" onChange={filter} onSearch={filter} />
    <section className="wiki-player-profile" aria-label="玩家面板" aria-busy={loading}>
      <header className="player-profile-heading">
        <h3>玩家面板</h3>
        <span>{snapshot?.count
          ? latest?.observed_at ? `最新更新 ${observedTime(latest.observed_at)}` : '还没有有效玩家面板记录'
          : '还没有解析到玩家面板快照'}</span>
      </header>
      {error && <p role="alert">{error}</p>}
      {groups.length > 0 && <ServerRelations groups={groups} />}
      {displayed.length > 0 ? <section className="player-profile-group">
        <header><h4>全部区服</h4><span>{displayed.length} 条</span></header>
        <div className="wiki-player-profile-scroll">
          <table aria-label="玩家排名">
            <thead><tr>
              <th className="profile-numeric">{sortButton('#', 'battle_desc')}</th>
              <th>{sortButton('区服', 'server_asc')}</th><th>{sortButton('玩家', 'name_asc')}</th>
              <th>{sortButton('境界', 'cultivation_asc')}</th>
              <th className="profile-numeric" aria-sort={sort === 'battle_desc' ? 'descending' : sort === 'battle_asc' ? 'ascending' : 'none'}>
                <button type="button" aria-pressed={sort.startsWith('battle')} onClick={() => choose(sort === 'battle_desc' ? 'battle_asc' : 'battle_desc')}>
                  战力{sort === 'battle_desc' ? ' ↓' : sort === 'battle_asc' ? ' ↑' : ''}
                </button>
              </th>
              <th className="profile-numeric">仙侣战力</th>
            </tr></thead>
            <tbody>{displayed.map(({ row, rank }) => {
              const server = playerProfileServerText(row)
              const serverColor = colors[stableHash32(`server:${server || row.server || ''}`) % colors.length]
              const cultivation = playerProfileCultivationText(row)
              const realm = realms.find(item => cultivation.startsWith(item)) || cultivation
              const realmColor = colors[(stableHash32(`cultivation:${realm}`) + 8) % colors.length]
              const team = Number(row.xianlv_team_fight_score_max)
              const value = playerProfileBattleValue(row)
              return <tr key={playerProfileUserKey(row)}>
                <td className="profile-index">{rank}</td><td style={{ color: serverColor }}>{server || '-'}</td>
                <td style={{ color: serverColor }} className="profile-name">{row.name || '-'}</td>
                <td style={{ color: realmColor }}>{cultivation || '-'}</td>
                <td className={`profile-metric${isPlayerProfileMetricFreshToday(row, 'observed_at') ? '' : ' is-stale'}`}>
                  {value === null ? '-' : formatFanxiuGameNumber(value) || row.battle_score_text || '-'}
                </td>
                <td className={`profile-metric${isPlayerProfileMetricFreshToday(row, 'xianlv_team_observed_at') ? '' : ' is-stale'}`}>
                  {Number.isFinite(team) && team > 0 ? formatFanxiuGameNumber(team) || row.xianlv_team_fight_score_text || '-' : '-'}
                </td>
              </tr>
            })}</tbody>
          </table>
        </div>
        <StandardPagination page={currentPage} pageSize={pageSize} total={ranked.length} showPageSize={false}
          showFixedPageSize onPageChange={setPage} />
      </section> : !loading && !error && <p className="profile-empty">{rows.length ? '没有匹配的玩家面板'
        : '数据库里还没有解析出的玩家面板记录，后台采集到增量后会自动进入这里。'}</p>}
    </section>
  </>
}
