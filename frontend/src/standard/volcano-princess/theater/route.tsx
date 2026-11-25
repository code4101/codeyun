import React, { useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { getVolcanoPrincessMedia, getVolcanoPrincessTheaterCatalog, type VolcanoPrincessTheaterCatalog,
  type VolcanoPrincessTheaterDrama, type VolcanoPrincessTheaterImage } from '@/api/volcanoPrincess'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import '../catalog.css'
import './theater.css'

const modes = [
  { label: '台词题库', value: 'questions' }, { label: '剧目资料', value: 'dramas' }, { label: '场景素材', value: 'scenes' },
] as const
const questionGroupOrder = ['希望', '绝望', '平静', '愤怒', '浪漫']
type Mode = typeof modes[number]['value']

export default function VolcanoPrincessTheater(services: ReactRouteServices) {
  const { account } = services
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <TheaterCatalog key={account.getGeneration()} {...services} authenticated={Boolean(token)} />
}

function TheaterCatalog({ route, navigation, authenticated }: ReactRouteServices & { authenticated: boolean }) {
  const { data, loading, error, retry } = useCatalogResource(getVolcanoPrincessTheaterCatalog)
  const mode = route.query.view === 'dramas' || route.query.view === 'scenes' ? route.query.view : 'questions'

  function changeMode(value: Mode) {
    if (value === mode) return
    const query = { ...route.query }
    if (value === 'questions') delete query.view
    else query.view = value
    navigation.replace(compatibilityHref({ path: route.path, query, hash: route.hash }))
  }

  return <section className="theater-catalog-page volcano-catalog-page" aria-labelledby="theater-title">
    <header className="page-head">
      <h1 id="theater-title">奥拉夫剧院图鉴</h1>
      <div className="volcano-mode" role="group" aria-label="图鉴视图">
        {modes.map(option => <button key={option.value} type="button" aria-pressed={mode === option.value}
          onClick={() => changeMode(option.value)}>{option.label}</button>)}
      </div>
    </header>
    {loading && <p role="status">正在读取剧院资料…</p>}
    {error && <p role="alert">{error} <button type="button" onClick={retry}>重试</button></p>}
    {data && <TheaterView key={mode} catalog={data} mode={mode} authenticated={authenticated} />}
  </section>
}

function TheaterView({ catalog, mode, authenticated }: { catalog: VolcanoPrincessTheaterCatalog; mode: Mode; authenticated: boolean }) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const needle = query.trim().toLocaleLowerCase()
  const dramas = useMemo(() => mode !== 'dramas' ? [] : catalog.dramas.filter(item =>
    (!category || item.category === category) && (!needle || [item.name, item.description, item.role, item.category]
      .some(value => value.toLocaleLowerCase().includes(needle)))), [catalog, mode, needle, category])
  const groups = useMemo(() => {
    if (mode !== 'questions') return []
    const questions = catalog.questions.filter(item => !needle || item.content.toLocaleLowerCase().includes(needle) || item.line_type.includes(needle))
    return catalog.line_types.map(line => ({ ...line, questions: questions.filter(item => item.line_type_index === line.index) }))
      .filter(group => group.questions.length > 0)
      .sort((left, right) => questionGroupOrder.indexOf(left.name) - questionGroupOrder.indexOf(right.name))
  }, [catalog, mode, needle])

  if (mode === 'scenes') return <CatalogViewport label="场景素材" className="scene-scroll">
    <div className="scene-gallery">
      {catalog.images.map(image => <TheaterScene key={image.media_url} image={image} authenticated={authenticated} />)}
      {catalog.images.length === 0 && <p className="card-empty">尚未找到剧院场景素材</p>}
    </div>
  </CatalogViewport>

  const searchingDramas = mode === 'dramas'
  const placeholder = searchingDramas ? '搜索剧名、类型、角色或描述' : '搜索台词或情绪'
  const count = searchingDramas ? dramas.length : groups.reduce((total, group) => total + group.questions.length, 0)
  const { rounds, options_per_round, energy_cost, performance_bgm_name } = catalog.mechanics
  return <>
    <p className="mechanics-note">每次演出进行 {rounds} 轮，每轮随机出现 {options_per_round} 句台词。选择符合指定情绪的台词即为正确。消耗 {energy_cost} 点体力，演出 BGM 为「{performance_bgm_name}」。</p>
    <div className="catalog-toolbar">
      <input type="search" className="search-input" aria-label={placeholder} placeholder={placeholder} value={query} onChange={event => setQuery(event.target.value)} />
      {searchingDramas && <select aria-label="剧目类型" className="filter-select" value={category} onChange={event => setCategory(event.target.value)}>
        <option value="">全部类型</option>{catalog.drama_categories.map(option => <option key={option}>{option}</option>)}
      </select>}
      {(needle || category) && <span className="result-count" role="status">{count} 条</span>}
    </div>
    {searchingDramas ? <CatalogViewport label="剧目资料" className="table-wrap"><DramaTable items={dramas} /></CatalogViewport> :
      <CatalogViewport label="台词题库" className="question-card-scroll">
        {groups.length ? <div className="question-grid">{groups.map(group => <article key={group.index} className={`question-card tone-card-${group.index}`}>
          <header className="question-card-head"><h2>{group.name}</h2><span>{group.questions.length} 句</span></header>
          <ol className="question-list">{group.questions.map(item => <li key={item.index}>
            <span className="question-number">{item.line_index + 1}</span><span className="question-content">{item.content}</span>
          </li>)}</ol>
        </article>)}</div> : <div className="card-empty">没有符合条件的台词题</div>}
      </CatalogViewport>}
  </>
}

