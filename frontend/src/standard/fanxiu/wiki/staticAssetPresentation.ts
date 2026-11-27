import type { FanxiuStaticAssetManifestRow, FanxiuStaticAssetPreviewItem } from '@/api/fanxiu/wiki'
import { compactText, formatByteSize } from './wikiPresentation'

export const STATIC_ASSET_SEMANTIC_GROUP_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'function', label: '功能' },
  { value: 'item', label: '道具' },
  { value: 'activity', label: '活动' },
  { value: 'activity_gift', label: '礼包' },
  { value: 'model', label: '模型' },
  { value: 'monster', label: '怪物' },
  { value: 'skill', label: '技能' },
  { value: 'buff', label: 'Buff' },
  { value: 'gongfa_skill', label: '功法技能' },
] as const
export function getStaticAssetKey(item: FanxiuStaticAssetManifestRow | null | undefined) {
  return String(item?.asset_id || item?.relative_path || item?.name || '')
}

export function getStaticAssetGroupLabel(value: string | null | undefined) {
  const labels: Record<string, string> = {
    animation: '动画',
    activity: '活动',
    activity_gift: '活动礼包',
    buff: 'Buff',
    effect: '特效',
    function: '功能',
    gongfa_skill: '功法技能',
    item: '道具',
    model: '模型',
    monster: '怪物',
    scene: '场景',
    skill: '技能',
    ui: 'UI',
  }
  const key = String(value || '').trim()
  return labels[key] || key || '素材'
}

export function getStaticAssetSourceLabel(value: string | null | undefined) {
  const labels: Record<string, string> = {
    animationclip: 'AnimationClip',
    animatorcontroller: 'AnimatorController',
    effect: 'Effect',
    model: 'Model',
    playable: 'Playable',
    scenepart: 'ScenePart',
    uieffect: 'UIEffect',
    ui: 'UI',
    wholescene: 'WholeScene',
  }
  const key = String(value || '').trim()
  return labels[key] || key || '资源'
}

export function getStaticAssetVisibleTypeLabel(item: FanxiuStaticAssetManifestRow | null | undefined) {
  if (!item) return ''
  const labels: Record<string, string> = {
    animation_clip: 'AnimationClip',
    animator_controller: 'AnimatorController',
    asset_bundle: 'AssetBundle',
    mesh_model: 'Mesh模型',
    particle_effect: '粒子特效',
    scene_prefab: '场景Prefab',
    script_config: '脚本配置',
    semantic_activity: '活动语义',
    semantic_activity_gift: '礼包语义',
    semantic_buff: 'Buff语义',
    semantic_function: '功能语义',
    semantic_gongfa_skill: '功法技能语义',
    semantic_item: '道具语义',
    semantic_model: '模型语义',
    semantic_monster: '怪物语义',
    semantic_skill: '技能语义',
    skinned_mesh: '骨骼模型',
    timeline_config: 'Timeline配置',
    ui_prefab: 'UI Prefab',
    unity_asset: 'Unity资源',
  }
  const key = String(item.visible_data_type || '').trim()
  return labels[key] || item.unity_primary_type || key
}

export function getStaticAssetMeta(item: FanxiuStaticAssetManifestRow | null | undefined) {
  if (!item) return ''
  if (item.semantic_id) {
    return [
      getStaticAssetGroupLabel(item.semantic_group || item.asset_group),
      item.semantic_visual_count ? `${item.semantic_visual_count} 张图` : '',
      item.semantic_variant_count && item.semantic_variant_count > 1 ? `${item.semantic_variant_count} 档` : '',
      item.linked_asset_count ? `${item.linked_asset_count} 个资源` : '',
      item.linked_asset_groups,
    ].filter(Boolean).join(' · ')
  }
  return [
    getStaticAssetVisibleTypeLabel(item),
    getStaticAssetGroupLabel(item.asset_group),
    getStaticAssetSourceLabel(item.source_kind),
    item.category,
    formatByteSize(item.bytes),
  ].filter(Boolean).join(' · ')
}

export function getStaticAssetPreview(item: FanxiuStaticAssetManifestRow | null | undefined) {
  if (!item) return ''
  if (item.semantic_id) {
    return compactText(item.semantic_summary || item.semantic_visual_names || item.semantic_refs || item.linked_asset_names || '', 116)
  }
  const details = [
    item.unity_object_types ? `对象 ${item.unity_object_types}` : '',
    item.unity_named_objects ? item.unity_named_objects : '',
    item.mesh_count ? `Mesh ${item.mesh_count}` : '',
    item.material_count ? `材质 ${item.material_count}` : '',
    item.texture_count ? `贴图 ${item.texture_count}` : '',
    item.animation_count ? `动画 ${item.animation_count}` : '',
    item.ui_gameobject_count ? `UI节点 ${item.ui_gameobject_count}` : '',
  ].filter(Boolean).join(' · ')
  return compactText(details || item.relative_path || '', 116)
}

export function getStaticAssetPreviewItemTitle(item: FanxiuStaticAssetPreviewItem) {
  return String(item.name || item.media_path || 'image')
}

export function getStaticAssetPreviewItemMeta(item: FanxiuStaticAssetPreviewItem) {
  return [
    item.object_type,
    item.width && item.height ? `${item.width}x${item.height}` : '',
    item.path_id ? `PathID ${item.path_id}` : '',
  ].filter(Boolean).join(' · ')
}

export function getStaticAssetDerivedPreviewNote(item: FanxiuStaticAssetPreviewItem) {
  if (item.kind === 'layout_svg') return '未提取到 Texture2D/Sprite 原图；这里是基于 RectTransform 的静态结构示意，不是原始截图。'
  if (item.kind === 'summary_svg') return '未提取到可直接显示的原始图片；这里是 Unity 对象摘要示意。'
  if (item.kind === 'error_svg') return '预览解析失败；这里显示错误摘要。'
  return '该预览不是原始图片。'
}

export function splitPipeText(value: unknown) {
  return String(value ?? '')
    .split('|')
    .map(item => item.trim())
    .filter(Boolean)
}
