import React, { Fragment, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { collectFanxiuXianyuanAtlas, getFanxiuXianyuanAtlas, type FanxiuXianyuanAtlasSnapshot,
  type FanxiuXianyuanPerson, type FanxiuXianyuanReward } from '@/api/fanxiu/xianyuan'
import type { AccountSession } from '@/features/account/accountSession'
import { canEditFanxiuActivity } from '../components/activityStatus'
import { rankingError } from '../schedule/rankingError'
import { useWikiPanelLayout, WikiPanelFeedback, WikiPanelSeparator, type WikiPanelNotice } from './wikiPanelLayout'

const giftColumns = [['仙缘', 130], ['当前', 68], ['重置段', 70], ['段成本', 112],
  ['自选匣', 70], ['悟境匣', 70], ['专项均价', 102], ['', 28]] as const
const hostileColumns = [['仙缘', 130]] as const

function count(value?: number | null) { return value == null ? '—' : Number(value).toLocaleString('zh-CN') }
function cost(person: FanxiuXianyuanPerson) {
  const costs = (person.reset_steps ?? []).map(step => step.favor_cost).filter(value => value > 0)
  if (!costs.length) return '—'
  const minimum = Math.min(...costs)
  const maximum = Math.max(...costs)
  return minimum === maximum ? count(minimum) : `${count(minimum)}–${count(maximum)}`
}

function filterPeople(people: FanxiuXianyuanPerson[], keyword: string) {
  const query = keyword.trim().toLocaleLowerCase()
  const matches = people.filter(person => !query || [
    person.name, person.npc_id, ...person.reward_kinds, ...person.rewards.map(item => item.name),
    ...(person.target_rewards ?? []).map(item => item.name),
    ...(person.selectable_rewards ?? []).flatMap(item => [item.name, ...(item.optional_items ?? []).map(option => option.name)]),
    ...(person.hobby_groups ?? []).map(item => item.name), ...(person.gift_options ?? []).map(item => item.name),
  ].some(value => String(value).toLocaleLowerCase().includes(query)))
  return {
    giftable: matches.filter(person => person.giftable && !person.hostile),
    hostile: matches.filter(person => person.hostile),
  }
}

function ItemLink({ id, name }: { id: number; name: string }) {
  return <a href={`/fanxiu/wiki?ui=1&tab=item&id=${id}`} target="_blank" rel="noopener">{name}</a>
}

function PeopleTable({ people, hostile, selected, select }: {
  people: FanxiuXianyuanPerson[]; hostile?: boolean; selected?: number; select: (id: number) => void
}) {
  const columns = hostile ? hostileColumns : giftColumns
  return <div className="wiki-panel-table-scroll">
    <table className="wiki-panel-table" aria-label={hostile ? '敌对仙缘' : '可送礼仙缘'}>
      <colgroup>{columns.map(([label, width]) => <col key={label} style={{ width }} />)}</colgroup>
      <thead><tr>{columns.map(([label], index) => <th className={index ? 'wiki-panel-number' : undefined} key={label}>{label}</th>)}</tr></thead>
      <tbody>{people.map(person => <tr key={person.npc_id} className={selected === person.npc_id ? 'is-selected' : undefined}
        tabIndex={0} onClick={() => select(person.npc_id)} onKeyDown={event => {
          if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(person.npc_id) }
        }}>
        <td>{person.name}</td>
        {!hostile && <>
          <td className="wiki-panel-number">{person.favor_level} 级</td>
          <td className="wiki-panel-number">{person.reset_steps?.length || 0}</td>
          <td className="wiki-panel-number">{cost(person)}</td>
          <td className="wiki-panel-number">{person.selectable_reward_count || 0}</td>
          <td className="wiki-panel-number">{person.wujing_selectable_reward_count || 0}</td>
          <td className="wiki-panel-number">{count(person.target_average_wujing_cost)}</td><td></td>
        </>}
      </tr>)}</tbody>
    </table>
  </div>
}

