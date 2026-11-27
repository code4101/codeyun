import React, { useLayoutEffect, useMemo, useState } from 'react'
import { AnnotationDialog } from './AnnotationDialog'
import { createShapeToleranceSession, initialToleranceSnapshot, type ShapeToleranceRequest } from './shapeTolerance'
import './shapeSampling.css'

const helpSections = [
  ['1. 适用场景', '同一个目标区域本身存在灯光、特效、轻微抖动。'],
  ['2. 数据结构', '开始后持续采样直播画面，为每个像素记录 RGB 最小值图和最大值图。'],
  ['3. 检测机制', '当前像素落在最小值和最大值范围内时，误差记为 0。', '超出范围时，只计算超出的部分。'],
  ['4. 组合关系', '可与抠图同时使用：抠图跳过不可靠背景，容差兼容仍要参与匹配的正常波动。'],
]

export default function ShapeToleranceDialog({ request, close }: { request: ShapeToleranceRequest; close: () => void }) {
  const [state, setState] = useState(initialToleranceSnapshot)
  const [help, setHelp] = useState(false)
  const session = useMemo(() => createShapeToleranceSession(request, setState), [request])
  useLayoutEffect(() => {
    void session.reset()
    return session.dispose
  }, [session])
  const { frames, running, range, error } = state
  const dismissHelp = () => setHelp(false)

  return <>
    <AnnotationDialog title="方框容差" name="shape-tolerance" width={780} close={close}
      headerAction={<button type="button" className="shape-help-button" title="查看说明"
        aria-label="查看容差说明" onClick={() => setHelp(true)}>?</button>}
      footer={<>
        <button type="button" className="el-button" onClick={close}>关闭</button>
        <button type="button" className={`el-button el-button--primary${range?.minDataUrl && range.maxDataUrl ? '' : ' is-disabled'}`}
          disabled={!range?.minDataUrl || !range.maxDataUrl} onClick={() => { if (session.save()) close() }}>保存</button>
      </>}>
      <div className="shape-mask-tool">
        <div className="shape-mask-previews">
          {[['最小值', range?.minDataUrl], ['最大值', range?.maxDataUrl]].map(([label, url]) =>
            <div key={label} className="shape-mask-preview">
              <div className="shape-mask-label">{label}</div>
              {url ? <img src={url} alt={label} /> : <div className="shape-mask-empty">等待采样</div>}
            </div>
          )}
        </div>
        <div className="shape-mask-controls">
          <span>采样 {frames} 帧</span>
          <button type="button" className={`el-button el-button--primary el-button--small is-plain${running ? ' is-disabled' : ''}`}
            disabled={running} onClick={() => void session.start()}>开始</button>
          <button type="button" className={`el-button el-button--small${running ? '' : ' is-disabled'}`}
            disabled={!running} onClick={session.pause}>暂停</button>
          <button type="button" className="el-button el-button--small" onClick={() => void session.reset()}>重置</button>
          {error && <p role="alert" className="shape-tolerance-error">{error}</p>}
        </div>
      </div>
    </AnnotationDialog>
    {help && <AnnotationDialog title="方框容差说明" name="shape-tolerance-help" width="min(520px, calc(100vw - 32px))"
      close={dismissHelp} centered footer={<button type="button" className="el-button el-button--primary"
        data-dialog-default onClick={dismissHelp}>知道了</button>}>
      <div className="data-annotation-help">
        {helpSections.map(([title, ...lines]) => <section key={title} className="data-annotation-help-section">
          <h4>{title}</h4>
          {lines.map(line => <p key={line}>{line}</p>)}
        </section>)}
      </div>
    </AnnotationDialog>}
  </>
}
