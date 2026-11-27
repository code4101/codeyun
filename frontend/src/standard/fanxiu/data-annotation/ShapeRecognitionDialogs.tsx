import React, { useState, type ReactNode } from 'react'
import { AnnotationDialog } from './AnnotationDialog'
import type { ShapeRecognitionPanel } from './shapeRecognitionPanel'
import './shapeSampling.css'
import './shapeRecognitionDialogs.css'

const discriminatorHelp = [
  ['1. 适用场景', '多张图里的同一 shape 位置很像，但存在极小状态差异。'],
  ['2. 区分组', '一个区分组可以包含两个或多个状态。', '各状态应尽量绑定同一位置、同一尺寸的 shape。'],
  ['3. 差异权重', '系统比较各状态在同一 shape 区域里的差异，生成差异权重图。', '越亮的像素越能区分状态，检测时权重越高。'],
  ['4. 抠图关系', '区分会引入各状态自己的抠图 alpha。', '透明区域只对所属状态跳过，不会把所有状态强行取交集。'],
  ['5. 实时判断', '开始后实时截取直播区域，计算更接近哪个状态，并显示各状态误差和差距。',
    '它判断的是“更像哪个状态”，不是“像不像某一张静态图”。'],
]

function Preview({ title, alt = title, source, empty }: { title: string; alt?: string; source?: string; empty?: string }) {
  return <div className="shape-mask-preview">
    <div className="shape-mask-label">{title}</div>
    {source ? <img src={source} alt={alt} /> : empty && <div className="shape-mask-empty">{empty}</div>}
  </div>
}

function Button({ children, action, disabled = false, variant = '' }: {
  children: ReactNode; action: () => void; disabled?: boolean; variant?: string
}) {
  return <button type="button" className={`el-button ${variant}${disabled ? ' is-disabled' : ''}`}
    disabled={disabled} onClick={action}>{children}</button>
}

function Discriminator({ panel }: { panel: Extract<ShapeRecognitionPanel, { kind: 'discriminator' }> }) {
  const [help, setHelp] = useState(false)
  const dismissHelp = () => setHelp(false)
  return <>
    <AnnotationDialog title="方框区分" name="shape-discriminator" width={920} close={panel.close}
      headerAction={<button type="button" className="shape-help-button" title="查看说明"
        aria-label="查看区分说明" onClick={() => setHelp(true)}>?</button>}
      footer={<><Button action={panel.close}>关闭</Button>
        <Button action={panel.save} variant="el-button--primary" disabled={!panel.ready}>保存</Button></>}>
      <div className="shape-mask-tool">
        <div className="shape-mask-controls">
          <label className="shape-jump-field">组名
            <input className="shape-discriminator-field" placeholder="区分组" value={panel.title}
              onChange={event => panel.setTitle(event.target.value)} />
          </label>
          <label className="el-checkbox">
            <span className={`el-checkbox__input${panel.sync ? ' is-checked' : ''}`}>
              <input type="checkbox" className="el-checkbox__original" checked={panel.sync}
                onChange={event => panel.setSync(event.target.checked)} />
              <span className="el-checkbox__inner" />
            </span>
            <span className="el-checkbox__label">同步框选</span>
          </label>
        </div>
        <div className="shape-mask-controls">
          <label className="shape-jump-field">添加状态
            <input type="number" className="shape-discriminator-field shape-discriminator-image-id" min={0} step={1}
              placeholder="图片ID" value={panel.imageId ?? ''}
              onChange={event => panel.setImage(event.currentTarget.valueAsNumber)} />
          </label>
          <select aria-label="选择 shape" className="shape-discriminator-field shape-discriminator-shape-select"
            value={panel.shapeId} disabled={!panel.imageId || !panel.candidates.length}
            onChange={event => panel.setShape(event.target.value)}>
            <option value="" disabled>选择 shape</option>
            {panel.candidates.map(candidate => <option key={candidate.id} value={candidate.id}>{candidate.label}</option>)}
          </select>
          <Button action={panel.add} variant="el-button--small">添加</Button>
          <Button action={panel.refresh} variant="el-button--small">刷新</Button>
          <Button action={panel.start} variant="el-button--small el-button--primary is-plain"
            disabled={panel.running || !panel.ready}>开始</Button>
          <Button action={panel.pause} variant="el-button--small" disabled={!panel.running}>暂停</Button>
          {panel.text && <span className="shape-detect-result">{panel.text}</span>}
        </div>
        <div className="shape-discriminator-members">
          {panel.members.map(member => <div key={member.shapeId} className="shape-discriminator-member">
            <span>#{member.imageId}</span>
            <input className="shape-discriminator-field" aria-label={`#${member.imageId} 状态名`} placeholder="状态名"
              value={member.label} onChange={event => panel.setLabel(member.shapeId, event.target.value)} />
            <button type="button" className="shape-discriminator-remove" title="删除状态" aria-label="删除状态"
              onClick={() => panel.remove(member.shapeId)}>-</button>
          </div>)}
        </div>
        <div className="shape-mask-previews is-three">
          <Preview title="当前状态" alt="当前图" source={panel.previews[0]} empty="等待配置" />
          <Preview title="成员状态" alt="对照图" source={panel.previews[1]} empty="等待配置" />
          <Preview title="差异权重" source={panel.previews[2]} empty="等待配置" />
        </div>
      </div>
    </AnnotationDialog>
    {help && <AnnotationDialog title="方框区分说明" name="shape-discriminator-help" width="min(520px, calc(100vw - 32px))"
      centered close={dismissHelp} footer={<button type="button" className="el-button el-button--primary"
        data-dialog-default onClick={dismissHelp}>知道了</button>}>
      <div className="data-annotation-help">{discriminatorHelp.map(([title, ...lines]) =>
        <section key={title} className="data-annotation-help-section">
          <h4>{title}</h4>{lines.map(line => <p key={line}>{line}</p>)}
        </section>)}</div>
    </AnnotationDialog>}
  </>
}

export default function ShapeRecognitionDialogs({ panel }: { panel: ShapeRecognitionPanel }) {
  if (panel.kind === 'discriminator') return <Discriminator panel={panel} />
  const { result, close } = panel
  return <AnnotationDialog title="匹配调试" name="shape-detect-debug" width={860} close={close}
    footer={<Button action={close} variant="el-button--primary">关闭</Button>}>
    <div className="shape-detect-debug">
      <div className="shape-detect-debug-stats">
        <span>相似度 {result.similarity}%</span><span>容差 {result.pixel_tolerance}</span>
        <span>有效 {result.effective_pixel_count}</span><span>命中 {result.matched_pixel_count}</span>
        <span>错配 {result.unmatched_pixel_count}</span><span>遮罩 {Math.round(result.mask_coverage * 100)}%</span>
      </div>
      <div className="shape-detect-debug-images">
        <Preview title="参考遮罩" source={result.reference_masked_data_url} />
        <Preview title="当前遮罩" source={result.current_masked_data_url} />
        <Preview title="错配热力" source={result.mismatch_heatmap_data_url} />
      </div>
    </div>
  </AnnotationDialog>
}
