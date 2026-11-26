import React, { useSyncExternalStore } from 'react'
import type { MusicCreativeBrief } from '@/api/musicTools'
import type { createMusicCreativeWorkspace } from './musicCreativeWorkspace'
import './musicCreativePanel.css'

interface MusicCreativePanelProps {
  workspace: ReturnType<typeof createMusicCreativeWorkspace>
  manualCopyText: string
  clearManualCopy: () => void
  copyPrompt: (value: string) => Promise<void>
  formatDate: (value: number) => string
}

interface CreativeSection {
  name: string
  start_second: number
  energy: string
  width: number
}

type CreativeRecipe = MusicCreativeBrief['creative_recipes'][number]
type CreativeStylePreset = NonNullable<MusicCreativeBrief['style_presets']>[number]
type GenerationPlatform = 'suno' | 'udio'

const GENERATION_PLATFORM_URLS: Record<GenerationPlatform, string> = {
  suno: 'https://suno.com/create',
  udio: 'https://www.udio.com/create',
}

const recipePrompt = (recipe: CreativeRecipe, platform: GenerationPlatform) => {
  if (platform === 'udio') {
    return String(recipe.platform_prompts.udio_prompt || recipe.platform_prompts.suno_prompt || recipe.hook || '').trim()
  }
  return String(recipe.platform_prompts.suno_prompt || recipe.hook || '').trim()
}

const recipeStyle = (recipe: CreativeRecipe) => String(recipe.platform_prompts.suno_style || '').trim()

const presetPrompt = (preset: CreativeStylePreset, platform: GenerationPlatform) => {
  if (platform === 'udio') return String(preset.udio_prompt || preset.suno_prompt || '').trim()
  return String(preset.suno_prompt || '').trim()
}

function openGenerationPlatform(platform: GenerationPlatform) {
  window.open(GENERATION_PLATFORM_URLS[platform], '_blank', 'noreferrer')
}

