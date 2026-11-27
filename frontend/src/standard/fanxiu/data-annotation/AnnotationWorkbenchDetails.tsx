import React, { useState } from 'react'
import type { FanxiuDataAnnotationNavigationIncident, FanxiuDataAnnotationRecognitionAmbiguitySummary } from '@/api/fanxiu/annotation'
import { formatAmbiguitySelectionCounts } from './recognitionOpsModel'
import './annotationWorkbenchDetails.css'

type Evidence =
  | { kind: 'incident'; loading: boolean; error: string; record: FanxiuDataAnnotationNavigationIncident | null; index: number | null; select(index: number): void }
  | { kind: 'ambiguity'; loading: boolean; error: string; record: FanxiuDataAnnotationRecognitionAmbiguitySummary | null; recomputing: boolean; recompute(): void }

export interface AnnotationWorkbenchDetailsSurface {
  target: HTMLDivElement
  title: string
  image: {
    id: string
    parentIds: string
    occlusion: boolean
    jpeg: boolean
    setParentIds(value: string): void
    normalizeParentIds(): void
    setOcclusion(enabled: boolean): void
    compare(): void
    resetFrame(): void
  } | null
  evidence: Evidence | null
}

const incidentStatus: Record<string, string> = {
  recovering: '恢复中断',
  recovered_with_fallback: '#424 已恢复',
  recovered_after_stall: '重规划已恢复',
  unrecovered: '未恢复',
}

function sceneReadout(id?: number | null, score?: number | null) {
  const scene = id == null ? 'unknown' : `#${id}`
  return score == null ? scene : `${scene} ${Math.trunc(Number(score) || 0)}%`
}

function diagnosticText(diagnostic: Record<string, unknown>) {
  const candidates = Array.isArray(diagnostic.candidates) ? diagnostic.candidates : []
  const ocrTexts = Array.isArray(diagnostic.ocr_texts) ? diagnostic.ocr_texts : []
  const lines: string[] = []
  for (const candidate of candidates) {
    if (!candidate || typeof candidate !== 'object') continue
    lines.push(`#${candidate.scene_id ?? '?'} ${candidate.title ?? ''}：场景 ${candidate.scene_score ?? '--'}%，全图 ${candidate.frame_similarity ?? '--'}%`)
    const identities = Array.isArray(candidate.identity_scores) ? candidate.identity_scores : []
    for (const shape of identities) {
      if (!shape || typeof shape !== 'object') continue
      lines.push(`  ${shape.title ?? 'shape'} ${shape.score ?? '--'}%`)
    }
  }
  if (ocrTexts.length) lines.push(`OCR：${ocrTexts.map(String).join(' / ')}`)
  const suggestion = String(diagnostic.suggestion ?? '')
  if (suggestion) lines.push(`建议：${suggestion}`)
  return lines.join('\n') || JSON.stringify(diagnostic, null, 2)
}

