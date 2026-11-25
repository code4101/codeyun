import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { COLOR_GROUPS, DISTANCE_METHODS, getPaletteForGroups, type ColorGroupId, type DistanceMethod } from '@/features/color-tools/colorToolkit'
import type { AnalysisProgress, ImageColorDistributionResult } from '@/features/color-tools/colorDistribution'
import { colorCardStyle } from './colorWorkspace'

type ImageFile = { blob: Blob; name: string }
const number = new Intl.NumberFormat('zh-CN')
const percent = (ratio: number) => `${(ratio * 100).toFixed(2)}%`

function usePreviewUrl(blob: Blob | undefined) {
  const [url, setUrl] = useState('')
  useLayoutEffect(() => {
    const next = blob ? URL.createObjectURL(blob) : ''
    setUrl(next)
    return () => { if (next) URL.revokeObjectURL(next) }
  }, [blob])
  return url
}

export function ImageColors({ copy, reportError }: { copy: (text: string) => void; reportError: (message: string) => void }) {
  const fileControl = useRef<HTMLInputElement>(null)
  const request = useRef<AbortController | null>(null)
  const [source, setSource] = useState<ImageFile | null>(null)
  const [groups, setGroups] = useState<ColorGroupId[]>(() => COLOR_GROUPS.map(group => group.id))
  const [method, setMethod] = useState<DistanceMethod>('cie76')
  const [progress, setProgress] = useState<Pick<AnalysisProgress, 'ratio' | 'message'> | null>(null)
  const [result, setResult] = useState<ImageColorDistributionResult | null>(null)
  const sourceUrl = usePreviewUrl(source?.blob)
  const resultUrl = usePreviewUrl(result?.projectedBlob)
  const paletteSize = useMemo(() => getPaletteForGroups(groups).length, [groups])

  const analyze = useCallback(async (file: ImageFile) => {
    request.current?.abort()
    setResult(null)
    if (groups.length === 0) {
      setProgress(null)
      reportError('至少要选择一组标准色卡')
      return
    }
    const { signal } = request.current = new AbortController()
    setProgress({ ratio: 0, message: '准备开始分析图片颜色' })
    try {
      const { analyzeImageColorDistribution } = await import('@/features/color-tools/colorDistribution')
      const result = await analyzeImageColorDistribution(file.blob, {
        groupIds: groups, distanceMethod: method, signal,
        onProgress: state => { if (!signal.aborted) setProgress(state) },
      })
      if (!signal.aborted) setResult(result)
    } catch (reason) {
      if (!signal.aborted) reportError(reason instanceof Error ? reason.message : '颜色分布分析失败')
    } finally {
      if (!signal.aborted) { request.current = null; setProgress(null) }
    }
  }, [groups, method, reportError])

  const open = useCallback((file: ImageFile) => { setSource(file); void analyze(file) }, [analyze])
  useEffect(() => {
    const paste = (event: ClipboardEvent) => {
      const image = Array.from(event.clipboardData?.items ?? []).find(item => item.type.startsWith('image/'))?.getAsFile()
      if (image) open({ blob: image, name: `剪贴板图片.${image.type.split('/')[1] || 'png'}` })
    }
    window.addEventListener('paste', paste)
    return () => window.removeEventListener('paste', paste)
  }, [open])
  useLayoutEffect(() => () => request.current?.abort(), [])

  function clear() {
    request.current?.abort()
    request.current = null
    setProgress(null)
    setSource(null)
    setResult(null)
  }

  return <section className="panel-card analysis-card" aria-label="图片颜色分布">
    <header className="panel-header panel-header-wrap"><h2>图片颜色分布</h2>
      <div className="analysis-actions">
        <button type="button" onClick={() => fileControl.current?.click()}>上传图片</button>
        <button type="button" disabled={!source || !!progress} onClick={() => { if (source) void analyze(source) }}>重新分析</button>
        <button type="button" disabled={!source} onClick={clear}>清空</button>
      </div>
    </header>
    <div className="panel-body">
      <input type="file" className="hidden-file-input" aria-label="选择图片" ref={fileControl} accept="image/*" onChange={event => {
        const file = event.currentTarget.files?.[0]
        event.currentTarget.value = ''
        if (file) open({ blob: file, name: file.name })
      }} />
      <button type="button" className="upload-zone" onClick={() => fileControl.current?.click()}>
        <span className="upload-copy"><strong>{source?.name || '上传图片，或按 Ctrl+V 粘贴截图'}</strong></span>
      </button>
      <div className="analysis-config">
        <fieldset className="config-block"><legend>参考色集合</legend>
          <div className="analysis-groups">{COLOR_GROUPS.map(group => <label key={group.id}>
            <input type="checkbox" checked={groups.includes(group.id)} onChange={event => {
              const checked = event.target.checked
              setGroups(current => checked ? [...current, group.id] : current.filter(id => id !== group.id))
            }} />{group.shortLabel}</label>)}</div>
          <span className="config-hint">共 {paletteSize} 个标准色</span>
        </fieldset>
        <div className="config-block"><label htmlFor="color-distance-method">距离算法</label>
          <select id="color-distance-method" className="distance-select" value={method} onChange={event => setMethod(event.target.value as DistanceMethod)}>
            {DISTANCE_METHODS.map(item => <option value={item.value} key={item.value}>{item.label}</option>)}
          </select><span className="config-hint">{DISTANCE_METHODS.find(item => item.value === method)?.description}</span>
        </div>
      </div>
      {progress && <div className="progress-panel" role="status">
        <div className="progress-head"><strong>{progress.message}</strong><span>{Math.round(progress.ratio * 100)}%</span></div>
        <progress aria-label="颜色分析进度" value={progress.ratio} max={1} />
      </div>}
      {sourceUrl && <ImagePreviews source={sourceUrl} projected={resultUrl} processing={Boolean(progress)} />}
      {result && <Distribution result={result} copy={copy} />}
    </div>
  </section>
}

