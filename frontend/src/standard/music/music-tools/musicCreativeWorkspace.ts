import {
  getMusicJobCreativeBrief,
  listMusicJobCreativePrompts,
  saveMusicJobCreativePrompt,
  type MusicCreativeBrief,
  type MusicCreativePromptRecord,
} from '@/api/musicTools'

interface CreativeWorkspaceSnapshot {
  jobId: string
  brief: MusicCreativeBrief | null
  records: MusicCreativePromptRecord[]
  loading: boolean
  saving: boolean
  styleKey: string
  presetKey: string
}

const emptySnapshot = (jobId: string): CreativeWorkspaceSnapshot => ({
  jobId, brief: null, records: [], loading: false, saving: false, styleKey: 'base', presetKey: '',
})

export function createMusicCreativeWorkspace(notify: { success: (message: string) => void; error: (message: string) => void }) {
  const listeners = new Set<() => void>()
  let state = emptySnapshot('')
  let scope = new AbortController()

  function update(next: Partial<CreativeWorkspaceSnapshot>) {
    state = { ...state, ...next }
    listeners.forEach(listener => listener())
  }

  function selectJob(jobId: string) {
    scope.abort()
    scope = new AbortController()
    update(emptySnapshot(jobId))
  }

  async function loadBrief() {
    const { jobId, loading } = state
    if (!jobId || loading) return
    const { signal } = scope
    update({ loading: true })
    try {
      const brief = await getMusicJobCreativeBrief(jobId, signal)
      if (signal.aborted) return
      update({
        brief,
        styleKey: brief.style_directions[0]?.key || 'base',
        presetKey: brief.style_presets?.[0]?.key || '',
      })
      try {
        const { records } = await listMusicJobCreativePrompts(jobId, signal)
        if (!signal.aborted) {
          const listed = new Set(records.map(record => record.id))
          update({ records: [...state.records.filter(record => !listed.has(record.id)), ...records] })
        }
      } catch (error) {
        if (!signal.aborted) console.error(error)
      }
    } catch (error) {
      if (signal.aborted) return
      console.error(error)
      notify.error('生成音乐描述失败')
    } finally {
      if (!signal.aborted) update({ loading: false })
    }
  }

  async function saveVersion(name: string, promptZh: string, promptEn: string | null, source: string) {
    const { jobId, brief, saving } = state
    if (!jobId || !brief || saving) return
    const { signal } = scope
    update({ saving: true })
    try {
      const record = await saveMusicJobCreativePrompt(jobId, {
        name,
        prompt_zh: promptZh,
        prompt_en: promptEn,
        source,
        audio_features: brief.audio_features,
      })
      if (signal.aborted) return
      update({ records: [record, ...state.records.filter(item => item.id !== record.id)] })
      notify.success('已保存提示词版本')
    } catch (error) {
      if (signal.aborted) return
      console.error(error)
      notify.error('保存提示词失败')
    } finally {
      if (!signal.aborted) update({ saving: false })
    }
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    selectJob,
    loadBrief,
    saveVersion,
    selectStyle: (styleKey: string) => update({ styleKey }),
    selectPreset: (presetKey: string) => update({ presetKey }),
  }
}
