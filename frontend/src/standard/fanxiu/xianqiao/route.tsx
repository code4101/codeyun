import React, { useEffect, useState, type ReactNode } from 'react'
import { isAxiosError } from 'axios'
import {
  getFanxiuXianqiaoMechanics,
  type FanxiuXianqiaoMechanics,
  type FanxiuXianqiaoSystem,
} from '@/api/fanxiu/xianqiao'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import './xianqiao.css'

const SYSTEM_STORAGE_KEY = 'fanxiu:xianqiao:selected-system'

function storedSystemId() {
  try {
    return Number(window.localStorage.getItem(SYSTEM_STORAGE_KEY) ?? 1)
  } catch {
    return 1
  }
}

function businessText(value: string) {
  return value.replace(/拾层/g, '十层').replace(/\|/g, '；')
}

function levelList(values: number[]) {
  return values.length ? values.map(value => `${value}级`).join('、') : '—'
}

function readError(error: unknown) {
  const detail = isAxiosError<{ detail?: unknown }>(error) ? error.response?.data?.detail : null
  if (typeof detail === 'string' && detail) return detail
  if (error instanceof Error && error.message) return error.message
  return '仙窍系统数据读取失败'
}

interface MechanicsTableProps {
  headingId: string
  className: string
  children: ReactNode
}

function MechanicsTable({ headingId, className, children }: MechanicsTableProps) {
  return <div className={`mechanics-table-scroll ${className}`} role="region" aria-labelledby={headingId} tabIndex={0}>
    <table aria-labelledby={headingId}>{children}</table>
  </div>
}

interface RealmOverviewProps {
  systems: FanxiuXianqiaoSystem[]
  selectedId: number
  onSelect: (id: number) => void
}

function RealmOverview({ systems, selectedId, onSelect }: RealmOverviewProps) {
  return <section className="realm-overview">
    <h3 id="xianqiao-realm">境界、体系与六个部位</h3>
    <p>数值为各部位修满五重所需的累计溢出修为。</p>
    <MechanicsTable headingId="xianqiao-realm" className="realm-table-scroll">
      <thead>
        <tr>
          <th scope="col">境界瓶颈</th>
          <th scope="col">仙窍体系</th>
          {systems[0]?.parts.map(part => <th scope="col" key={part.id}>{part.name}</th>)}
        </tr>
      </thead>
      <tbody>
        {systems.map(system => {
          const [name, realm] = system.name.split('·')
          const selected = system.id === selectedId
          return <tr key={system.id} className={selected ? 'active' : undefined}>
            <td>{realm}十层圆满</td>
            <td><button type="button" aria-pressed={selected} onClick={() => onSelect(system.id)}>{name}</button></td>
            {system.parts.map(part => <td key={part.id}>{formatChineseCompactNumber(part.total_exp)}</td>)}
          </tr>
        })}
      </tbody>
    </MechanicsTable>
  </section>
}

function ElementEffects({ system }: { system: FanxiuXianqiaoSystem }) {
  const levels = system.elements[0]?.levels ?? []
  return <section>
    <h3 id="xianqiao-elements">{system.name.split('·')[0]}五行周天</h3>
    <MechanicsTable headingId="xianqiao-elements" className="element-table-scroll">
      <colgroup>
        <col className="element-name-col" />
        <col className="element-summary-col" />
        {levels.map(level => <col key={level.level} className="element-level-col" />)}
      </colgroup>
      <thead>
        <tr>
          <th scope="col">元素</th>
          <th scope="col">主要作用</th>
          {levels.map(level => <th scope="col" key={level.level}>{level.required_count}个 · {level.level}级</th>)}
        </tr>
      </thead>
      <tbody>
        {system.elements.map(element => <tr key={element.id}>
          <td><b>{element.name}</b></td>
          <td>{element.purpose}</td>
          {element.levels.map(level => <td key={level.level}>{businessText(level.effect)}</td>)}
        </tr>)}
      </tbody>
    </MechanicsTable>
    <p className="element-note">只统计当前仙窍体系已穿戴仙纹上的元素；五种元素分别累计，互不合并。单系达到3/6/9/12个时，依次激活1/2/3/4级效果。</p>
    <p className="element-note"><b>毕业配置：</b>六个部位各装备满强化仙品仙纹，共6个部位 × 6个元素槽 = 36槽。目标配置为12金、12水、12火，三系均激活4级周天；土、木完全不需要。</p>
  </section>
}

function Progression() {
  return <section className="progression-section">
    <h3>养成顺序</h3>
    <ol>
      <li><b>前期集中元素：</b>仙品尚未成套时，优先把同一种元素凑到更高档位；6个同元素优于3个 + 3个，9个同元素优于6个 + 3个。</li>
      <li><b>清理过渡仙纹：</b>绝品及以下可直接分解；仙品只保留不含木、土，并能为金、水、火毕业配置提供有效元素槽的仙纹。</li>
      <li><b>强化控制投入：</b>先强化确定会长期使用的仙品；冲最后一个元素槽成本很高，只投入毕业候选。分解仅返还80%已投入强化经验。</li>
    </ol>
  </section>
}

