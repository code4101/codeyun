import React, { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { AnnotationDialog } from './AnnotationDialog'
import type { ShapeMaskPanel } from './shapeMaskPanel'
import './shapeSampling.css'
import './shapeMaskDialog.css'

const help = {
  mask: {
    title: '方框抠图说明',
    sections: [
      ['1. 适用场景', '背景持续变化，但前景锚点本身稳定。'],
      ['2. 计算机制', '单帧/连拍只决定取几帧；差异抠图/连通抠图只决定怎么生成 alpha。',
        '差异抠图按参考图和当前帧差异、连拍波动来扣动态背景；阈值越小，扣除越严格。',
        'AI抠图调用后端 rembg 模型生成 alpha，适合颜色复杂但主体相对明确的图标。'],
      ['3. 检测效果', '保存后，透明像素会被跳过，不参与相似度计算。',
        '连通抠图从边缘背景开始扩散，清掉与边缘连通且颜色相近的区域；两种算法都只更新预览，保存后才写入 shape。'],
    ],
  },
  clean: {
    title: '连通抠图说明',
    sections: [
      ['1. 它做什么', '从方框边缘开始找背景，把与边缘连通且颜色相近的区域设为透明。'],
      ['2. 适用场景', '图标、文字、按钮叠在复杂背景上时使用，例如大地图、日常入口这类局部锚点。'],
      ['3. 注意事项', '单帧会立即计算一次；连拍会持续采样，直到再次点击暂停。',
        '连通抠图基于当前参考图和已有 alpha 生成结果，不依赖差异阈值。',
        '如果目标本身和背景颜色太接近，可能需要保存前手动检查抠图结果。'],
    ],
  },
}

function MaskSlider({ label, value, min, max, change, brush = false }: {
  label: string; value: number; min: number; max: number; change: (value: number) => void; brush?: boolean
}) {
  return <label className={brush ? 'shape-mask-slider is-brush' : 'shape-mask-slider'}>
    <span>{label} {value}</span>
    <span className="shape-mask-slider-track"
      style={{ '--mask-range-fill': `${(value - min) / (max - min) * 100}%` } as CSSProperties}>
      <input type="range" aria-label={label} min={min} max={max} step={1} value={value}
        onChange={event => change(Number(event.currentTarget.value))} />
    </span>
  </label>
}

function ManualMask({ panel }: { panel: ShapeMaskPanel }) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const { bindCanvas, wheel, pointerDown, pointerMove, pointerUp } = panel
  useLayoutEffect(() => {
    const wrap = wrapRef.current
    bindCanvas(wrap, canvasRef.current)
    canvasRef.current?.focus({ preventScroll: true })
    wrap?.addEventListener('wheel', wheel, { passive: false })
    return () => {
      wrap?.removeEventListener('wheel', wheel)
      bindCanvas(null, null)
    }
  }, [bindCanvas, wheel])
  return <div className="shape-mask-manual">
    <div className="shape-mask-manual-toolbar">
      <select aria-label="手动工具" className="shape-mask-select is-manual-tool" value={panel.tool}
        onChange={event => panel.setTool(event.target.value === 'restore' ? 'restore' : 'erase')}>
        <option value="erase">擦除</option><option value="restore">恢复</option>
      </select>
      <MaskSlider label="画笔" value={panel.brush} min={1} max={40} change={panel.setBrush} brush />
      <button type="button" className={`el-button el-button--small${panel.canUndo ? '' : ' is-disabled'}`}
        disabled={!panel.canUndo} onClick={panel.undo}>撤销</button>
      <button type="button" className={`el-button el-button--small${panel.canRedo ? '' : ' is-disabled'}`}
        disabled={!panel.canRedo} onClick={panel.redo}>重做</button>
    </div>
    <div ref={wrapRef} className={`shape-mask-manual-canvas-wrap${panel.panning ? ' is-panning' : panel.space ? ' is-pan-ready' : ''}`}>
      <canvas ref={canvasRef} className="shape-mask-manual-canvas" aria-label="抠图画布" tabIndex={0}
        onPointerDown={event => pointerDown(event.nativeEvent)} onPointerMove={event => pointerMove(event.nativeEvent)}
        onPointerUp={event => pointerUp(event.nativeEvent)} onPointerCancel={event => pointerUp(event.nativeEvent)}
        onPointerLeave={event => pointerUp(event.nativeEvent)} />
    </div>
  </div>
}

