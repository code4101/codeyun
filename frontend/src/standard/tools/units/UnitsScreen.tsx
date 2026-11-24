import React from 'react'
import { ScaleBoard } from '@/features/scale/ScaleBoard'
import { areaSystem } from '@/features/scale/dimensions/area'
import { lengthSystem } from '@/features/scale/dimensions/length'
import { massSystem } from '@/features/scale/dimensions/mass'
import { speedSystem } from '@/features/scale/dimensions/speed'
import { timeSystem } from '@/features/scale/dimensions/time'
import { volumeSystem } from '@/features/scale/dimensions/volume'
import styles from './units.module.css'

const systems = [lengthSystem, timeSystem, massSystem, areaSystem, volumeSystem, speedSystem]

export function UnitsScreen() {
  return <main className={styles.units}>
    <h1>单位比喻</h1>
    <p className={styles.intro}>「1 纳米」到底有多小？「1 吨」到底有多重？这种问题，光看字面是答不上来的。</p>
    <p className={styles.intro}>所以这里换个法子：拿你熟悉的东西去比。
      <b>一扇门是 1 毫米的两千倍，就跟一个泳池是一枚硬币的两千倍一样。</b>
    </p>
    <p className={styles.intro}>每个参照物后面都标着它实际多大，不顺眼就换一个，别的格子会跟着自动算好。</p>
    {systems.map(system => <section key={system.id} className={styles.dimension}>
      <h2>{system.title}</h2>
      <ScaleBoard system={system} />
    </section>)}
  </main>
}
