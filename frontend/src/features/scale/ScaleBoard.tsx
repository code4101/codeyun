import React, { Fragment, useMemo, useState } from 'react'
import {
  bridgeOptions, everydayAnchors, findChain, findProportions, findUnit, formatSignificant,
  labelOf, resolveInput, toSuperscript, unitOptions, unitsByScale, type NamedValue, type ScaleSystem,
} from './scale'
import styles from './scaleBoard.module.css'

type Slot = 'b' | 'c' | 'd'
type Choice = { name: string; label: string }
const emptyManual = { b: '', c: '', d: '' }

function defaultUnit(system: ScaleSystem) {
  const sorted = unitsByScale(system)
  return system.defaultUnit ?? sorted.find(unit => unit.symbol === 'm')?.id ?? sorted[Math.floor(sorted.length / 2)]?.id ?? ''
}

function ReferenceSelect({ label, value, choices, onChange }: {
  label: string
  value: string
  choices: Choice[]
  onChange: (value: string) => void
}) {
  return <select aria-label={label} value={value} onChange={event => onChange(event.currentTarget.value)}>
    {!value && <option value="" disabled>选一个参照物</option>}
    {choices.map(choice => <option key={choice.name} value={choice.name}>{choice.label}</option>)}
  </select>
}

export function ScaleBoard({ system }: { system: ScaleSystem }) {
  return <SystemBoard key={system.id} system={system} />
}

function SystemBoard({ system }: { system: ScaleSystem }) {
  const [unitId, setUnitId] = useState(() => defaultUnit(system))
  const [manual, setManual] = useState(emptyManual)
  const units = useMemo(() => unitOptions(system), [system])
  const bridges = useMemo(() => bridgeOptions(system), [system])
  const references = useMemo(() => [
    ...everydayAnchors(system), ...system.rulers.filter(ruler => ruler.value >= system.visible.min),
  ].sort((left, right) => left.value - right.value)
    .map(item => ({ name: item.name, label: labelOf(system, item) })), [system])

  const unit = findUnit(system, unitId)
  const target = unit?.factor ?? null
  const result = useMemo(() => {
    if (target === null) return { pick: null, chain: null, groups: [] }
    const resolve = (slot: Slot) => manual[slot] ? resolveInput(system, manual[slot]) ?? undefined : undefined
    const b = resolve('b')
    // A fixed bridge may need multiple right-hand fractions to span the ratio.
    const chain = b ? findChain(system, target, { b }) : null
    if (chain) return { pick: null, chain, groups: chain.groups }
    const pick = findProportions(system, target, { limit: 1, fix: { b, c: resolve('c'), d: resolve('d') } })[0] ?? null
    return { pick, chain, groups: pick ? [{ c: pick.terms.c, d: pick.terms.d }] : [] }
  }, [manual, system, target])

  const { pick, chain, groups } = result
  const chosen = {
    b: manual.b || pick?.terms.b.name || '',
    c: manual.c || pick?.terms.c.name || '',
    d: manual.d || pick?.terms.d.name || '',
  }
  const calibrated = chain?.factor ?? pick?.factor ?? null
  const amount = calibrated === null ? '1' : formatSignificant(calibrated, 3)
  const amountTitle = groups.length > 0
    ? `自动微调值：${amount} ${unit?.name ?? ''} 之于 ${chosen.b}，正好等于右边 ${groups.length} 组相乘`
    : ''
  const displayGroups: { c: NamedValue; d: NamedValue; power: number }[] = []
  for (const group of groups) {
    const last = displayGroups[displayGroups.length - 1]
    if (last?.c.name === group.c.name && last.d.name === group.d.name) last.power += 1
    else displayGroups.push({ c: group.c, d: group.d, power: 1 })
  }
  const pin = (slot: Slot) => (value: string) => setManual(previous => ({ ...previous, [slot]: value }))

  return <div className={styles.scaleBoard}>
    <div className={styles.board}>
      <div className={styles.fraction}>
        <div className={styles.slot}>
          <span className={styles.amount} title={amountTitle}>{amount}</span>
          <ReferenceSelect label={`${system.title}单位`} value={unitId} choices={units} onChange={value => {
            setUnitId(value)
            setManual(emptyManual)
          }} />
        </div>
        <div className={styles.bar} />
        <ReferenceSelect label="左侧参照物" value={chosen.b} choices={bridges} onChange={pin('b')} />
      </div>
      <div className={styles.equals}>=</div>
      <div className={styles.groups}>
        {displayGroups.map(({ c, d, power }, index) => <Fragment key={`${index}-${c.name}-${d.name}`}>
          {index > 0 && <span className={styles.times}>×</span>}
          <div className={styles.fraction}>
            {chain ? <span className={styles.cell}>{labelOf(system, c)}</span>
              : <ReferenceSelect label="右侧分子" value={chosen.c} choices={references} onChange={pin('c')} />}
            <div className={styles.bar} />
            {chain ? <span className={styles.cell}>{labelOf(system, d)}</span>
              : <ReferenceSelect label="右侧分母" value={chosen.d} choices={references} onChange={pin('d')} />}
          </div>
          {power > 1 && <span className={styles.power}>{toSuperscript(power)}</span>}
        </Fragment>)}
      </div>
    </div>
    {groups.length === 0 && <p className={styles.empty}>
      {manual.b || manual.c || manual.d ? '这个组合对不上，换个参照物试试' : '这个尺度上找不到能对上的日常实物'}
    </p>}
  </div>
}