export default function ShapeMaskDialog({ panel }: { panel: ShapeMaskPanel }) {
  const [helpTopic, setHelpTopic] = useState<keyof typeof help | null>(null)
  const { setSpace, manual } = panel
  useEffect(() => {
    if (!manual || helpTopic) return
    function down(event: KeyboardEvent) {
      if (event.code !== 'Space' || (event.target instanceof HTMLElement && event.target.closest('input,select,button'))) return
      event.preventDefault()
      setSpace(true)
    }
    function up(event: KeyboardEvent) { if (event.code === 'Space') setSpace(false) }
    function blur() { setSpace(false) }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', blur)
      setSpace(false)
    }
  }, [manual, helpTopic, setSpace])
  const section = helpTopic ? help[helpTopic] : null
  const dismissHelp = () => setHelpTopic(null)
  return <>
    <AnnotationDialog title={panel.target === 'ocr' ? 'OCR专用抠图' : '方框抠图'} name="shape-mask" width={780} close={panel.close}
      headerAction={<button type="button" className="shape-help-button" title="查看说明" aria-label="查看抠图说明"
        onClick={() => setHelpTopic('mask')}>?</button>}
      footer={<>
        <button type="button" className="el-button" onClick={panel.close}>关闭</button>
        <button type="button" className={`el-button el-button--primary${panel.canSave ? '' : ' is-disabled'}`}
          disabled={!panel.canSave} onClick={panel.save}>保存</button>
      </>}>
      <div className="shape-mask-tool">
        <div className="shape-mask-previews">
          {[['当前直播', panel.live], ['抠图结果', panel.result]].map(([label, url]) =>
            <div key={label} className="shape-mask-preview">
              <div className="shape-mask-label">{label}</div>
              {url ? <img src={url} alt={label} /> : <div className="shape-mask-empty">等待抠图</div>}
            </div>
          )}
        </div>
        <div className="shape-mask-controls">
          <div className="shape-mask-control-row">
            <select aria-label="采集模式" className="shape-mask-select is-capture" value={panel.capture}
              onChange={event => panel.setCapture(event.target.value === 'burst' ? 'burst' : 'single')}>
              <option value="single">单帧</option><option value="burst">连拍</option>
            </select>
            <select aria-label="抠图算法" className="shape-mask-select is-algorithm" value={panel.algorithm}
              onChange={event => panel.setAlgorithm(event.target.value as ShapeMaskPanel['algorithm'])}>
              <option value="difference">差异抠图</option><option value="background">连通抠图</option><option value="ai">AI抠图</option>
            </select>
            <button type="button" className="el-button el-button--small" onClick={panel.reset}>重置</button>
            <span className="shape-mask-frame-count">已取 {panel.frames} 帧</span>
          </div>
          <div className="shape-mask-control-row">
            <button type="button" className={`el-button el-button--small is-plain ${panel.running ? 'el-button--default' : 'el-button--primary'}${panel.aiRunning ? ' is-loading' : ''}`}
              disabled={panel.aiRunning} aria-busy={panel.aiRunning} onClick={panel.run}>
              {panel.aiRunning && <span className="shape-mask-spinner" aria-hidden="true" />}
              {panel.running ? '暂停' : panel.algorithm === 'ai' || panel.capture === 'single' ? '执行' : '开始'}
            </button>
            <button type="button" className="el-button el-button--small" onClick={panel.toggleManual}>手动编辑</button>
            {panel.algorithm === 'difference' &&
              <MaskSlider label="阈值" value={panel.threshold} min={0} max={120} change={panel.setThreshold} />}
            <button type="button" className="shape-help-button is-inline" title="查看抠图说明"
              aria-label="查看抠图说明" onClick={() => setHelpTopic('clean')}>?</button>
          </div>
          {panel.manual && <ManualMask panel={panel} />}
        </div>
      </div>
    </AnnotationDialog>
    {section && <AnnotationDialog title={section.title} name="shape-mask-help" width="min(520px, calc(100vw - 32px))"
      centered close={dismissHelp} footer={<button type="button" className="el-button el-button--primary"
        data-dialog-default onClick={dismissHelp}>知道了</button>}>
      <div className="data-annotation-help">
        {section.sections.map(([title, ...lines]) => <section key={title} className="data-annotation-help-section">
          <h4>{title}</h4>{lines.map(line => <p key={line}>{line}</p>)}
        </section>)}
      </div>
    </AnnotationDialog>}
  </>
}