function TheaterScene({ image, authenticated }: { image: VolcanoPrincessTheaterImage; authenticated: boolean }) {
  const [result, setResult] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!authenticated) return
    const controller = new AbortController()
    let source = ''
    void getVolcanoPrincessMedia(image.media_url, controller.signal).then(blob => {
      if (controller.signal.aborted) return
      source = URL.createObjectURL(blob)
      setResult(source)
    }).catch(() => { if (!controller.signal.aborted) setResult('') })
    return () => {
      controller.abort()
      if (source) URL.revokeObjectURL(source)
    }
  }, [authenticated, image.media_url, attempt])

  const source = authenticated ? result : image.media_url
  return <figure className="scene-figure">
    {source ? <img src={source} alt={image.title} width={image.width} height={image.height} loading="lazy" />
      : result === '' ? <p role="alert">场景读取失败 <button type="button" onClick={() => { setResult(null); setAttempt(value => value + 1) }}>重试</button></p>
        : <p role="status">正在读取场景…</p>}
    <figcaption><strong>{image.title}</strong><span>{image.description}</span></figcaption>
  </figure>
}

const dramaColumns = [
  ['number-col', '#'], ['level-col', '演技级别'], ['name-col', '剧目'], ['compact-col', '类型'], ['compact-col', '角色'],
  ['requirement-col', '属性要求'], ['number-value-col', '魅力'], ['number-value-col', '基础报酬'],
  ['number-value-col', '声望'], ['description-col', '简介'],
]

function DramaTable({ items }: { items: VolcanoPrincessTheaterDrama[] }) {
  return <table className="drama-table" aria-label="剧目列表">
    <colgroup>{dramaColumns.map(([style, label]) => <col key={label} className={style} />)}</colgroup>
    <thead><tr>{dramaColumns.map(([, label]) => <th key={label} scope="col">{label}</th>)}</tr></thead>
    <tbody>{items.map(item => <tr key={item.index}>
      <td className="mono">{item.index + 1}</td><td className="mono">Lv.{item.theater_level}</td>
      <td className="drama-name">{item.name}</td><td><span className="category-label">{item.category}</span></td><td>{item.role}</td>
      <td>{item.requirements.map(requirement => `${requirement.nature} ${requirement.value}`).join('、') || '无'}</td>
      <td className="mono">{item.charm}</td><td className="mono">{item.base_salary}</td><td className="mono">{item.fame}</td>
      <td className="drama-description">{item.description}</td>
    </tr>)}
    {items.length === 0 && <tr><td colSpan={dramaColumns.length} className="empty-row">没有符合条件的剧目</td></tr>}</tbody>
  </table>
}
