import type { FanxiuStaticVisualManifestRow } from '@/api/fanxiu/wiki'
import { compactText } from './wikiPresentation'

export const VISUAL_ASSET_GROUP_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'icon', label: '图标' },
  { value: 'text', label: '标题' },
  { value: 'image', label: '大图' },
  { value: 'sprite', label: '切片' },
  { value: 'apk', label: 'APK' },
] as const
export function getVisualAssetKey(item: FanxiuStaticVisualManifestRow | null | undefined) {
  return String(item?.media_path || item?.absolute_media_path || item?.name || '')
}

export function getVisualCategoryLabel(value: string | null | undefined) {
  const labels: Record<string, string> = {
    ability_icon: '能力',
    apk_image: 'APK图片',
    apk_icon: 'APK图标',
    apk_logo: 'APK Logo',
    apk_splash: 'APK启动图',
    buff_icon: 'Buff',
    fashion_icon: '外观',
    head_portrait: '头像',
    item_or_ui_icon: '图标',
    logo: 'Logo',
    sdk_ui: 'SDK',
    skill_icon: '技能',
    sprite: '切片',
    taptap_ui: 'TapTap',
    title_label: '标题',
  }
  const key = String(value || '').trim()
  return labels[key] || key || '图像'
}

export function getVisualAssetGroupLabel(value: string | null | undefined) {
  const labels: Record<string, string> = {
    apk: 'APK',
    icon: '图标',
    image: '大图',
    sprite: '切片',
    text: '标题',
  }
  const key = String(value || '').trim()
  return labels[key] || key || '图片'
}

export function getVisualSourceKindLabel(value: string | null | undefined) {
  const key = String(value || '').trim()
  if (key === 'atlas_sprite') return 'Atlas'
  if (key === 'apk_image') return 'APK'
  return key || '资源'
}

export function getVisualAssetMeta(item: FanxiuStaticVisualManifestRow | null | undefined) {
  if (!item) return ''
  return [
    getVisualAssetGroupLabel(item.asset_group),
    getVisualCategoryLabel(item.category),
    getVisualSourceKindLabel(item.source_kind),
    item.atlas_key,
    item.width && item.height ? `${item.width}x${item.height}` : '',
  ].filter(Boolean).join(' · ')
}

export function getVisualAssetPreview(item: FanxiuStaticVisualManifestRow | null | undefined) {
  return compactText(item?.source_path || item?.media_path || '', 108)
}

export function getVisualSimilarityLabel(item: FanxiuStaticVisualManifestRow | null | undefined) {
  const value = Number(item?.similarity_percent)
  return Number.isFinite(value) ? `${value.toFixed(value >= 99.95 ? 0 : 1)}%` : ''
}

export function getVisualSimilarityMeta(item: FanxiuStaticVisualManifestRow | null | undefined) {
  if (!item || item.similarity_percent === undefined) return getVisualAssetMeta(item)
  const distances = [
    item.phash_distance !== undefined ? `p${item.phash_distance}` : '',
    item.dhash_distance !== undefined && item.dhash_distance !== '' ? `d${item.dhash_distance}` : '',
  ].filter(Boolean).join('/')
  return [getVisualAssetMeta(item), getVisualSimilarityLabel(item), distances].filter(Boolean).join(' · ')
}