function Incident({ record, index, select }: {
  record: FanxiuDataAnnotationNavigationIncident
  index: number | null
  select(index: number): void
}) {
  const active = record.timeline.find(item => item.index === index) ?? record.timeline[0]
  const frameUrl = (path?: string | null) => path ? record.frame_data_urls?.[path] : undefined
  const crops = record.frames?.filter(frame => frame.role === 'identity_crop' && frameUrl(frame.path)) ?? []
  const { context } = record
  return <>
    <div className="navigation-incident-facts">
      <span>{`${incidentStatus[record.status] || record.status || '未知'} · 待复盘`}</span>
      <span>{`目标 #${record.target_scene_id ?? '?'}`}</span>
      <span>{`${record.elapsed_seconds ?? 0} 秒`}</span>
      {context?.task && <span>{context.task}</span>}
      {context?.cell_id && <span>{context.cell_id}</span>}
      {context?.kernel_generation != null && <span>{`Kernel ${context.kernel_generation}`}</span>}
    </div>
    <div className="navigation-incident-trigger">{record.trigger?.label || '导航停滞'}</div>
    <div className="navigation-incident-timeline-wrap">
      <table className="navigation-incident-timeline">
        <thead><tr>{['#', '识别', '动作', '真实落点', '画面变化'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{record.timeline.map(item => <tr key={item.index} className={item.index === index ? 'is-selected' : undefined}
          onClick={() => select(item.index)}>
          <td>{item.index}</td>
          <td>{sceneReadout(item.recognized_scene_id, item.recognized_score)}</td>
          <td>{item.kind === 'fallback' ? '#424[返回]' : `#${item.source_scene_id ?? '?'}[${item.shape_title || '?'}]`}</td>
          <td>{sceneReadout(item.landing_scene_id, item.landing_score)}</td>
          <td>{item.frame_similarity == null ? '--' : `${item.frame_similarity}%`}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {active && <div className="navigation-incident-frame-pair">
      {(['before_frame', 'after_frame'] as const).map((key, position) => {
        const label = position === 0 ? '动作前真实帧' : '动作后真实帧'
        const source = frameUrl(active[key])
        return <figure key={key}>
          <figcaption>{label}</figcaption>
          {source ? <img src={source} alt={label} /> : <div className="navigation-incident-frame-empty">未保存</div>}
        </figure>
      })}
      <div className="navigation-incident-step-detail">
        {active.point && <span>点击 ({active.point[0]}, {active.point[1]})； </span>}
        {active.reason || '无动作选择说明'}
      </div>
    </div>}
    {record.diagnostic && <details className="navigation-incident-diagnostic">
      <summary>识别候选与 OCR 证据</summary>
      {crops.length > 0 && <div className="navigation-incident-crops">
        {crops.map(crop => <figure key={crop.path}>
          <img src={frameUrl(crop.path)} alt={crop.shape_title || '场景身份裁剪'} />
          <figcaption>#{crop.scene_id ?? '?'} {crop.shape_title || '场景身份'}</figcaption>
        </figure>)}
      </div>}
      <pre>{diagnosticText(record.diagnostic)}</pre>
    </details>}
  </>
}

function Ambiguity({ record, recomputing, recompute }: {
  record: FanxiuDataAnnotationRecognitionAmbiguitySummary
  recomputing: boolean
  recompute(): void
}) {
  return <>
    <div className="navigation-incident-facts">
      <span>{`Layer ${record.layer}`}</span>
      <span>{`${record.occurrence_count} 次`}</span>
      <span>{`${record.distinct_frame_count} 张不同画面`}</span>
      <span>{`首次 ${record.first_seen_at.replace('T', ' ')}`}</span>
      <span>{`最近 ${record.last_seen_at.replace('T', ' ')}`}</span>
      <button type="button" className="annotation-evidence-recompute" disabled={recomputing} aria-busy={recomputing || undefined}
        onClick={recompute}>
        {recomputing && <span className="annotation-evidence-spinner" aria-hidden="true" />}
        按当前资产重算
      </button>
    </div>
    <div className="navigation-incident-trigger">
      并列候选 {record.tied_scene_ids.map(id => `#${id}`).join(' / ')}； 临时选择 {formatAmbiguitySelectionCounts(record.selected_scene_counts ?? {}) || '无'}
    </div>
    {record.sample_frames.length > 0 && <div className="navigation-incident-crops recognition-ambiguity-frames">
      {record.sample_frames.map(frame => <figure key={frame.sha256}>
        <img src={record.frame_data_urls?.[frame.path] || undefined} alt="识别并列现场原帧" />
        <figcaption>
          {frame.captured_at?.replace('T', ' ') || '现场原帧'} · {frame.fallback_scene_id ? `临时 #${frame.fallback_scene_id}` : '未解决'}
        </figcaption>
      </figure>)}
    </div>}
    {record.recompute && <details className="navigation-incident-diagnostic">
      <summary>当前资产重算结果</summary>
      <pre>{JSON.stringify(record.recompute, null, 2)}</pre>
    </details>}
  </>
}

function EvidencePanel({ evidence }: { evidence: Evidence }) {
  return <div className="navigation-incident-detail">
    {evidence.loading ? <div className="annotation-evidence-empty" role="status">
      {evidence.kind === 'incident' ? '加载复盘证据' : '加载并列样本'}
    </div> : evidence.error ? <div className="annotation-evidence-error" role="alert">{evidence.error}</div>
      : evidence.kind === 'incident' ? evidence.record && <Incident record={evidence.record} index={evidence.index} select={evidence.select} />
        : evidence.record && <Ambiguity record={evidence.record} recomputing={evidence.recomputing} recompute={evidence.recompute} />}
  </div>
}

function SceneParentField({ image }: { image: NonNullable<AnnotationWorkbenchDetailsSurface['image']> }) {
  const [composition, setComposition] = useState<string | null>(null)
  return <label className="scene-parent-field">
    <span>继承</span>
    <input value={composition ?? image.parentIds} placeholder="424, 34" title="逗号分隔多个要继承的场景编号"
      onCompositionStart={event => setComposition(event.currentTarget.value)}
      onCompositionEnd={event => {
        image.setParentIds(event.currentTarget.value)
        setComposition(null)
      }}
      onChange={event => {
        const value = event.currentTarget.value
        if (composition === null) image.setParentIds(value)
        else setComposition(value)
      }}
      onBlur={event => {
        if (composition !== null) {
          image.setParentIds(event.currentTarget.value)
          setComposition(null)
        }
        image.normalizeParentIds()
      }} />
  </label>
}

export default function AnnotationWorkbenchDetails({ surface }: { surface: AnnotationWorkbenchDetailsSurface }) {
  const { title, image, evidence } = surface
  return <>
    <div className="annotation-workbench-head">
      <div className="annotation-title-tools">
        <span>{title}</span>
        {image && <React.Fragment key={image.id}>
          <SceneParentField image={image} />
          <label className="annotation-occlusion-toggle">
            <input type="checkbox" checked={image.occlusion} onChange={event => image.setOcclusion(event.currentTarget.checked)} />
            遮挡
          </label>
          <button type="button" className="image-compare-trigger" title="图片对比" onClick={image.compare}>图片对比</button>
          {image.jpeg && <button type="button" className="jpeg-frame-reset-hint"
            title="JPG 有压缩损失，建议用当前画面重置为 PNG 帧" onClick={image.resetFrame}>JPG，建议重置 PNG</button>}
        </React.Fragment>}
      </div>
    </div>
    {evidence && <EvidencePanel key={evidence.record?.id ?? evidence.kind} evidence={evidence} />}
  </>
}
