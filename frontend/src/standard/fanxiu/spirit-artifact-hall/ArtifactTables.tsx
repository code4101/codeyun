import React from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { artifactParts, type Artifact, type ArtifactPart, type SourceRow } from './spiritArtifactPresentation'
import styles from './spiritArtifactHall.module.css'

const stages = [
  { name: '错升', rule: '已突破，但本灵器 A 类未全部满／巅', note: '当前自动处理采用重置策略；高级补救由用户手动处理。' },
  { name: '初始', rule: '<1 阶', note: '阶数指红色本体阶数，无红色记为 0 阶。' },
  { name: '预备', rule: '≥1 阶', note: '1–4 阶五条属性，5 阶起六条。' },
  { name: '突破', rule: '本灵器全部 A 类满／巅且已突破', note: '' },
  { name: '无双', rule: '突破 + 灵器无双', note: '—' },
  { name: '道威', rule: '无双 + 混沌道威', note: '—' },
  { name: '巅峰', rule: '道威 + 巅词条', note: '—' },
]

function Stage({ name }: { name: string }) {
  return <span className={styles.stage} data-stage={name}>{name}</span>
}

export function SourceMatrix({ label, rows, showQuantity = false }: {
  label: string
  rows: SourceRow[]
  showQuantity?: boolean
}) {
  return <CatalogViewport label={label}>
    <table className={styles.sources} aria-label={label}>
      <thead><tr>
        <th scope="col">{showQuantity ? '箱子' : '灵器'}</th>
        {showQuantity && <th scope="col">数量</th>}
        {artifactParts.map(part => <th key={part} scope="col">{part}</th>)}
      </tr></thead>
      <tbody>{rows.map(row => <tr key={row.name}>
        <th scope="row">{row.name}</th>
        {showQuantity && <td>{row.quantity}</td>}
        {row.cells.map((cell, index) => <td key={index} title={cell?.title}>{cell?.text}</td>)}
      </tr>)}</tbody>
    </table>
  </CatalogViewport>
}

function PartSummary({ part, order, position }: { part: ArtifactPart; order: number; position: number }) {
  return <div className={styles.part} title={`${order}-${position} ${part.name}`}>
    <Stage name={part.stage} />
    <div className={styles.levels}>
      <span>{part.name}</span>
      <span data-rank={part.rank >= 5 ? 'unlocked' : part.rank >= 1 ? 'started' : undefined}>{part.rank}阶</span>
      <span data-realm={part.realm >= 2 ? 'skilled' : part.realm === 1 ? 'unlocked' : undefined}>{part.realm}境</span>
    </div>
  </div>
}

export function ArtifactOverview({ artifacts }: { artifacts: Artifact[] }) {
  return <>
    <CatalogViewport label="灵器总览表">
      <table className={styles.overview} aria-label="灵器总览">
        <thead><tr>
          <th scope="col">灵器</th>{artifactParts.map(part => <th key={part} scope="col">{part}</th>)}
        </tr></thead>
        <tbody>{artifacts.map(artifact => <tr key={artifact.order}>
          <th scope="row">
            {artifact.order} {artifact.name}
            {artifact.coreAttributes.length > 0 && <div className={styles.attributes}>{artifact.coreAttributes.join('、')}</div>}
          </th>
          {artifact.cells.map((part, index) => <td key={index}>{part &&
            <PartSummary part={part} order={artifact.order} position={index + 1} />}</td>)}
        </tr>)}</tbody>
      </table>
    </CatalogViewport>
    <h3 className={styles.stageHeading}>阶段说明</h3>
    <CatalogViewport label="阶段说明表">
      <table className={styles.rules} aria-label="阶段说明">
        <thead><tr><th scope="col">序号</th><th scope="col">阶段</th><th scope="col">分类规则</th><th scope="col">备注</th></tr></thead>
        <tbody>{stages.map((stage, index) => <tr key={stage.name}>
          <td>{index + 1}</td><th scope="row"><Stage name={stage.name} /></th><td>{stage.rule}</td><td>{stage.note}</td>
        </tr>)}</tbody>
      </table>
    </CatalogViewport>
  </>
}
