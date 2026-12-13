import React, { useMemo, useState } from 'react'
import styles from './crit-order.module.css'
import {
  buildCritSteps,
  CRIT_DAMAGE_STEP,
  CRIT_RATE_STEP,
} from './critOrder'

const MAX_ROLLS = 30
const DEFAULT_ROLLS = 10

function percent(value: number, digits = 1): string {
  return `${value.toFixed(digits)}%`
}

export default function CritOrderScreen() {
  const [count, setCount] = useState(DEFAULT_ROLLS)
  const steps = useMemo(() => buildCritSteps(count), [count])
  const last = steps[steps.length - 1]
  const damagePositions = steps.filter(step => step.choice === 'damage').map(step => step.index)

  return <main className={styles.page}>
    <header className={styles.head}>
      <h1>暴击词条顺序</h1>
    </header>
    <p className={styles.intro}>
      初始暴击率 0%、暴击伤害 200%。词条按最高值算：暴击率 +{CRIT_RATE_STEP}%，
      暴击伤害 +{CRIT_DAMAGE_STEP}%。每一步选期望提升更大的那个。
    </p>

    <section className={styles.controls} aria-label="参数">
      <label className={styles.control}>
        <span>词条次数</span>
        <input
          type="number"
          inputMode="numeric"
          min={1}
          max={MAX_ROLLS}
          value={count}
          onFocus={event => event.currentTarget.select()}
          onChange={event => {
            const next = Number(event.target.value)
            if (Number.isFinite(next)) setCount(Math.min(MAX_ROLLS, Math.max(1, Math.round(next))))
          }}
        />
      </label>
    </section>

    <section className={styles.planSection} aria-label="词条顺序">
      <p className={styles.plan}>
        {damagePositions.length > 0
          ? <>第 <b>{damagePositions.join('、')}</b> 次点暴击伤害，其余都点暴击率。</>
          : <>这 {count} 次都点暴击率。</>}
      </p>
      {last && <p className={styles.summary}>
        {count} 次后：暴击率 {last.critRate}% · 暴击伤害 {last.critDamage}% ·
        期望伤害 {percent(last.expected * 100)}
      </p>}
    </section>

    <details className={styles.method}>
      <summary>逐次明细</summary>
      <div className={styles.tableWrap}>
        <table className={styles.table} aria-label="暴击词条逐次收益">
          <thead>
            <tr>
              <th scope="col">次数</th>
              <th scope="col">选择</th>
              <th scope="col">暴击率</th>
              <th scope="col">暴击伤害</th>
              <th scope="col">期望伤害</th>
              <th scope="col">本次提升</th>
            </tr>
          </thead>
          <tbody>
            {steps.map(step => <tr key={step.index}>
              <td>{step.index}</td>
              <th scope="row">{step.choice === 'rate' ? '暴击率' : '暴击伤害'}</th>
              <td>{step.critRate}%</td>
              <td>{step.critDamage}%</td>
              <td>{percent(step.expected * 100)}</td>
              <td>+{percent(step.gain * 100)}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
    </details>

    <details className={styles.method}>
      <summary>计算口径</summary>
      <div className={styles.methodBody}>
        <p>期望伤害倍率 = 1 + 暴击率 ×（暴击伤害 − 100%），普通命中为 100%。</p>
        <p>
          加暴击率的边际 = {CRIT_RATE_STEP}% ×（暴击伤害 − 100%）；
          加暴击伤害的边际 = 暴击率 × {CRIT_DAMAGE_STEP}%。
        </p>
        <p>
          两者互相放大：暴击率为 0 时加暴伤没有收益，所以先加暴击率；
          之后按边际大小交替，直到次数用完。
        </p>
        <p className={styles.note}>按词条最高值计算；实际随到中间值时，顺序可能小幅变化。</p>
      </div>
    </details>
  </main>
}
