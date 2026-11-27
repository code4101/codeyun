import React, { useEffect, useState } from 'react'
import { getFanxiuStaticAssetManifest, getFanxiuStaticAssetPreviewManifest,
  type FanxiuStaticAssetManifestRow as Asset, type FanxiuStaticAssetPreviewItem as Preview } from '@/api/fanxiu/wiki'
import type { ReactRouteServices } from '@/router/reactRoute'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { assetCatalogPage, formatByteSize, uniqueLabels } from './wikiPresentation'
import * as format from './staticAssetPresentation'
import './wikiDetailText.css'
import './wikiAssetDetails.css'
import './staticAssetCatalog.css'

const source: PagedWikiSource<Asset, Asset> = {
  tab: 'asset', label: '素材', placeholder: '搜索语义素材 / 小绿瓶 / 道具 / 活动 / 技能 / 模型',
  groupFilter: { preferenceKey: 'staticAssetGroupFilter', options: format.STATIC_ASSET_SEMANTIC_GROUP_OPTIONS },
  keyOf: format.getStaticAssetKey,
  detailFromRow: row => row,
  search: async ({ query, limit, offset, group }) => assetCatalogPage(await getFanxiuStaticAssetManifest({
    query, limit, offset, catalog_view: 'semantic', asset_group: group || undefined,
  })),
}

function AssetImage({ src, alt }: { src: string; alt: string }) {
  return <img key={src} src={src} alt={alt} loading="lazy" onError={event => { event.currentTarget.style.display = 'none' }} />
}

function Previews({ asset, account }: { asset: Asset; account: ReactRouteServices['account'] }) {
  const path = asset.semantic_id ? '' : asset.relative_path
  const [loaded, setLoaded] = useState<{ path: string; items: Preview[] }>()
  useEffect(() => {
    if (!path) return
    let disposed = false
    const generation = account.getGeneration()
    const current = () => !disposed && account.getGeneration() === generation
    void getFanxiuStaticAssetPreviewManifest({ path }).then(result => {
      if (current()) setLoaded({ path, items: result.items ?? [] })
    }).catch(() => { if (current()) setLoaded({ path, items: [] }) })
    return () => { disposed = true }
  }, [account, path])

  const names = format.splitPipeText(asset.semantic_visual_names)
  const paths = format.splitPipeText(asset.semantic_visual_media_paths)
  const business = (asset.semantic_visual_media_urls ?? []).map((url, index): Preview => ({
    name: names[index] || paths[index] || `业务图片 ${index + 1}`, media_path: paths[index] || url, media_url: url,
    kind: 'business_image', object_type: '业务图片', is_original_image: true,
  }))
  const items = loaded?.path === path ? loaded.items : []
  const loading = !!path && loaded?.path !== path
  const originals = business.length ? business : items.filter(item => item.is_original_image && item.media_url)
  const derived = items.filter(item => !item.is_original_image && item.media_url)
  if (!loading && !business.length && !items.length) return null
  return <section className="object-section intro-section static-asset-full-preview-section">
    <h4>{business.length ? '业务图片' : originals.length ? '原始图片' : '预览'}</h4>
    {loading ? <div className="static-asset-preview-loading" role="status">加载预览...</div>
      : originals.length ? <div className="static-asset-original-list">{originals.map(item => {
        const title = format.getStaticAssetPreviewItemTitle(item)
        return <figure key={item.media_path} className="static-asset-original-figure">
          <a className="static-asset-original-image" href={item.media_url} target="_blank" rel="noreferrer" aria-label={`打开图片 ${title}`}>
            {item.media_url && <AssetImage src={item.media_url} alt={title} />}
          </a>
          <figcaption className="static-asset-preview-caption"><strong>{title}</strong><span>{format.getStaticAssetPreviewItemMeta(item)}</span></figcaption>
        </figure>
      })}</div> : <div className="static-asset-derived-list">{derived.map(item => {
        const title = format.getStaticAssetPreviewItemTitle(item)
        return <figure key={item.media_path} className="static-asset-derived-figure">
          <p className="static-asset-derived-note">{format.getStaticAssetDerivedPreviewNote(item)}</p>
          <a className="static-asset-derived-preview" href={item.media_url} target="_blank" rel="noreferrer" aria-label={`打开预览 ${title}`}>
            {item.media_url && <AssetImage src={item.media_url} alt={title} />}
          </a>
        </figure>
      })}</div>}
  </section>
}

