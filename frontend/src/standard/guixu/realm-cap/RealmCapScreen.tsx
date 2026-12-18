import React from 'react'
import styles from './realm-cap.module.css'
import {
  formatAmount,
  INT_MAX,
  REALM_CAP_ROWS,
  THRESHOLD_STAGE,
} from './realmCap'

export default function RealmCapScreen() {
  return <main className={styles.page}>
    <header className={styles.head}>
      <h1>境界层数上限</h1>
    </header>
    <p className={styles.intro}>
      每个可修炼境界的门槛都是 {THRESHOLD_STAGE} 层（凡俗 0 层）。十层之后是超阶段：
      每多一层需求翻倍，没有固定上限；实际封顶来自数值溢出（int32 上限 {formatAmount(INT_MAX)}）。
      下表按单灵根玩家（需求倍率 1.0）算。
    </p>

    <section className={styles.tableSection} aria-label="各境界层数上限">
      <div className={styles.tableWrap}>
        <table className={styles.table} aria-label="各境界层数上限表">
          <thead>
            <tr>
              <th scope="col">境界</th>
              <th scope="col">第十层需求</th>
              <th scope="col">层数上限</th>
              <th scope="col">封顶层需求</th>
              <th scope="col">下一层（溢出）</th>
            </tr>
          </thead>
          <tbody>
            {REALM_CAP_ROWS.map(row => <tr key={row.id}>
              <th scope="row">{row.name}</th>
              <td>{formatAmount(row.lastStageRequirement)}</td>
              <td>{row.capStage} {row.unit}</td>
              <td>{formatAmount(row.capRequirement)}</td>
              <td>{formatAmount(row.overflowRequirement)}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className={styles.note}>
        灵根越多需求倍率越高（1 +（灵根数 − 1）/ 2），上限会再低 1~2 层；NPC 需求 ×0.8。
      </p>
    </section>

    <details className={styles.method}>
      <summary>规则说明</summary>
      <div className={styles.methodBody}>
        <p>
          炼气十层后仍可继续修到十一层、十二层……（需求 730 → 1460 → 2920 …），
          冥想/闭关走超阶段，炼气没有突破屏障。
        </p>
        <p>
          从第十一层起随时可以尝试突破；成功进入下一境界一层，超出十层的部分折算成
          OverStageShares 存下，会折算进属性和突破加成（最多 4 份）。
        </p>
        <p>
          表里「封顶层需求」是最后一个仍小于 {formatAmount(INT_MAX)} 的需求；
          再翻倍就溢出为 int.MaxValue，无法继续升层。
        </p>
      </div>
    </details>
  </main>
}