function XianqiaoTrial({ systems, trial }: Pick<FanxiuXianqiaoMechanics, 'systems' | 'trial'>) {
  const weeklyBuffs = trial.buffs.filter(item => item.kind === '周天增益')
  const difficultyBuffs = trial.buffs.filter(item => item.kind === '难度选项')
  const systemNames = new Map(systems.map(system => [system.id, system.name.split('·')[0]]))

  return <section>
    <h3 id="xianqiao-trial">仙窍试炼</h3>
    <MechanicsTable headingId="xianqiao-trial" className="trial-table-scroll">
      <thead>
        <tr>
          <th scope="col">仙窍体系</th>
          <th scope="col">试炼类型</th>
          <th scope="col">试炼目标</th>
          <th scope="col">开启条件</th>
          <th scope="col">难度与结算</th>
        </tr>
      </thead>
      <tbody>
        {trial.modes.map(mode => <tr key={mode.id}>
          <td><b>{systemNames.get(mode.system_id) ?? `体系${mode.system_id}`}</b></td>
          <td>{mode.group}</td>
          <td>{mode.enemy}</td>
          <td>{businessText(mode.unlock_text)}</td>
          <td>{mode.reward_tier_count
            ? <>难度{mode.difficulty_min}–{mode.difficulty_max}，共{mode.reward_tier_count}档奖励</>
            : '按通关时间和活动任务结算'}</td>
        </tr>)}
      </tbody>
    </MechanicsTable>
    <ul className="trial-notes">
      <li><b>奖励次数：</b>每日有{trial.daily_reward_times}次奖励次数。</li>
      <li><b>周天增益：</b>{weeklyBuffs.map(item => item.description.replace('【%s】', '')).join('、')}；消耗五行周天带来的增益点。</li>
      <li><b>难度换奖励：</b>可指定掉落元素，并从{difficultyBuffs.length - 1}类怪物强化中逐级加码；总点数决定常规试炼奖励档。</li>
    </ul>
  </section>
}

function WareQualities({ qualities }: Pick<FanxiuXianqiaoMechanics, 'qualities'>) {
  return <section>
    <h3 id="xianqiao-qualities">仙纹品质与强化</h3>
    <p className="section-description">高品质不只多槽位，强化上限和副属性次数也会增加；分解时返还已投入经验的80%，再加仙纹自身经验。</p>
    <MechanicsTable headingId="xianqiao-qualities" className="quality-table-scroll">
      <thead>
        <tr>
          <th scope="col">品质</th>
          <th scope="col">满级</th>
          <th scope="col">元素槽</th>
          <th scope="col">扩槽等级</th>
          <th scope="col">副属性</th>
          <th scope="col">满级经验</th>
          <th scope="col">自身经验</th>
        </tr>
      </thead>
      <tbody>
        {qualities.map(quality => <tr key={quality.quality}>
          <td><span className={`quality quality--${quality.quality}`}>{quality.name}</span></td>
          <td>{quality.max_level}级</td>
          <td>{quality.initial_element_slots} → {quality.element_slots}</td>
          <td>{levelList(quality.element_unlock_levels)}</td>
          <td>{quality.initial_side_attributes}条起始；{levelList(quality.side_attribute_unlock_levels)}新增</td>
          <td>{formatChineseCompactNumber(quality.total_upgrade_exp)}</td>
          <td>{formatChineseCompactNumber(quality.base_feed_exp)}</td>
        </tr>)}
      </tbody>
    </MechanicsTable>
  </section>
}

function MechanicsContent({ mechanics }: { mechanics: FanxiuXianqiaoMechanics }) {
  const [selectedId, setSelectedId] = useState(storedSystemId)
  const { systems, trial, qualities } = mechanics
  const selectedSystem = systems.find(system => system.id === selectedId) ?? systems[0]
  if (!selectedSystem) return null

  const selectSystem = (id: number) => {
    setSelectedId(id)
    try {
      window.localStorage.setItem(SYSTEM_STORAGE_KEY, String(id))
    } catch {
      // The current selection still works if the browser blocks persistent storage.
    }
  }

  return <>
    <RealmOverview systems={systems} selectedId={selectedSystem.id} onSelect={selectSystem} />
    <ElementEffects system={selectedSystem} />
    <Progression />
    <XianqiaoTrial systems={systems} trial={trial} />
    <WareQualities qualities={qualities} />
  </>
}

type MechanicsLoad =
  | { status: 'loading' }
  | { status: 'ready'; mechanics: FanxiuXianqiaoMechanics }
  | { status: 'error'; message: string }

export default function FanxiuXianqiaoMechanicsPage() {
  const [load, setLoad] = useState<MechanicsLoad>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    getFanxiuXianqiaoMechanics().then(
      mechanics => {
        if (active) setLoad({ status: 'ready', mechanics })
      },
      error => {
        if (active) setLoad({ status: 'error', message: readError(error) })
      },
    )
    return () => { active = false }
  }, [attempt])

  const retry = () => {
    setLoad({ status: 'loading' })
    setAttempt(previous => previous + 1)
  }

  return <main className="xianqiao-page">
    <header><h2>仙窍系统</h2></header>
    {load.status === 'loading' && <div className="state-panel" role="status">正在整理仙窍系统…</div>}
    {load.status === 'error' && <div className="state-panel state-panel--error">
      <span role="alert">{load.message}</span>
      <button type="button" onClick={retry}>重新读取机制</button>
    </div>}
    {load.status === 'ready' && <MechanicsContent mechanics={load.mechanics} />}
  </main>
}