type Field = [label: string, value: string | number | undefined]

function AssetFacts({ asset }: { asset: Asset }) {
  const semantic = !!asset.semantic_id
  const overview: Field[] = semantic ? [
    ['业务类型', format.getStaticAssetGroupLabel(asset.semantic_group || asset.asset_group)], ['关联资源', asset.linked_asset_count],
    ['业务图片', asset.semantic_visual_count], ['配置档位', (asset.semantic_variant_count ?? 0) > 1 ? asset.semantic_variant_count : undefined],
    ['资源分布', asset.linked_asset_groups],
  ] : [
    ['类型', format.getStaticAssetGroupLabel(asset.asset_group)], ['对象类型', format.getStaticAssetVisibleTypeLabel(asset)],
    ['来源', format.getStaticAssetSourceLabel(asset.source_kind)], ['目录', asset.category || '-'], ['大小', formatByteSize(asset.bytes) || '-'],
    ['Mesh', asset.mesh_count], ['材质', asset.material_count], ['贴图', asset.texture_count], ['动画', asset.animation_count],
    ['UI节点', asset.ui_gameobject_count], ['Unity对象', asset.unity_object_count],
  ]
  const details: Field[] = semantic ? [
    ['说明', asset.semantic_summary], ['配置引用', asset.semantic_refs], ['业务图片名', asset.semantic_visual_names],
    ['配置档位', asset.semantic_variant_refs],
  ] : [
    ['对象类型统计', asset.unity_object_types], ['对象名称样本', asset.unity_named_objects], ['脚本样本', asset.unity_script_names],
    ['资源路径', asset.relative_path],
    ['解析状态', asset.unity_parse_status && asset.unity_parse_status !== 'parsed' ? `${asset.unity_parse_status} ${asset.unity_parse_error || ''}` : undefined],
    ['Hash', asset.hash_suffix],
    ['Mesh统计', asset.mesh_vertices || asset.mesh_faces ? `顶点 ${asset.mesh_vertices || 0} / 面 ${asset.mesh_faces || 0}` : undefined],
  ]
  return <section className="object-section intro-section"><h4>{semantic ? '语义归属' : '资源信息'}</h4>
    <div className="asset-info-grid">{overview.filter(([, value]) => Boolean(value)).map(([label, value]) =>
      <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
    <dl className="asset-path-list">{details.filter(([, value]) => Boolean(value)).map(([label, value]) =>
      <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
  </section>
}

function AssetDetails({ asset, account }: { asset: Asset; account: ReactRouteServices['account'] }) {
  const terms = uniqueLabels(asset.semantic_id
    ? [asset.semantic_group, asset.semantic_type, asset.semantic_visual_categories, asset.linked_asset_groups]
    : [asset.asset_group, asset.source_kind, asset.category, asset.suffix]).slice(0, 8)
  const title = asset.name || asset.stem
  return <div className="wiki-rich-details wiki-asset-details">
    <header className="detail-head static-asset-detail-head">
      <div className={asset.semantic_id ? 'static-asset-detail-badge' : 'static-asset-detail-preview'}>
        {!asset.semantic_id && asset.preview_url ? <AssetImage src={asset.preview_url} alt={title} />
          : <span>{format.getStaticAssetGroupLabel(asset.asset_group)}</span>}
      </div>
      <div className="detail-title"><h3>{title}</h3><div className="detail-meta">
        <span>{format.getStaticAssetMeta(asset)}</span>{asset.detail_status && <span>已有细节索引</span>}
      </div></div>
    </header>
    {!!terms.length && <div className="term-strip">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    <Previews asset={asset} account={account} />
    <AssetFacts asset={asset} />
  </div>
}

export default function StaticAssetCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source} renderRow={row => <>
    <span className="static-asset-thumb">{row.preview_url ? <AssetImage src={row.preview_url} alt={row.name || row.stem} />
      : <span>{format.getStaticAssetGroupLabel(row.asset_group)}</span>}</span>
    <span className="object-row-main"><span className="object-row-title">{row.name || row.stem}</span>
      <span className="object-row-meta">{format.getStaticAssetMeta(row)}</span>
      <span className="object-row-preview">{format.getStaticAssetPreview(row)}</span>
    </span>
  </>} renderDetail={asset => <AssetDetails asset={asset} account={services.account} />} />
}