function formatFeatureValue(value: unknown) {
  return value !== null && typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

export function MusicCreativePanel({ workspace, manualCopyText, clearManualCopy, copyPrompt, formatDate }: MusicCreativePanelProps) {
  const {
    jobId, brief: creativeBrief, records, loading, styleKey: selectedCreativeStyleKey, presetKey,
  } = useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)

  const creativeFeatureItems = (() => {
    const features = creativeBrief?.audio_features || {}
    if (!features.available) return []
    const items = [
      { label: '估计 BPM', value: features.estimated_bpm },
      { label: '可能调性', value: features.estimated_key_zh || features.estimated_key },
      { label: '能量', value: features.energy_label },
      { label: '情绪', value: features.mood_label },
      { label: '音色明暗', value: features.brightness_label },
      { label: '结构', value: features.arrangement_shape },
      { label: '峰值', value: typeof features.peak_second === 'number' ? `${features.peak_second}s` : '' },
      { label: '动态范围', value: features.dynamic_range },
      { label: '低频占比', value: features.low_frequency_ratio },
      { label: '静音比例', value: features.silence_ratio },
      { label: '分析时长', value: features.analyzed_seconds ? `${features.analyzed_seconds}s` : '' },
    ]
    return items.filter((item) => item.value !== null && item.value !== undefined && item.value !== '')
  })()
  const creativeSections = (() => {
    const sections = creativeBrief?.audio_features?.sections
    if (!Array.isArray(sections)) return []
    return sections
      .map((section) => {
        if (!section || typeof section !== 'object') return null
        const item = section as Record<string, unknown>
        return {
          name: String(item.name || ''),
          start_second: Number(item.start_second || 0),
          energy: String(item.energy || ''),
          width: Math.max(0.1, Number(item.width || 0.25)),
        }
      })
      .filter((section): section is CreativeSection => Boolean(section?.name && section.energy))
  })()
  const creativeStyleProfile = creativeBrief?.style_profile || null
  const creativeStyleScores = creativeStyleProfile?.style_scores || []
  const creativeStyleProfileCopyText = (() => {
    const profile = creativeStyleProfile
    if (!profile) return ''
    const blueprint = profile.prompt_blueprint || {}
    const style = Array.isArray(blueprint.suno_style) ? blueprint.suno_style.join(', ') : ''
    const reasons = Array.isArray(profile.why) ? profile.why.join('；') : ''
    const workflow = Array.isArray(profile.workflow) ? profile.workflow.join(' / ') : ''
    return [
      `推荐方向：${profile.best_fit || ''}`,
      style ? `Style：${style}` : '',
      blueprint.prompt_core_zh ? `中文核心：${blueprint.prompt_core_zh}` : '',
      blueprint.prompt_core_en ? `English core: ${blueprint.prompt_core_en}` : '',
      reasons ? `原因：${reasons}` : '',
      workflow ? `流程：${workflow}` : '',
    ].filter(Boolean).join('\n')
  })()
  const creativeStyleDirections = creativeBrief?.style_directions || []
  const selectedCreativeStyle = creativeStyleDirections.find(direction => direction.key === selectedCreativeStyleKey)
    || creativeStyleDirections[0]
  const currentCreativePromptZh = selectedCreativeStyle?.prompt_zh || creativeBrief?.suno_prompt_zh || ''
  const currentCreativePromptEn = selectedCreativeStyle?.prompt_en || creativeBrief?.suno_prompt_en || ''
  const creativeStemInsights = creativeBrief?.stem_insights || []
  const creativeArrangementPlan = creativeBrief?.arrangement_plan || []
  const creativeRecipes = creativeBrief?.creative_recipes || []
  const creativeStylePresets = creativeBrief?.style_presets || []
  const selectedCreativePreset = creativeStylePresets.find(preset => preset.key === presetKey)
    || creativeStylePresets[0]
  const creativeSunoFieldItems = (() => {
    const fields = creativeBrief?.suno_fields || {}
    const join = (items: unknown) => Array.isArray(items) ? items.map((item) => String(item || '').trim()).filter(Boolean).join(', ') : ''
    const rows = [
      { label: '标题候选', text: join(fields.title_ideas) },
      { label: 'Style Tags', text: join(fields.style_tags) },
      { label: 'Mood / Energy', text: join(fields.mood_tags) },
      { label: '结构约束', text: join(fields.structure_tags) },
      { label: '规避项', text: String(fields.negative_prompt || '') },
      { label: '纯音乐提示', text: String(fields.instrumental_hint || '') },
    ]
    return rows
      .filter((row) => row.text)
      .map((row) => ({ ...row, copyText: row.text }))
  })()

  const saveCurrentCreativePrompt = () => workspace.saveVersion(
    selectedCreativeStyle?.name || '当前提示词', currentCreativePromptZh, currentCreativePromptEn, selectedCreativeStyle?.key || 'brief',
  )

  const titleIdeas = creativeBrief?.suno_fields?.title_ideas
  const titleIdeasText = Array.isArray(titleIdeas)
    ? titleIdeas.map(item => String(item || '').trim()).filter(Boolean).join(' / ')
    : ''

  const presetPackageText = (preset: CreativeStylePreset, platform: GenerationPlatform) => {
    const prompt = presetPrompt(preset, platform)
    const rows = [
      `平台：${platform.toUpperCase()}`,
      `路线：${preset.name}`,
      titleIdeasText ? `标题候选：${titleIdeasText}` : '',
      platform === 'suno' && preset.suno_style ? `Style：${preset.suno_style}` : '',
      prompt ? `Prompt：${prompt}` : '',
      preset.negative ? `Negative：${preset.negative}` : '',
      preset.listen_check?.length ? `回听检查：${preset.listen_check.join(' / ')}` : '',
      preset.copy_order?.length ? `投放顺序：${preset.copy_order.join(' -> ')}` : '',
    ]
    return rows.filter(Boolean).join('\n')
  }

  const recipePackageText = (recipe: CreativeRecipe, platform: GenerationPlatform) => {
    const prompt = recipePrompt(recipe, platform)
    const style = recipeStyle(recipe)
    const rows = [
      `平台：${platform.toUpperCase()}`,
      `方案：${recipe.title}`,
      titleIdeasText ? `标题候选：${titleIdeasText}` : '',
      platform === 'suno' && style ? `Style：${style}` : '',
      prompt ? `Prompt：${prompt}` : '',
      recipe.platform_prompts.negative ? `Negative：${recipe.platform_prompts.negative}` : '',
      recipe.listen_first?.length ? `先听：${recipe.listen_first.join(' / ')}` : '',
      recipe.arrangement_moves?.length ? `编曲动作：${recipe.arrangement_moves.join(' / ')}` : '',
    ]
    return rows.filter(Boolean).join('\n')
  }

  const saveRecipePromptVersion = async (recipe: CreativeRecipe, platform: GenerationPlatform) => {
    const prompt = recipePackageText(recipe, platform)
    if (!prompt) return
    const style = platform === 'suno' ? recipeStyle(recipe) : null
    await workspace.saveVersion(
      `${recipe.title} · ${platform.toUpperCase()}`,
      prompt,
      style,
      `recipe:${recipe.key}:${platform}`,
    )
  }

  const savePresetPromptVersion = async (preset: CreativeStylePreset, platform: GenerationPlatform) => {
    const prompt = presetPackageText(preset, platform)
    if (!prompt) return
    const style = platform === 'suno' ? String(preset.suno_style || '').trim() : null
    await workspace.saveVersion(
      `${preset.name} · ${platform.toUpperCase()}`,
      prompt,
      style,
      `preset:${preset.key}:${platform}`,
    )
  }

  const copyAndOpenRecipe = async (recipe: CreativeRecipe, platform: GenerationPlatform) => {
    const prompt = recipePackageText(recipe, platform)
    if (!prompt) return
    await copyPrompt(prompt)
    openGenerationPlatform(platform)
  }

  const copyAndOpenPreset = async (preset: CreativeStylePreset, platform: GenerationPlatform) => {
    const prompt = presetPackageText(preset, platform)
    if (!prompt) return
    await copyPrompt(prompt)
    openGenerationPlatform(platform)
  }

  return (
    <section className="creative-brief-panel">
      <div className="creative-brief-head">
        <div>
          <div className="creative-title">音乐描述 / Suno 提示词</div>
          <div className="creative-meta">按当前音频和分轨结果生成，可继续手工改写成古风、纯音乐、影视配乐方向。</div>
        </div>
        <button type="button" className="creative-generate" disabled={!jobId || loading} aria-busy={loading} onClick={() => void workspace.loadBrief()}>
          {loading && <span className="creative-generate-spinner" aria-hidden="true" />}
          生成描述
        </button>
      </div>
      {manualCopyText && (
        <div className="manual-copy-panel">
          <div className="manual-copy-head">
            <span>浏览器限制自动复制，已保留文本</span>
            <button type="button" onClick={clearManualCopy}>收起</button>
          </div>
          <textarea value={manualCopyText} readOnly onFocus={event => event.currentTarget.select()} />
        </div>
      )}
      {creativeBrief && (
        <div className="creative-brief-body">
          <p>{creativeBrief.description_zh}</p>
          <div className="creative-tags">
            {creativeBrief.tags.map(tag => (
              <span key={tag}>{tag}</span>
            ))}
          </div>
          {creativeFeatureItems.length > 0 && (
            <div className="feature-grid">
              {creativeFeatureItems.map(item => (
                <div key={item.label}>
                  <span>{item.label}</span>
                  <strong>{formatFeatureValue(item.value)}</strong>
                </div>
              ))}
            </div>
          )}
          {creativeStyleProfile && (
            <div className="style-profile-panel">
              <div className="style-profile-head">
                <div>
                  <span>推荐方向</span>
                  <strong>{creativeStyleProfile.best_fit}</strong>
                </div>
                <button type="button" onClick={() => copyPrompt(creativeStyleProfileCopyText)}>复制画像</button>
              </div>
              {!!creativeStyleProfile.analysis_tags?.length && (
                <div className="style-profile-tags">
                  {creativeStyleProfile.analysis_tags.map(tag => (
                    <span key={`profile:${tag}`}>{tag}</span>
                  ))}
                </div>
              )}
              {!!creativeStyleProfile.why?.length && (
                <div className="style-profile-reasons">
                  {creativeStyleProfile.why.map(reason => (
                    <p key={reason}>{reason}</p>
                  ))}
                </div>
              )}
              {creativeStyleScores.length > 0 && (
                <div className="style-score-list">
                  {creativeStyleScores.map(item => (
                    <div key={item.name}>
                      <span>{item.name}</span>
                      <strong>{item.score}</strong>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {creativeSections.length > 0 && (
            <div className="section-strip">
              {creativeSections.map(section => (
                <div className={`section-segment energy-${section.energy}`} key={`${section.name}:${section.start_second}`} style={{ flexGrow: section.width }}>
                  <span>{section.name}</span>
                  <strong>{section.energy}</strong>
                </div>
              ))}
            </div>
          )}
          {creativeStyleDirections.length > 0 && (
            <div className="style-direction-row">
              {creativeStyleDirections.map(direction => (
                <button
                  className={direction.key === selectedCreativeStyleKey ? 'active' : undefined}
                  aria-pressed={direction.key === selectedCreativeStyleKey}
                  key={direction.key}
                  type="button"
                  onClick={() => workspace.selectStyle(direction.key)}
                >
                  {direction.name}
                </button>
              ))}
            </div>
          )}
          {selectedCreativeStyle && (
            <div className="style-direction-meta">
              <span>{selectedCreativeStyle.use_case}</span>
              <strong>{selectedCreativeStyle.palette.join(' / ')}</strong>
            </div>
          )}
          {creativeSunoFieldItems.length > 0 && (
            <div className="suno-field-grid">
              {creativeSunoFieldItems.map(item => (
                <div className="suno-field-card" key={item.label}>
                  <div className="prompt-label">
                    <span>{item.label}</span>
                    <button type="button" onClick={() => copyPrompt(item.copyText)}>复制</button>
                  </div>
                  <p>{item.text}</p>
                </div>
              ))}
            </div>
          )}
          {creativeStylePresets.length > 0 && (
            <div className="style-preset-panel">
              <div className="prompt-record-title">固定风格路线</div>
              <div className="style-preset-tabs">
                {creativeStylePresets.map(preset => (
                  <button
                    className={preset.key === selectedCreativePreset?.key ? 'active' : undefined}
                    aria-pressed={preset.key === selectedCreativePreset?.key}
                    key={preset.key}
                    type="button"
                    onClick={() => workspace.selectPreset(preset.key)}
                  >
                    {preset.name}
                  </button>
                ))}
              </div>
              {selectedCreativePreset && (
                <div className="style-preset-detail">
                  <div className="style-preset-main">
                    <div>
                      <strong>{selectedCreativePreset.name}</strong>
                      <span>{selectedCreativePreset.fit}</span>
                    </div>
                    <div className="platform-open-actions">
                      <button type="button" onClick={() => copyAndOpenPreset(selectedCreativePreset, 'suno')}>投到 Suno</button>
                      <button type="button" onClick={() => copyAndOpenPreset(selectedCreativePreset, 'udio')}>投到 Udio</button>
                    </div>
                  </div>
                  <div className="style-preset-palette">
                    {selectedCreativePreset.palette.map(item => (
                      <span key={`${selectedCreativePreset.key}:palette:${item}`}>{item}</span>
                    ))}
                  </div>
                  <div className="style-preset-grid">
                    <div>
                      <span>回听检查</span>
                      <p>{selectedCreativePreset.listen_check.join(' / ')}</p>
                    </div>
                    <div>
                      <span>Suno Style</span>
                      <p>{selectedCreativePreset.suno_style}</p>
                    </div>
                  </div>
                  <div className="creative-recipe-actions">
                    <button type="button" onClick={() => copyPrompt(selectedCreativePreset.suno_prompt)}>复制 Suno</button>
                    <button type="button" onClick={() => copyPrompt(presetPackageText(selectedCreativePreset, 'suno'))}>复制 Suno 包</button>
                    <button type="button" onClick={() => copyPrompt(selectedCreativePreset.udio_prompt)}>复制 Udio</button>
                    <button type="button" onClick={() => copyPrompt(presetPackageText(selectedCreativePreset, 'udio'))}>复制 Udio 包</button>
                    <button type="button" onClick={() => copyPrompt(selectedCreativePreset.negative)}>复制规避项</button>
                    <button type="button" onClick={() => savePresetPromptVersion(selectedCreativePreset, 'suno')}>保存 Suno</button>
                    <button type="button" onClick={() => savePresetPromptVersion(selectedCreativePreset, 'udio')}>保存 Udio</button>
                  </div>
                </div>
              )}
            </div>
          )}
          {creativeRecipes.length > 0 && (
            <div className="creative-recipe-list">
              <div className="prompt-record-title">创作方案</div>
              {creativeRecipes.map(recipe => (
                <div className="creative-recipe-item" key={recipe.key}>
                  <div className="creative-recipe-head">
                    <div>
                      <strong>{recipe.title}</strong>
                      <span>{recipe.goal}</span>
                    </div>
                    <div className="platform-open-actions">
                      <button type="button" onClick={() => copyAndOpenRecipe(recipe, 'suno')}>投到 Suno</button>
                      <button type="button" onClick={() => copyAndOpenRecipe(recipe, 'udio')}>投到 Udio</button>
                    </div>
                  </div>
                  <p>{recipe.hook}</p>
                  <div className="creative-recipe-tags">
                    {recipe.style_tags.map(tag => (
                      <span key={`${recipe.key}:tag:${tag}`}>{tag}</span>
                    ))}
                  </div>
                  <div className="creative-recipe-columns">
                    <div>
                      <span>配器</span>
                      <p>{recipe.instrumentation.join(' / ')}</p>
                    </div>
                    <div>
                      <span>先听</span>
                      <p>{recipe.listen_first.join(' / ')}</p>
                    </div>
                  </div>
                  <ol className="creative-recipe-moves">
                    {recipe.arrangement_moves.map(move => (
                      <li key={`${recipe.key}:move:${move}`}>{move}</li>
                    ))}
                  </ol>
                  <div className="creative-recipe-actions">
                    <button type="button" onClick={() => saveRecipePromptVersion(recipe, 'suno')}>保存 Suno</button>
                    <button type="button" onClick={() => saveRecipePromptVersion(recipe, 'udio')}>保存 Udio</button>
                    <button type="button" onClick={() => copyPrompt(recipePackageText(recipe, 'suno'))}>复制 Suno 包</button>
                    <button type="button" onClick={() => copyPrompt(recipe.platform_prompts.suno_style || '')}>复制 Style</button>
                    <button type="button" onClick={() => copyPrompt(recipe.platform_prompts.udio_prompt || '')}>复制 Udio</button>
                    <button type="button" onClick={() => copyPrompt(recipePackageText(recipe, 'udio'))}>复制 Udio 包</button>
                    <button type="button" onClick={() => copyPrompt(recipe.platform_prompts.negative || '')}>复制规避项</button>
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="prompt-grid">
            <div>
              <div className="prompt-label">
                <span>中文提示词</span>
                <span className="prompt-actions">
                  <button type="button" onClick={() => copyPrompt(currentCreativePromptZh)}>复制</button>
                  <button type="button" onClick={() => saveCurrentCreativePrompt()}>保存</button>
                </span>
              </div>
              <p>{currentCreativePromptZh}</p>
            </div>
            <div>
              <div className="prompt-label">
                <span>English Prompt</span>
                <span className="prompt-actions">
                  <button type="button" onClick={() => copyPrompt(currentCreativePromptEn)}>复制</button>
                  <button type="button" onClick={() => saveCurrentCreativePrompt()}>保存</button>
                </span>
              </div>
              <p>{currentCreativePromptEn}</p>
            </div>
          </div>
          {creativeArrangementPlan.length > 0 && (
            <div className="arrangement-plan">
              <div className="prompt-record-title">编曲拆解</div>
              {creativeArrangementPlan.map(item => (
                <div className="arrangement-item" key={item.section}>
                  <span>{item.section} · {item.energy}</span>
                  <p>{item.listen}</p>
                  <strong>{item.arrange}</strong>
                </div>
              ))}
            </div>
          )}
          {creativeStemInsights.length > 0 && (
            <div className="stem-insight-list">
              <div className="prompt-record-title">分轨听法</div>
              {creativeStemInsights.map(item => (
                <div className="stem-insight-item" key={item.stem}>
                  <div>
                    <strong>{item.label}</strong>
                    <span>{item.role}</span>
                  </div>
                  <p>{item.focus}</p>
                  <p>{item.usage}</p>
                </div>
              ))}
            </div>
          )}
          {records.length > 0 && (
            <div className="prompt-record-list">
              <div className="prompt-record-title">已保存版本</div>
              {records.map(record => (
                <div className="prompt-record-item" key={record.id}>
                  <div>
                    <strong>{record.name}</strong>
                    <span>{formatDate(record.created_at)} · {record.source}</span>
                  </div>
                  <button type="button" onClick={() => copyPrompt(record.prompt_zh)}>复制</button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