function RewardTable({ rewards, selectable }: { rewards: FanxiuXianyuanReward[]; selectable?: boolean }) {
  return <div className="wiki-panel-table-scroll">
    <table className="wiki-panel-table atlas-reward-table" aria-label={selectable ? '自选匣' : '悟境相关奖励'}>
      <colgroup><col style={{ width: 50 }} /><col style={{ width: selectable ? 150 : 180 }} /><col style={{ width: selectable ? 420 : 72 }} /></colgroup>
      <thead><tr><th className="wiki-panel-number">档</th><th>{selectable ? '自选匣' : '奖励'}</th>
        <th>{selectable ? '可选内容' : '方式'}</th></tr></thead>
      <tbody>{rewards.map(row => <tr key={row.reward_key}>
        <td className="wiki-panel-number">{row.level}</td>
        <td><ItemLink id={row.item_id} name={row.name} />{row.count > 1 && ` ×${row.count}`}</td>
        <td className={selectable ? 'atlas-optional-rewards' : undefined}>
          {selectable ? row.optional_items?.map((option, index) => <Fragment key={option.item_id}>
            {index > 0 && '、'}<ItemLink id={option.item_id} name={option.name} />
          </Fragment>) : row.target_support_mode}
        </td>
      </tr>)}</tbody>
    </table>
  </div>
}

function PersonDetail({ person, targetName }: { person: FanxiuXianyuanPerson; targetName: string }) {
  return <>
    <header className="atlas-detail-heading">
      <h2>{person.name}</h2><span>#{person.npc_id}</span>
      {person.target_recommendation_rank === 1 && <span className="atlas-recommended">首选</span>}
    </header>
    <div className="atlas-facts">
      <span>好感等级 {person.favor_level}</span>
      {!!person.reset_favor_level && <span>重置进度 {person.reset_favor_level} 级</span>}
      {person.target_best_reset_step != null && <span>推荐重置第 {person.target_best_reset_step} 段</span>}
      {person.target_cycle_favor_cost != null && <span>该段 {count(person.target_cycle_favor_cost)} 好感</span>}
      {!!person.target_cycle_reward_count && <span>该段可得 {person.target_cycle_reward_count} 个悟境匣</span>}
      {person.target_average_wujing_cost != null && <span>平均 {count(person.target_average_wujing_cost)} 好感/个</span>}
      <span>可赠 {person.gift_option_count || 0} 种</span>
      {!!person.activity_flower_gift_count && <span>瑶池仙花 {person.activity_flower_gift_count} 种</span>}
      <span>自选匣 {person.selectable_reward_count || 0} 个</span><span>悟境匣 {person.wujing_selectable_reward_count || 0} 个</span>
    </div>
    <section>
      <h3>可赠礼物</h3>
      {person.gift_restriction && <p className="atlas-restriction">{person.gift_restriction}</p>}
      {person.gift_options?.length ? <div className="wiki-panel-table-scroll">
        <table className="wiki-panel-table" aria-label="可赠礼物">
          <colgroup><col style={{ width: 92 }} /><col style={{ width: 180 }} /><col style={{ width: 72 }} /><col style={{ width: 104 }} /></colgroup>
          <thead><tr><th>喜好</th><th>礼物</th><th className="wiki-panel-number">好感</th><th>限制</th></tr></thead>
          <tbody>{person.gift_options.map(row => <tr key={row.item_id}>
            <td>{row.hobby_name}</td><td><ItemLink id={row.item_id} name={row.name} />
              {row.activity_gift && <span className="wiki-panel-tag atlas-gift-tag">瑶池仙花</span>}</td>
            <td className="wiki-panel-number">{row.favorability}</td><td>{row.career_conditional ? '流派条件' : '可赠'}</td>
          </tr>)}</tbody>
        </table>
      </div> : <p className="wiki-panel-empty">{person.no_gift_description || '该人物没有可赠礼物配置'}</p>}
    </section>
    <section>
      <h3>自选匣</h3>
      {person.selectable_rewards?.length ? <RewardTable rewards={person.selectable_rewards} selectable />
        : <p className="wiki-panel-empty">该人物没有自选匣奖励</p>}
    </section>
    {!!person.target_rewards?.length && <section>
      <h3>对 {targetName} 悟境有用</h3><RewardTable rewards={person.target_rewards} />
    </section>}
  </>
}

