import React, { useRef, useState } from 'react'
import { ModelViewer3D, type ModelViewerControls } from '@/components/ModelViewer3D'
import { downloadBodyImage } from './download'
import './humanModel.css'

const perspectives = [
  { name: '正面', theta: 0 }, { name: '背面', theta: 180 }, { name: '左侧', theta: 90 }, { name: '右侧', theta: -90 },
  { name: '俯视', theta: 0, phi: 12 },
]
type Sex = 'male' | 'female'
type Region = '全身' | '头部'

export default function HumanModel() {
  const viewer = useRef<ModelViewerControls>(null)
  const disclosure = useRef<HTMLDialogElement>(null)
  const [ready, setReady] = useState(false)
  const [region, setRegion] = useState<Region>('全身')
  const [status, setStatus] = useState('')
  const [sourceOpen, setSourceOpen] = useState(false)
  const [sex, setSex] = useState<Sex>('male')
  // Surface mode only follows confirmation in this visit, never URL or persisted preferences.
  const [complete, setComplete] = useState(false)
  const sexLabel = sex === 'male' ? '男性' : '女性'
  const modelSrc = `/models/human-body/${sex}-${complete ? 'surface' : 'ordinary'}.glb?v=hm08-v2`

  function selectModel(nextSex: Sex, nextComplete: boolean) {
    if (nextSex === sex && nextComplete === complete) return
    setReady(false)
    setRegion('全身')
    setStatus('')
    setSex(nextSex)
    setComplete(nextComplete)
  }

  function focus(target: Region) {
    setRegion(target)
    if (target === '头部') viewer.current?.focus(.93, .36)
    else viewer.current?.focus(.5, 2.15, -25, 85)
  }

  async function download() {
    if (!viewer.current) return
    try {
      downloadBodyImage(await viewer.current.snapshot(), `人体模型-${region}.png`)
      setStatus('已下载当前视角图片。')
    } catch { setStatus('图片导出失败，请重试或直接截图。') }
  }

  return <main className="human-model">
    <header><h1>人体模型 <span>3D</span></h1><div className="model-label"><i />{sexLabel} · MakeHuman</div></header>
    <section className="workspace" aria-label="3D 人体查看器">
      <div className="model-options">
        <div className="button-group" role="group" aria-label="模型性别">
          <button type="button" aria-pressed={sex === 'male'} onClick={() => selectModel('male', complete)}>男性</button>
          <button type="button" aria-pressed={sex === 'female'} onClick={() => selectModel('female', complete)}>女性</button>
        </div>
        <div className="button-group" role="group" aria-label="展示模式">
          <button type="button" aria-pressed={!complete} onClick={() => selectModel(sex, false)}>普通模式</button>
          <button type="button" aria-pressed={complete} onClick={() => { if (!complete) disclosure.current?.showModal() }}>完整体表</button>
        </div>
      </div>
      <div className="toolbar">
        <div className="button-group">
          <button type="button" disabled={!ready} className={region === '全身' ? 'active' : ''} onClick={() => focus('全身')}>全身</button>
          <button type="button" disabled={!ready} className={region === '头部' ? 'active' : ''} onClick={() => focus('头部')}>放大头部</button>
        </div>
        <div className="button-group">{perspectives.map(({ name, theta, phi }) =>
          <button type="button" key={name} disabled={!ready} onClick={() => viewer.current?.angle(theta, phi ?? 90)}>{name}</button>)}</div>
        <div className="button-group">
          <button type="button" disabled={!ready} aria-label="缩小" onClick={() => viewer.current?.zoom(-1)}>−</button>
          <button type="button" disabled={!ready} aria-label="放大" onClick={() => viewer.current?.zoom(1)}>＋</button>
        </div>
        <button type="button" disabled={!ready} className="export" onClick={() => void download()}>下载当前图</button>
      </div>
      <div className="viewport">
        <ModelViewer3D key={modelSrc} ref={viewer} src={modelSrc} onReady={setReady}
          alt={`可旋转和缩放的成年${sexLabel}三维人体模型，${complete ? '完整体表' : '普通模式，遮盖私密部位'}`}>
          <div className="stage-label"><strong>{region}</strong></div>
          <div className="gesture-hint"><span>拖动旋转</span><span>滚轮 / 双指缩放</span><span>右键 / 双指拖动平移</span></div>
        </ModelViewer3D>
      </div>
      <footer><span>双击模型可调整观察中心</span><button type="button" aria-expanded={sourceOpen} onClick={() => setSourceOpen(value => !value)}>
        模型来源与许可 {sourceOpen ? '−' : '＋'}</button></footer>
    </section>
    <dialog ref={disclosure} className="disclosure" aria-labelledby="disclosure-title" onClick={event => {
      if (event.target === event.currentTarget) event.currentTarget.close()
    }}>
      <h2 id="disclosure-title">显示完整体表？</h2>
      <p>包含胸部、外生殖器区域等私密部位的体表形态，用于人体结构观察。</p>
      <p>刷新页面后将恢复普通模式。</p>
      <form method="dialog"><button autoFocus>取消</button>
        <button className="confirm" onClick={() => selectModel(sex, true)}>显示完整体表</button></form>
    </dialog>
    {status && <p className="status" role="status">{status}</p>}
    {sourceOpen && <div className="sources">
      <p>人体数据来自 <a href="https://github.com/makehumancommunity/makehuman" target="_blank" rel="noopener">MakeHuman 官方资产</a>，涵盖成年女性及男性体表，使用 <a href="https://creativecommons.org/publicdomain/zero/1.0/" target="_blank" rel="noopener">CC0</a> 授权。</p>
      <p>查看器使用 <a href="https://github.com/google/model-viewer" target="_blank" rel="noopener">Google Model Viewer</a>。模型的预设、转换和材质设置见<a href="/models/human-body/source.json" target="_blank" rel="noopener">数据记录</a>，版权与授权见<a href="/models/human-body/LICENSE.txt" target="_blank" rel="noopener">许可说明</a>。</p>
    </div>}
  </main>
}
