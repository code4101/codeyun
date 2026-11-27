import React, { useEffect, useState } from 'react'
import { getFanxiuStaticVisualManifest, searchFanxiuStaticVisualByImage,
  type FanxiuStaticVisualManifestRow as Visual } from '@/api/fanxiu/wiki'
import { GalleryOriginalImage } from '@/features/media/components/GalleryOriginalImage'
import type { ReactRouteServices } from '@/router/reactRoute'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { assetCatalogPage, formatByteSize, uniqueLabels } from './wikiPresentation'
import * as format from './visualAssetPresentation'
import './wikiDetailText.css'
import './wikiAssetDetails.css'
import './visualAssetCatalog.css'

const source: PagedWikiSource<Visual, Visual> = {
  tab: 'visual', label: '图片', placeholder: '搜索图片 / 图标 / 背景 / atlas / sprite / 文件名',
  groupFilter: { preferenceKey: 'visualAssetGroupFilter', options: format.VISUAL_ASSET_GROUP_OPTIONS },
  keyOf: format.getVisualAssetKey,
  detailFromRow: row => row,
  search: async ({ query, limit, offset, group }) => assetCatalogPage(await getFanxiuStaticVisualManifest({
    query, limit, offset, asset_group: group || undefined,
  })),
  searchImage: async (image, { limit, offset, group }) => assetCatalogPage(await searchFanxiuStaticVisualByImage(image, {
    limit, offset, asset_group: group || undefined, max_prefilter: 800,
  })),
}

function SimilarityStrip({ image, prefiltered, clear }: { image: File; prefiltered?: number; clear: () => void }) {
  const [preview, setPreview] = useState<{ file: File; url: string }>()
  const [open, setOpen] = useState(false)
  const url = preview?.file === image ? preview.url : ''
  useEffect(() => {
    const next = URL.createObjectURL(image)
    setPreview({ file: image, url: next })
    setOpen(false)
    return () => URL.revokeObjectURL(next)
  }, [image])

  return <div className="visual-similarity-strip">
    {url && <button type="button" className="visual-similarity-thumb" aria-label="放大搜索图片" title="点击放大"
      onClick={() => setOpen(true)}><img src={url} alt="相似图搜索样本" /></button>}
    <span>相似图：{image.name}</span>
    {!!prefiltered && <small>候选 {prefiltered}</small>}
    <button type="button" className="visual-similarity-clear" title="恢复文本搜索" aria-label="恢复文本搜索" onClick={clear} />
    {open && url && <GalleryOriginalImage url={url} name={image.name} close={() => setOpen(false)} />}
  </div>
}

function VisualDetails({ item }: { item: Visual }) {
  const terms = uniqueLabels([item.asset_group, item.category, item.source_kind, item.atlas_key]).slice(0, 8)
  const facts = [
    ...(item.similarity_percent !== undefined ? [['相似度', format.getVisualSimilarityLabel(item)]] : []),
    ...(item.phash_distance !== undefined ? [['哈希距离', `p${item.phash_distance} / d${item.dhash_distance ?? ''}`]] : []),
    ['分类', format.getVisualCategoryLabel(item.category)], ['来源', format.getVisualSourceKindLabel(item.source_kind)],
    ['尺寸', `${item.width} x ${item.height}`], ...(item.bytes ? [['大小', formatByteSize(item.bytes)]] : []),
  ]
  const paths = [['Atlas', item.atlas_key], ['源路径', item.source_path], ['图鉴路径', item.media_path]]
  return <div className="wiki-rich-details wiki-asset-details">
    <header className="detail-head visual-detail-head"><div className="visual-detail-preview">
      {item.media_url && <img src={item.media_url} alt={item.name} />}
    </div><div className="detail-title"><h3>{item.name}</h3><div className="detail-meta">
      <span>{format.getVisualAssetMeta(item)}</span>{item.path_id && <span>PathID {item.path_id}</span>}
    </div></div></header>
    {!!terms.length && <div className="term-strip">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    <section className="object-section intro-section"><h4>资源信息</h4>
      <div className="asset-info-grid">{facts.map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
      <dl className="asset-path-list">{paths.map(([label, value]) => (value || label === '图鉴路径') &&
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    </section>
  </div>
}

export default function VisualAssetCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source} renderRow={item => <>
    <span className="visual-thumb">{item.media_url && <img key={item.media_url} src={item.media_url} loading="lazy" alt={item.name}
      onError={event => { event.currentTarget.style.display = 'none' }} />}</span>
    <span className="object-row-main">
      <span className="object-row-title">{item.name}
        {!!item.similarity_rank && <small className="similarity-rank">#{item.similarity_rank}</small>}</span>
      <span className="object-row-meta">{format.getVisualSimilarityMeta(item)}</span>
      <span className="object-row-preview">{format.getVisualAssetPreview(item)}</span>
    </span>
  </>} renderDetail={item => <VisualDetails item={item} />}
    renderImageSearch={(image, prefiltered, clear) => <SimilarityStrip image={image} prefiltered={prefiltered} clear={clear} />} />
}