export default function XianyuanAtlas({ account }: { account: AccountSession }) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [snapshot, setSnapshot] = useState<FanxiuXianyuanAtlasSnapshot>()
  const [keyword, setKeyword] = useState('')
  const [selectedId, setSelectedId] = useState(0)
  const [loading, setLoading] = useState(true)
  const [collecting, setCollecting] = useState(false)
  const [notice, setNotice] = useState<WikiPanelNotice>(null)
  const collectingRequest = useRef(false)
  const mounted = useRef(false)
  const pane = useWikiPanelLayout('atlas')
  const people = snapshot?.people ?? []
  const { giftable, hostile } = filterPeople(people, keyword)
  const visible = [...giftable, ...hostile]
  const selected = visible.find(person => person.npc_id === selectedId) ?? visible[0]
  const target = snapshot?.target_gongfa
  const targetName = target?.name || '悟境'

  useEffect(() => {
    const generation = account.getGeneration()
    let cancelled = false
    mounted.current = true
    const current = () => !cancelled && account.getGeneration() === generation
    void getFanxiuXianyuanAtlas().then(result => {
      if (current()) setSnapshot(result)
    }).catch(error => {
      if (current()) setNotice({ error: true, text: rankingError(error, '读取仙缘图鉴失败') })
    }).finally(() => {
      if (current()) setLoading(false)
    })
    return () => { mounted.current = false; cancelled = true }
  }, [account])

  async function collect() {
    if (collectingRequest.current || loading || !canEditFanxiuActivity(account.getSnapshot().user)) return
    const generation = account.getGeneration()
    const current = () => mounted.current && account.getGeneration() === generation
    collectingRequest.current = true
    setCollecting(true)
    setNotice(null)
    try {
      const result = await collectFanxiuXianyuanAtlas()
      if (!current()) return
      setSnapshot(result)
      setNotice({ text: `已更新 ${result.runtime_item_count} 位已开放仙缘` })
    } catch (error) {
      if (current()) setNotice({ error: true, text: rankingError(error, '更新仙缘图鉴失败') })
    } finally {
      collectingRequest.current = false
      if (current()) setCollecting(false)
    }
  }

  return <section className="wiki-atlas-panel" ref={pane.root} aria-label="仙缘图鉴" aria-busy={loading}>
    <header className="wiki-atlas-toolbar">
      <span>{snapshot?.runtime_updated_at
        ? new Date(snapshot.runtime_updated_at * 1000).toLocaleString('zh-CN', { hour12: false }) : '尚未更新'}</span>
      <div className="wiki-atlas-actions">
        <input type="search" value={keyword} aria-label="搜索人物或储物" placeholder="搜索人物或储物" onChange={event => {
          const next = event.target.value
          setKeyword(next)
          const matches = filterPeople(people, next)
          const candidates = [...matches.giftable, ...matches.hostile]
          if (!candidates.some(person => person.npc_id === selected?.npc_id)) setSelectedId(candidates[0]?.npc_id ?? 0)
        }} />
        {canEditFanxiuActivity(user) && <button type="button" className="wiki-panel-primary is-plain" disabled={loading || collecting}
          onClick={() => { void collect() }}>{collecting ? '正在更新…' : '从游戏更新'}</button>}
      </div>
    </header>
    <WikiPanelFeedback notice={notice} />
    <div className={`wiki-panel-body${pane.resizing ? ' is-resizing' : ''}`}>
      <div className="wiki-atlas-list" style={{ height: pane.height }}>
        {visible.length ? <div className="atlas-relation-tables">
          <section>
            <h3>可送礼{target && <span>当前专项：第 {target.upgrade_index} 本 · {targetName}悟境</span>}</h3>
            <PeopleTable people={giftable} selected={selected?.npc_id} select={setSelectedId} />
          </section>
          <section className="atlas-hostile"><h3>敌对</h3>
            <PeopleTable people={hostile} hostile selected={selected?.npc_id} select={setSelectedId} />
          </section>
        </div> : <p className="wiki-panel-empty">{loading ? '正在读取仙缘图鉴…' : '尚无匹配仙缘'}</p>}
      </div>
      <WikiPanelSeparator controls={pane.separator} />
      <div className="wiki-atlas-detail">{selected ? <PersonDetail person={selected} targetName={targetName} />
        : <p className="wiki-panel-empty">选择一位仙缘查看详情</p>}</div>
    </div>
  </section>
}
