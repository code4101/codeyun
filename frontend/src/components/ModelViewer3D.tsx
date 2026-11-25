import React, { useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from 'react'
import '@google/model-viewer'
import type { ModelViewerElement } from '@google/model-viewer'
import './modelViewer3D.css'

export interface ModelViewerControls {
  focus(height: number, distance: number, theta?: number, phi?: number): void
  angle(theta: number, phi?: number): void
  zoom(steps: number): void
  snapshot(): Promise<Blob>
}

export function ModelViewer3D({ src, alt, ref, onReady, children }: {
  src: string; alt: string; ref: Ref<ModelViewerControls>; onReady: (ready: boolean) => void; children: ReactNode
}) {
  const element = useRef<ModelViewerElement>(null)
  const [loaded, setLoaded] = useState(false)
  const [failed, setFailed] = useState(false)
  const [progress, setProgress] = useState(0)
  const [generation, setGeneration] = useState(0)

  useImperativeHandle(ref, () => ({
    focus(height, distance, theta = 0, phi = 90) {
      const model = element.current
      if (!model?.loaded) return
      const size = model.getDimensions(), center = model.getBoundingBoxCenter()
      model.cameraTarget = `${center.x}m ${center.y + size.y * (height - .5)}m ${center.z}m`
      model.cameraOrbit = `${theta}deg ${phi}deg ${size.y * distance}m`
    },
    angle(theta, phi = 90) {
      const model = element.current
      if (!model?.loaded) return
      model.cameraTarget = model.getCameraTarget().toString()
      model.cameraOrbit = `${theta}deg ${phi}deg ${model.getCameraOrbit().radius}m`
    },
    zoom(steps) { element.current?.zoom(steps) },
    async snapshot() {
      if (!element.current?.loaded) throw new Error('模型尚未加载')
      return element.current.toBlob({ mimeType: 'image/png', idealAspect: false })
    },
  }), [])

  useLayoutEffect(() => {
    const model = element.current
    if (!model) return
    const load = () => { setLoaded(true); setFailed(false); onReady(true) }
    const error = () => { setLoaded(false); setFailed(true); onReady(false) }
    const progress = (event: Event) => setProgress(Math.round((event as CustomEvent<{ totalProgress: number }>).detail.totalProgress * 100))
    model.addEventListener('load', load)
    model.addEventListener('error', error)
    model.addEventListener('progress', progress)
    if (model.loaded) load()
    return () => {
      model.removeEventListener('load', load)
      model.removeEventListener('error', error)
      model.removeEventListener('progress', progress)
    }
  }, [generation, onReady])

  return <div className="model-stage" data-ready={loaded}>
    {React.createElement('model-viewer', { key: generation, ref: element, src, alt,
      'camera-controls': '', 'touch-action': 'none', 'interaction-prompt': 'none', loading: 'eager',
      'camera-orbit': '-25deg 85deg 105%', 'camera-target': 'auto auto auto',
      'min-camera-orbit': 'auto 0.1deg 0.12m', 'max-camera-orbit': 'auto 179.9deg 10m',
      'field-of-view': '30deg', 'environment-image': 'neutral', exposure: '1',
      'shadow-intensity': '0.6', 'shadow-softness': '1', 'tone-mapping': 'neutral',
    }, <div slot="progress-bar" />)}
    {!loaded && <div className="load-overlay" role="status">
      {failed ? <><strong>3D 模型加载失败</strong><p>请确认网络可用、浏览器支持 WebGL。</p>
        <button type="button" onClick={() => { setFailed(false); setProgress(0); setGeneration(value => value + 1) }}>重新加载</button></>
        : <><span className="spinner" /><strong>正在加载 3D 人体 · {progress}%</strong></>}
    </div>}
    {children}
  </div>
}