function ImagePreviews({ source, projected, processing }: { source: string; projected: string; processing: boolean }) {
  return <div className="image-compare-grid">
    <figure className="image-preview-card"><figcaption className="image-preview-head"><strong>原图</strong></figcaption>
      <img className="analysis-image" src={source} alt="原图预览" />
    </figure>
    <figure className="image-preview-card"><figcaption className="image-preview-head"><strong>投影后图片</strong>
      {projected && <a className="download-link" href={projected} download="projected-color-distribution.png">下载</a>}
    </figcaption>
      {projected ? <img className="analysis-image" src={projected} alt="投影后图片" />
        : <div className="analysis-placeholder">{processing ? '正在生成投影图…' : '等待分析结果'}</div>}
    </figure>
  </div>
}

function Distribution({ result, copy }: { result: ImageColorDistributionResult; copy: (text: string) => void }) {
  const coverage = (limit: number) => percent(result.rows.slice(0, limit).reduce((sum, row) => sum + row.percent, 0))
  const statistics = [
    ['图片尺寸', `${result.width} × ${result.height}`], ['有效像素', number.format(result.opaquePixels)],
    ['透明像素', number.format(result.transparentPixels)], ['原图唯一颜色', number.format(result.uniqueSourceColorCount)],
    ['投影后颜色种数', number.format(result.uniqueProjectedColorCount)], ['Top 10 覆盖率', coverage(10)],
  ]
  return <>
    <dl className="summary-grid">{statistics.map(([label, value]) => <div key={label} className="summary-box">
      <dt className="value-label">{label}</dt><dd>{value}</dd>
    </div>)}</dl>
    <div className="distribution-note"><span>Top 5 覆盖率 {coverage(5)}</span><span>参考色集合共 {result.paletteSize} 个标准色</span></div>
    <CatalogViewport label="颜色分布统计" className="distribution-table">
      <table aria-label="颜色分布统计"><thead><tr><th scope="col">#</th><th scope="col">标准色卡</th><th scope="col">占比</th><th scope="col">像素数</th></tr></thead>
        <tbody>{result.rows.map(({ color, rank, count, percent: ratio }) => <tr key={color.hex}>
          <td>{rank}</td><td><div className="similarity-card compact distribution-card-row" style={colorCardStyle(color.hex, color)}>
            <div className="similarity-row-main distribution-card-main"><span className="similarity-name distribution-card-zh">{color.zhNames.join(' / ') || color.displayName}</span>
              {color.enNames.length > 0 && <span className="similarity-en distribution-card-en">{color.enNames.join(' / ')}</span>}</div>
            <button type="button" className="similarity-copy-btn" onClick={() => copy(color.hex)}>复制 {color.hex}</button>
          </div></td><td>{percent(ratio)}</td><td>{number.format(count)}</td>
        </tr>)}</tbody>
      </table>
    </CatalogViewport>
  </>
}
