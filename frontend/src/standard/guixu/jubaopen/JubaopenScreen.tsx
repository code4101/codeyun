import React, { useEffect, useState } from 'react'
import styles from './jubaopen.module.css'
import {
  defaultConfig,
  loadConfig,
  REALM_STONE_BASE,
  REALMS,
  saveConfig,
  SLOT_CAP,
  STONE_ITEM,
  type JubaopenConfig,
  type JubaopenRealm,
} from './jubaopen'

export default function JubaopenScreen() {
  const [config, setConfig] = useState<JubaopenConfig>(loadConfig)

  useEffect(() => { saveConfig(config) }, [config])

  const base = REALM_STONE_BASE[config.realm]

  function setItem(index: number, item: string) {
    setConfig(previous => ({
      ...previous,
      items: previous.items.map((current, itemIndex) => itemIndex === index ? item : current),
    }))
  }

  return <main className={styles.page}>
    <header className={styles.head}>
      <h1>聚宝盆</h1>
      <button type="button" className={styles.reset} onClick={() => setConfig(defaultConfig())}>恢复默认</button>
    </header>
    <p className={styles.intro}>
      放入两个相同物品，隔月结算一次；默认放灵石，也可以留空。下面是接下来 11 个月的预设。
    </p>

    <section className={styles.controls} aria-label="盆的状态">
      <label className={styles.control}>
        <span>境界</span>
        <select
          value={config.realm}
          onChange={event => setConfig(previous => ({ ...previous, realm: event.target.value as JubaopenRealm }))}
        >
          {REALMS.map(realm => <option key={realm} value={realm}>{realm}</option>)}
        </select>
      </label>
      <label className={styles.control}>
        <span>已开放格</span>
        <input
          type="number"
          inputMode="numeric"
          min={1}
          max={SLOT_CAP}
          value={config.unlockedSlots}
          onFocus={event => event.currentTarget.select()}
          onChange={event => {
            const value = Number(event.target.value)
            const slots = Number.isFinite(value) ? Math.min(SLOT_CAP, Math.max(1, Math.round(value))) : 1
            setConfig(previous => ({ ...previous, unlockedSlots: slots }))
          }}
        />
      </label>
      <span className={styles.base}>
        灵石基准 {base === null ? '待确认' : `${base} / 格`}
      </span>
    </section>

    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label="聚宝盆月度预设">
        <thead>
          <tr>
            <th scope="col">月份</th>
            <th scope="col">放入</th>
            <th scope="col">灵石基准</th>
          </tr>
        </thead>
        <tbody>
          {config.items.map((item, index) => {
            const locked = index >= config.unlockedSlots
            const isStone = item.trim() === STONE_ITEM
            return <tr key={index} className={locked ? styles.locked : undefined}>
              <th scope="row">第 {index + 1} 月</th>
              <td>
                <input
                  type="text"
                  className={styles.itemInput}
                  value={item}
                  disabled={locked}
                  placeholder={locked ? '未开放' : '空'}
                  aria-label={`第 ${index + 1} 月放入`}
                  onFocus={event => event.currentTarget.select()}
                  onChange={event => setItem(index, event.target.value)}
                />
              </td>
              <td className={styles.baseCell}>
                {locked ? '—' : isStone ? (base === null ? '待确认' : `${base}`) : '—'}
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>

    <p className={styles.note}>
      隔月结算：每月 30 天、一年 12 个月，进入新月份时触发。初始 1 格，筑基起每境界可再开 2 格（需要养成），上限 11 格。
      化神、炼虚的灵石数值与实际开格规则待确认。
    </p>
  </main>
}
