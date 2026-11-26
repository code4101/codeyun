import {
  getMusicSeparationTask,
  importMultitrackZip,
  importMultitrackZipUrl,
  listMultitrackLibrary,
  listMusicJobs,
  rerunMusicJob,
  startHummingTranscription,
  startMusicSeparation,
  updateMusicJob,
  type MusicAudioFile,
  type MultitrackLibrarySource,
  type MusicSeparationEngine,
  type MusicJob,
  type MusicStem,
  type MusicTaskPayload,
  type MusicToolInfo,
} from '@/api/musicTools'
import { createWorkspaceState } from '@/utils/workspaceState'
import { createMusicPlayback } from './musicPlayback'
import { createMusicCreativeWorkspace } from './musicCreativeWorkspace'
import { createMusicScoreWorkspace, isScoreKind } from './musicScoreWorkspace'
import type { ScoreKind } from './musicScoreModel'
import type { MusicAnalysisCommandsProps } from './MusicAnalysisCommands'
import type { MusicAnalysisPlayerProps } from './MusicAnalysisPlayer'

interface StemTrack {
  key: MusicStem
  label: string
  enabled: boolean
  volume: number
}

interface StoredTrackPreference {
  enabled?: boolean
  volume?: number
}

interface StoredJobWorkspace {
  currentTime?: number
  scoreKind?: ScoreKind
  separatedEnabledSnapshot?: Partial<Record<MusicStem, boolean>>
  tracks?: Partial<Record<MusicStem, StoredTrackPreference>>
}

interface StoredWorkspace {
  selectedJobId?: string
  selectedEngine?: MusicSeparationEngine
  jobs?: Record<string, StoredJobWorkspace>
}

export type MusicCommandMode = MusicAnalysisCommandsProps['mode']

const STEM_LABELS: Record<MusicStem, string> = {
  original: '原曲',
  vocals: '人声',
  other: '伴奏/其他',
  bass: '贝斯',
  drums: '鼓',
  guitar: '吉他',
  piano: '钢琴',
}

const WORKSPACE_STORAGE_KEY = 'codeyun.music-tools.workspace.v2'
const SEPARATED_STEMS: MusicStem[] = ['vocals', 'other', 'bass', 'drums', 'guitar', 'piano']
const DEFAULT_EXPECTED_STEMS: MusicStem[] = ['vocals', 'other', 'bass', 'drums']
const DEFAULT_TRACKS: StemTrack[] = [
  { key: 'original', label: STEM_LABELS.original, enabled: true, volume: 0.85 },
  { key: 'vocals', label: STEM_LABELS.vocals, enabled: false, volume: 0.9 },
  { key: 'other', label: STEM_LABELS.other, enabled: false, volume: 0.9 },
  { key: 'bass', label: STEM_LABELS.bass, enabled: false, volume: 0.9 },
  { key: 'drums', label: STEM_LABELS.drums, enabled: false, volume: 0.9 },
  { key: 'guitar', label: STEM_LABELS.guitar, enabled: false, volume: 0.9 },
  { key: 'piano', label: STEM_LABELS.piano, enabled: false, volume: 0.9 },
]
type NoticeTone = 'success' | 'warning' | 'error'

export function createMusicAnalysisWorkspace(initialMode: MusicCommandMode) {
  const state = createWorkspaceState()
  const { cell, computed, record, watch } = state
  const toolInfo = cell<MusicToolInfo | null>(null)
  const notice = cell<{ tone: NoticeTone; message: string } | null>(null)
  let noticeTimer: number | undefined
  const requests = new AbortController()

  function notify(tone: NoticeTone, message: string) {
    if (disposed) return
    window.clearTimeout(noticeTimer)
    notice.value = { tone, message }
    noticeTimer = window.setTimeout(() => { notice.value = null }, 3000)
  }

  const commandMode = cell<MusicCommandMode>(initialMode)
  const selectedFile = cell<File | null>(null)
  const hummingFile = cell<File | null>(null)
  const multitrackZipFile = cell<File | null>(null)
  const multitrackZipUrl = cell('')
  const multitrackImporting = cell(false)
  const multitrackSources = cell<MultitrackLibrarySource[]>([])
  const selectedMultitrackSourceId = cell('')
  const selectedMultitrackWorkKey = cell('')
  const hummingTempoBpm = cell(96)
  const hummingBeatsPerBar = cell(4)
  const isRecording = cell(false)
  const recordingStarting = cell(false)
  let disposed = false
  const recordedHummingUrl = cell('')
  const mediaRecorder = cell<MediaRecorder | null>(null)
  const recordingStream = cell<MediaStream | null>(null)
  const recordingChunks: Blob[] = []
  const selectedEngine = cell<MusicSeparationEngine>('demucs')
  const task = cell<MusicTaskPayload | null>(null)
  const jobs = cell<MusicJob[]>([])
  const selectedJobId = cell('')
  let pollTimer: number | null = null
  let pollRequest: AbortController | null = null
  const waveforms = cell<Record<string, number[] | 'loading'>>({})
  const isPlaying = cell(false)
  const currentTime = cell(0)
  const duration = cell(0)
  const playbackRevision = cell(0)
  const manualCopyText = cell('')
  const creativeWorkspace = createMusicCreativeWorkspace({
    success: message => notify('success', message),
    error: message => notify('error', message),
  })
  function setSelectedJob(jobId: string) {
    selectedJobId.value = jobId
    creativeWorkspace.selectJob(jobId)
  }
  const workspacePrefs = cell<StoredWorkspace>({})
  const persistTimer = cell<number | null>(null)
  const isRestoringWorkspace = cell(false)
  const tracks = cell<StemTrack[]>(DEFAULT_TRACKS.map(track => record(track)))

  const activeJob = computed(() => jobs.value.find((job) => job.job_id === selectedJobId.value) || null)
  const featuredMultitrackWorks = computed(() =>
    multitrackSources.value.flatMap((source) =>
      (source.featured_works || []).map((work, index) => ({
        ...work,
        key: `${source.id}:${index}:${work.title}`,
        sourceId: source.id,
        sourceName: source.name,
        sourceUrl: source.url,
        sourceKind: source.kind,
        sourceHint: source.import_hint,
      })),
    ),
  )
  const selectedMultitrackWork = computed(() =>
    featuredMultitrackWorks.value.find((work) => work.key === selectedMultitrackWorkKey.value) || featuredMultitrackWorks.value[0] || null,
  )
  const selectedMultitrackImportHint = computed(() => {
    const work = selectedMultitrackWork.value
    if (!work) return ''
    if (work.sourceId === 'urmp') {
      return '下载数据集里对应 piece 的 individual audio / assembled mix / MIDI，整理成 ZIP 后导入；它最适合古典乐器独听。'
    }
    if (work.sourceId === 'telefunken-live-from-the-lab') {
      return '打开 Live From The Lab 对应演出页，下载 multitrack 包；导入后优先从鼓、贝斯、和声乐器、人声/主奏逐步打开。'
    }
    if (work.sourceId === 'cambridge-mt') {
      return '打开 Cambridge-MT 曲库，下载 Full Multitrack ZIP；如果页面只提供工程包，也可把 wav/aiff 轨道重新压成 ZIP 后导入。'
    }
    return work.sourceHint || '下载或整理包含多条音频轨的 ZIP，然后在上方选择来源并导入试听。'
  })
  const selectedMultitrackSteps = computed(() => {
    const work = selectedMultitrackWork.value
    if (!work) return []
    return [
      `1. 打开 ${work.sourceName} 下载页。`,
      '2. 下载 Full Multitrack / stems / individual tracks。没有直链时手动下载，不绕过源站限制。',
      '3. 把所有 wav/mp3/aiff 音轨放进一个 ZIP，在上方导入试听。',
      '4. 先只开低音/节奏，再加和声层，最后加主奏或人声，记录每轨职责。',
    ]
  })
  const selectedMultitrackStudyText = computed(() => {
    const work = selectedMultitrackWork.value
    if (!work) return ''
    return [
      `真实分轨学习素材：${work.title}`,
      `来源：${work.sourceName}`,
      `下载页：${work.sourceUrl}`,
      `类型：${work.sourceKind}`,
      `重点：${work.focus}`,
      `乐器：${work.instruments.join(' / ')}`,
      `为什么选：${work.why}`,
      `导入方式：${selectedMultitrackImportHint.value}`,
      `拆听顺序：${work.study}`,
      `风格迁移：${work.style_bridge}`,
      ...selectedMultitrackSteps.value,
    ].join('\n')
  })
  const taskJobId = computed(() => task.value?.metadata.job_id || task.value?.result?.job_id || '')
  const taskFiles = computed(() => task.value?.result?.files || task.value?.metadata.files || [])
  const audioFiles = computed(() => {
    if (task.value && taskJobId.value === selectedJobId.value && taskFiles.value.length) {
      return taskFiles.value
    }
    return activeJob.value?.files || []
  })
  const expectedStems = computed(() => {
    if (task.value && taskJobId.value === selectedJobId.value && task.value.metadata.expected_stems?.length) {
      return task.value.metadata.expected_stems
    }
    if (Array.isArray(activeJob.value?.expected_stems)) {
      return activeJob.value.expected_stems
    }
    return DEFAULT_EXPECTED_STEMS
  })
  const canReparseActiveJob = computed(() => {
    if (!activeJob.value || activeJob.value.status === 'queued' || activeJob.value.status === 'running') {
      return false
    }
    if (activeJob.value.input_kind === 'score_demo' || activeJob.value.input_kind === 'humming') {
      return false
    }
    if (selectedEngine.value === 'audio_separator_6s' && !toolInfo.value?.audio_separator_installed) {
      return false
    }
    return true
  })
  const visibleTracks = computed(() => {
    const visible = new Set<MusicStem>(['original', ...expectedStems.value])
    for (const file of audioFiles.value) {
      visible.add(file.stem)
    }
    return tracks.value.filter((track) => visible.has(track.key))
  })
  const hasPianoTrack = computed(() => audioFiles.value.some((file) => file.stem === 'piano'))
  const canRecordHumming = computed(() => typeof navigator !== 'undefined' && Boolean(navigator.mediaDevices?.getUserMedia))
  const getTrack = (stem: MusicStem) => tracks.value.find((track) => track.key === stem)

  const trackLabelForFile = (file: MusicAudioFile) => file.label || STEM_LABELS[file.stem] || file.stem

  const ensureTracksForAudioFiles = () => {
    const existing = new Set(tracks.value.map(track => track.key))
    const added: StemTrack[] = []
    for (const file of audioFiles.value) {
      if (!file.stem || existing.has(file.stem)) continue
      added.push(record({
        key: file.stem,
        label: trackLabelForFile(file),
        enabled: file.stem !== 'original',
        volume: 0.82,
      }))
      existing.add(file.stem)
    }
    if (added.length) tracks.value = [...tracks.value, ...added]
  }

  const getSeparatedTracks = () =>
    tracks.value.filter((track) => track.key !== 'original')

  const defaultSeparatedEnabledSnapshot = () =>
    Object.fromEntries(SEPARATED_STEMS.map((stem) => [stem, true])) as Record<MusicStem, boolean>

  const currentSeparatedEnabledSnapshot = () =>
    Object.fromEntries(
      SEPARATED_STEMS.map((stem) => [stem, Boolean(getTrack(stem)?.enabled)]),
    ) as Record<MusicStem, boolean>

  const getCurrentJobPrefs = () => {
    if (!selectedJobId.value) return null
    return workspacePrefs.value.jobs?.[selectedJobId.value] || null
  }

  const getSeparatedEnabledSnapshot = () => {
    const snapshot = getCurrentJobPrefs()?.separatedEnabledSnapshot
    if (!snapshot) return defaultSeparatedEnabledSnapshot()
    return Object.fromEntries(
      SEPARATED_STEMS.map((stem) => [stem, snapshot[stem] ?? true]),
    ) as Record<MusicStem, boolean>
  }

  const updateSeparatedEnabledSnapshot = (snapshot = currentSeparatedEnabledSnapshot()) => {
    if (!selectedJobId.value) return
    const nextJobs = { ...(workspacePrefs.value.jobs || {}) }
    nextJobs[selectedJobId.value] = {
      ...(nextJobs[selectedJobId.value] || {}),
      separatedEnabledSnapshot: snapshot,
    }
    workspacePrefs.value = {
      ...workspacePrefs.value,
      jobs: nextJobs,
    }
  }

  const getTrackFilename = (stem: MusicStem) =>
    audioFiles.value.find((file) => file.stem === stem)?.filename || ''

  const getTrackFile = (stem: MusicStem) => audioFiles.value.find((file) => file.stem === stem)

  const getWaveformPeaks = (stem: MusicStem) => {
    const file = getTrackFile(stem)
    if (!file) return []
    const peaks = waveforms.value[file.url]
    return peaks === 'loading' ? Array.from({ length: 96 }, () => 0.08) : peaks ?? []
  }

  const loadStoredWorkspace = () => {
    try {
      const raw = window.localStorage.getItem(WORKSPACE_STORAGE_KEY)
      if (!raw) return {}
      const payload = JSON.parse(raw)
      if (!payload || typeof payload !== 'object') return {}
      return payload as StoredWorkspace
    } catch (error) {
      console.warn('Failed to load music workspace preferences', error)
      return {}
    }
  }

  const serializeCurrentJobWorkspace = (): StoredJobWorkspace => ({
    currentTime: Number.isFinite(currentTime.value) ? currentTime.value : 0,
    scoreKind: scoreWorkspace.getSnapshot().kind,
    separatedEnabledSnapshot:
      getCurrentJobPrefs()?.separatedEnabledSnapshot || currentSeparatedEnabledSnapshot(),
    tracks: Object.fromEntries(
      tracks.value.map((track) => [
        track.key,
        {
          enabled: track.enabled,
          volume: track.volume,
        },
      ]),
    ) as Record<MusicStem, StoredTrackPreference>,
  })

  const persistWorkspaceNow = () => {
    if (isRestoringWorkspace.value || !selectedJobId.value) return
    const nextPrefs: StoredWorkspace = {
      selectedJobId: selectedJobId.value,
      selectedEngine: selectedEngine.value,
      jobs: {
        ...(workspacePrefs.value.jobs || {}),
        [selectedJobId.value]: serializeCurrentJobWorkspace(),
      },
    }
    workspacePrefs.value = nextPrefs
    window.localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(nextPrefs))
  }

  const schedulePersistWorkspace = () => {
    if (disposed || isRestoringWorkspace.value || !selectedJobId.value) return
    if (persistTimer.value != null) {
      window.clearTimeout(persistTimer.value)
    }
    persistTimer.value = window.setTimeout(() => {
      persistTimer.value = null
      persistWorkspaceNow()
    }, 250)
  }

  const applyStoredJobWorkspace = (jobId: string) => {
    const jobPrefs = workspacePrefs.value.jobs?.[jobId]
    for (const track of tracks.value) {
      const defaultTrack = DEFAULT_TRACKS.find((item) => item.key === track.key)
      if (!track) continue
      const storedTrack = jobPrefs?.tracks?.[track.key]
      track.enabled = typeof storedTrack?.enabled === 'boolean' ? storedTrack.enabled : defaultTrack?.enabled ?? track.enabled
      track.volume = typeof storedTrack?.volume === 'number' ? storedTrack.volume : defaultTrack?.volume ?? track.volume
    }
    if (getTrack('original')?.enabled) {
      for (const separatedTrack of getSeparatedTracks()) {
        separatedTrack.enabled = false
      }
    } else {
      updateSeparatedEnabledSnapshot(currentSeparatedEnabledSnapshot())
    }
    currentTime.value = Math.max(0, jobPrefs?.currentTime || 0)
    return isScoreKind(jobPrefs?.scoreKind) ? jobPrefs.scoreKind : 'melody_skeleton'
  }

  const resetPlayback = (options: { resetTime?: boolean } = {}) => {
    playback.reset(options.resetTime !== false)
    playbackRevision.value += 1
  }

  let jobSelectionGeneration = 0

  const selectJob = async (job: MusicJob) => {
    const selection = ++jobSelectionGeneration
    persistWorkspaceNow()
    isRestoringWorkspace.value = true
    setSelectedJob(job.job_id)
    resetPlayback({ resetTime: false })
    ensureTracksForAudioFiles()
    const scoreKind = applyStoredJobWorkspace(job.job_id)
    await scoreWorkspace.selectJob(job.job_id, scoreKind)
    if (disposed || selection !== jobSelectionGeneration) return false
    playback.syncTrackSettings()
    isRestoringWorkspace.value = false
    persistWorkspaceNow()
    return true
  }

  const copyPrompt = async (text: string) => {
    const value = String(text || '').trim()
    if (!value) return
    try {
      try {
        if (!navigator.clipboard?.writeText) {
          throw new Error('Clipboard API unavailable')
        }
        await navigator.clipboard.writeText(value)
      } catch {
        const textarea = document.createElement('textarea')
        textarea.value = value
        textarea.style.position = 'fixed'
        textarea.style.left = '-9999px'
        textarea.style.top = '0'
        document.body.appendChild(textarea)
        textarea.focus()
        textarea.select()
        const ok = document.execCommand('copy')
        textarea.remove()
        if (!ok) throw new Error('Fallback copy failed')
      }
      manualCopyText.value = ''
      notify('success', '已复制提示词')
    } catch (error) {
      console.error(error)
      manualCopyText.value = value
      notify('warning', '浏览器限制自动复制，已展开文本')
    }
  }

  async function renameHistoryJob(jobId: string, filename: string) {
    const job = jobs.value.find(item => item.job_id === jobId)
    const nextName = filename.trim()
    if (!job || !nextName || nextName === job.filename || disposed) return
    const updated = await updateMusicJob(jobId, { filename: nextName })
    if (disposed) return
    jobs.value = jobs.value.map(item => item.job_id === updated.job_id ? updated : item)
    notify('success', '已重命名')
  }

  const setOnlyPianoTrackEnabled = () => {
    const pianoTrack = getTrack('piano')
    if (!pianoTrack || !getTrackFile('piano')) return
    playback.pause()
    for (const track of tracks.value) {
      track.enabled = track.key === 'piano'
    }
    updateSeparatedEnabledSnapshot(currentSeparatedEnabledSnapshot())
    playback.applyAllVolumes()
    schedulePersistWorkspace()
  }

  const loadJobs = async (preferredJobId = '') => {
    if (disposed) return
    const payload = await listMusicJobs(requests.signal)
    if (disposed) return
    jobs.value = payload.jobs
    const storedJobId = workspacePrefs.value.selectedJobId || ''
    const nextJob =
      jobs.value.find((job) => job.job_id === preferredJobId) ||
      jobs.value.find((job) => job.job_id === storedJobId) ||
      jobs.value[0]
    if (nextJob && await selectJob(nextJob)) {
      await resumeJobPolling(nextJob)
    }
  }

  const resumeJobPolling = async (job: MusicJob) => {
    if (disposed) return
    if (!job.task_id || (job.status !== 'queued' && job.status !== 'running')) return
    if (task.value?.task_id === job.task_id && task.value.running) return
    try {
      const payload = await getMusicSeparationTask(job.task_id, requests.signal)
      if (disposed) return
      task.value = payload
      if (task.value.running) {
        startPolling()
        return
      }
      await loadJobs(job.job_id)
    } catch (error) {
      console.error(error)
    }
  }

  const handleFileChange = (event: Event) => {
    const input = event.target as HTMLInputElement
    selectedFile.value = input.files?.[0] || null
  }

  const loadMultitrackSources = async () => {
    if (multitrackSources.value.length) return
    try {
      const payload = await listMultitrackLibrary(requests.signal)
      if (disposed) return
      multitrackSources.value = payload.sources
      if (!selectedMultitrackWorkKey.value) {
        const firstSource = payload.sources[0]
        const firstWork = firstSource?.featured_works?.[0]
        if (firstSource && firstWork) {
          selectedMultitrackWorkKey.value = `${firstSource.id}:0:${firstWork.title}`
          selectedMultitrackSourceId.value = firstSource.id
        }
      }
    } catch (error) {
      if (disposed) return
      console.error(error)
      notify('error', '加载真实分轨素材来源失败')
    }
  }

  const activateMultitrackMode = async () => {
    commandMode.value = 'multitrack'
    await loadMultitrackSources()
  }

  const selectMultitrackWork = (key: string) => {
    const work = featuredMultitrackWorks.value.find((item) => item.key === key)
    if (!work) return
    selectedMultitrackWorkKey.value = key
    selectedMultitrackSourceId.value = work.sourceId
  }

  const openSelectedMultitrackSource = () => {
    const work = selectedMultitrackWork.value
    if (!work?.sourceUrl) return
    selectedMultitrackSourceId.value = work.sourceId
    window.open(work.sourceUrl, '_blank', 'noreferrer')
  }

  const handleMultitrackZipChange = (event: Event) => {
    const input = event.target as HTMLInputElement
    multitrackZipFile.value = input.files?.[0] || null
  }

  const importSelectedMultitrackZip = async () => {
    const url = multitrackZipUrl.value.trim()
    if ((!multitrackZipFile.value && !url) || multitrackImporting.value) return
    stopPolling()
    persistWorkspaceNow()
    resetPlayback()
    scoreWorkspace.stop()
    multitrackImporting.value = true
    try {
      const job = url
        ? await importMultitrackZipUrl(url, selectedMultitrackSourceId.value)
        : await importMultitrackZip(multitrackZipFile.value as File, selectedMultitrackSourceId.value)
      if (disposed) return
      multitrackZipFile.value = null
      multitrackZipUrl.value = ''
      await loadJobs(job.job_id)
      notify('success', url ? '真实分轨 URL 已导入' : '真实分轨 ZIP 已导入')
    } catch (error: any) {
      console.error(error)
      notify('error', error?.response?.data?.detail || '导入真实分轨 ZIP 失败')
    } finally {
      multitrackImporting.value = false
    }
  }

  const clearRecordedHummingUrl = () => {
    if (recordedHummingUrl.value) {
      URL.revokeObjectURL(recordedHummingUrl.value)
      recordedHummingUrl.value = ''
    }
  }

  const handleHummingFileChange = (event: Event) => {
    const input = event.target as HTMLInputElement
    clearRecordedHummingUrl()
    hummingFile.value = input.files?.[0] || null
  }

  const stopRecordingStream = () => {
    recordingStream.value?.getTracks().forEach((track) => track.stop())
    recordingStream.value = null
  }

  const startRecording = async () => {
    if (!canRecordHumming.value || isRecording.value || recordingStarting.value) return
    recordingStarting.value = true
    try {
      clearRecordedHummingUrl()
      recordingChunks.splice(0, recordingChunks.length)
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (disposed) {
        stream.getTracks().forEach(track => track.stop())
        return
      }
      recordingStream.value = stream
      const recorder = new MediaRecorder(stream)
      mediaRecorder.value = recorder
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          recordingChunks.push(event.data)
        }
      }
      recorder.onstop = () => {
        const mimeType = recorder.mimeType || 'audio/webm'
        const blob = new Blob(recordingChunks, { type: mimeType })
        const extension = mimeType.includes('mp4') ? 'm4a' : 'webm'
        const file = new File([blob], `humming-${Date.now()}.${extension}`, { type: mimeType })
        hummingFile.value = file
        recordedHummingUrl.value = URL.createObjectURL(blob)
        stopRecordingStream()
        mediaRecorder.value = null
        isRecording.value = false
      }
      recorder.start()
      isRecording.value = true
    } catch (error) {
      console.error(error)
      if (!disposed) notify('error', '无法访问麦克风')
      stopRecordingStream()
    } finally {
      recordingStarting.value = false
    }
  }

  const stopRecording = () => {
    if (!mediaRecorder.value || mediaRecorder.value.state === 'inactive') return
    mediaRecorder.value.stop()
  }

  const toggleRecording = async () => {
    if (isRecording.value) {
      stopRecording()
      return
    }
    await startRecording()
  }

  const startSeparation = async () => {
    if (!selectedFile.value) return
    stopPolling()
    persistWorkspaceNow()
    resetPlayback()
    try {
      const started = await startMusicSeparation(selectedFile.value, selectedEngine.value)
      if (disposed) return
      task.value = started
      if (taskJobId.value) {
        setSelectedJob(taskJobId.value)
      }
      await loadJobs(taskJobId.value)
      startPolling()
    } catch (error) {
      console.error(error)
      notify('error', '启动分轨失败')
    }
  }

  const transcribeHumming = async () => {
    if (!hummingFile.value) return
    stopPolling()
    persistWorkspaceNow()
    resetPlayback()
    scoreWorkspace.reset('melody_skeleton')
    try {
      const started = await startHummingTranscription(hummingFile.value, hummingTempoBpm.value, hummingBeatsPerBar.value)
      if (disposed) return
      task.value = started
      if (taskJobId.value) {
        setSelectedJob(taskJobId.value)
      }
      await loadJobs(taskJobId.value)
      startPolling()
    } catch (error) {
      console.error(error)
      notify('error', '启动哼唱转谱失败')
    }
  }

  const clearCurrentJobWorkspacePrefs = (jobId: string) => {
    const nextJobs = { ...(workspacePrefs.value.jobs || {}) }
    delete nextJobs[jobId]
    workspacePrefs.value = {
      ...workspacePrefs.value,
      selectedJobId: jobId,
      jobs: nextJobs,
    }
    window.localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(workspacePrefs.value))
  }

  const reparseActiveJob = async () => {
    if (!activeJob.value || task.value?.running) return
    stopPolling()
    clearCurrentJobWorkspacePrefs(activeJob.value.job_id)
    resetPlayback()
    scoreWorkspace.reset()
    try {
      const started = await rerunMusicJob(activeJob.value.job_id, selectedEngine.value)
      if (disposed) return
      task.value = started
      if (taskJobId.value) {
        setSelectedJob(taskJobId.value)
      }
      await loadJobs(taskJobId.value)
      startPolling()
    } catch (error) {
      console.error(error)
      notify('error', '启动重新解析失败')
    }
  }

  function startPolling() {
    stopPolling()
    if (!task.value || disposed) return
    const { task_id } = task.value
    pollTimer = window.setInterval(async () => {
      if (pollRequest || disposed) return
      const request = new AbortController()
      pollRequest = request
      try {
        const payload = await getMusicSeparationTask(task_id, request.signal)
        if (request.signal.aborted || disposed) return
        task.value = payload
        if (!payload.running) {
          pollRequest = null
          stopPolling()
          await loadJobs(taskJobId.value)
          if (payload.status === 'completed') {
            notify('success', payload.metadata.input_kind === 'humming' ? '哼唱转谱完成' : '音轨分离完成')
          }
        }
      } catch (error) {
        if (request.signal.aborted || disposed) return
        console.error(error)
        stopPolling()
        notify('error', '查询分轨状态失败')
      } finally {
        if (pollRequest === request) pollRequest = null
      }
    }, 1500)
  }

  function stopPolling() {
    if (pollTimer !== null) window.clearInterval(pollTimer)
    pollTimer = null
    pollRequest?.abort()
    pollRequest = null
  }

  const playback = createMusicPlayback({
    get tracks() { return tracks.value },
    clockPriority: ['original', ...SEPARATED_STEMS],
    time: currentTime,
    duration,
    playing: isPlaying,
    beforePlay: () => scoreWorkspace.stop(),
    persist: () => schedulePersistWorkspace(),
    onError: error => {
      console.error(error)
      notify('error', '播放失败，浏览器可能拦截了音频播放')
    },
  })

  const scoreWorkspace = createMusicScoreWorkspace({
    beforePlay: () => playback.pause(),
    selectPianoTrack: setOnlyPianoTrackEnabled,
    persist: schedulePersistWorkspace,
    error: message => notify('error', message),
  })

  const setTrackVolume = (stem: MusicStem, volume: number) => {
    const track = getTrack(stem)
    if (!track) return
    track.volume = volume
    playback.applyVolume(stem)
    schedulePersistWorkspace()
  }

  const setTrackEnabled = (stem: MusicStem, enabled: boolean) => {
    const track = getTrack(stem)
    if (!track) return
    track.enabled = enabled

    if (stem === 'original') {
      if (track.enabled) {
        updateSeparatedEnabledSnapshot()
        for (const separatedTrack of getSeparatedTracks()) {
          separatedTrack.enabled = false
        }
      } else {
        const snapshot = getSeparatedEnabledSnapshot()
        for (const separatedTrack of getSeparatedTracks()) {
          separatedTrack.enabled = Boolean(snapshot[separatedTrack.key])
        }
      }
    } else if (track.enabled) {
      const originalTrack = getTrack('original')
      if (originalTrack) {
        originalTrack.enabled = false
      }
      updateSeparatedEnabledSnapshot()
    } else if (!getTrack('original')?.enabled) {
      updateSeparatedEnabledSnapshot()
    }

    void playback.syncEnabledTracks()
    schedulePersistWorkspace()
  }

  const buildPeaks = (buffer: AudioBuffer, bucketCount: number) => {
    const channelCount = Math.max(1, buffer.numberOfChannels)
    const sampleCount = buffer.length
    const bucketSize = Math.max(1, Math.floor(sampleCount / bucketCount))
    const peaks: number[] = []

    for (let bucketIndex = 0; bucketIndex < bucketCount; bucketIndex += 1) {
      const start = bucketIndex * bucketSize
      const end = Math.min(sampleCount, start + bucketSize)
      let sum = 0
      let count = 0

      for (let channel = 0; channel < channelCount; channel += 1) {
        const data = buffer.getChannelData(channel)
        for (let index = start; index < end; index += 8) {
          const value = data[index] || 0
          sum += value * value
          count += 1
        }
      }

      peaks.push(count > 0 ? Math.sqrt(sum / count) : 0)
    }

    const maxPeak = Math.max(...peaks, 0.001)
    return peaks.map((peak) => Math.min(1, peak / maxPeak))
  }

  const loadWaveform = async (url: string) => {
    if (disposed || waveforms.value[url]) return
    waveforms.value = { ...waveforms.value, [url]: 'loading' }
    try {
      const response = await fetch(url, { signal: requests.signal })
      if (!response.ok) {
        throw new Error(`Waveform request failed: ${response.status}`)
      }
      const arrayBuffer = await response.arrayBuffer()
      const AudioContextCtor = window.AudioContext || (window as any).webkitAudioContext
      const context = new AudioContextCtor()
      try {
        const decoded = await context.decodeAudioData(arrayBuffer.slice(0))
        if (!disposed) waveforms.value = { ...waveforms.value, [url]: buildPeaks(decoded, 180) }
      } finally {
        await context.close()
      }
    } catch (error) {
      if (disposed) return
      console.error('Failed to build waveform', error)
      waveforms.value = { ...waveforms.value, [url]: [] }
    }
  }

  watch(
    audioFiles,
    (files) => {
      ensureTracksForAudioFiles()
      for (const file of files) {
        void loadWaveform(file.url)
      }
    },
    { immediate: true },
  )

  watch(selectedEngine, () => {
    schedulePersistWorkspace()
  })


  const commandProps = computed<MusicAnalysisCommandsProps>(() => ({
    mode: commandMode.value,
    changeMode: mode => {
      if (mode === 'multitrack') void activateMultitrackMode()
      else commandMode.value = mode
    },
    task: task.value,
    separation: {
      filename: selectedFile.value?.name,
      engine: selectedEngine.value,
      sixStemAvailable: Boolean(toolInfo.value?.audio_separator_installed),
      canReparse: canReparseActiveJob.value,
      reparsing: Boolean(task.value?.running && taskJobId.value === selectedJobId.value),
      selectFile: handleFileChange,
      changeEngine: engine => { selectedEngine.value = engine },
      start: startSeparation,
      reparse: reparseActiveJob,
    },
    humming: {
      filename: hummingFile.value?.name,
      preview: recordedHummingUrl.value,
      tempo: hummingTempoBpm.value,
      beats: hummingBeatsPerBar.value,
      canRecord: canRecordHumming.value,
      recording: isRecording.value,
      recordingStarting: recordingStarting.value,
      selectFile: handleHummingFileChange,
      changeTempo: tempo => { hummingTempoBpm.value = tempo },
      changeBeats: beats => { hummingBeatsPerBar.value = beats },
      toggleRecording,
      transcribe: transcribeHumming,
    },
    multitrack: {
      filename: multitrackZipFile.value?.name,
      url: multitrackZipUrl.value,
      sourceId: selectedMultitrackSourceId.value,
      importing: multitrackImporting.value,
      sources: multitrackSources.value,
      works: featuredMultitrackWorks.value,
      workKey: selectedMultitrackWorkKey.value,
      selected: selectedMultitrackWork.value,
      importHint: selectedMultitrackImportHint.value,
      steps: selectedMultitrackSteps.value,
      selectFile: handleMultitrackZipChange,
      changeUrl: url => { multitrackZipUrl.value = url },
      changeSource: id => { selectedMultitrackSourceId.value = id },
      importZip: importSelectedMultitrackZip,
      selectWork: selectMultitrackWork,
      copyStudy: () => { void copyPrompt(selectedMultitrackStudyText.value) },
      openSource: openSelectedMultitrackSource,
    },
  }))

  const playerTracks = computed(() => visibleTracks.value.map(track => ({
    ...track,
    filename: getTrackFilename(track.key),
    peaks: getWaveformPeaks(track.key),
  })))

  const playerProps = computed<MusicAnalysisPlayerProps>(() => ({
    jobId: `${selectedJobId.value}:${playbackRevision.value}`,
    filename: activeJob.value?.filename || '当前音频',
    model: activeJob.value?.model || 'htdemucs',
    tracks: playerTracks.value,
    files: audioFiles.value,
    time: currentTime.value,
    duration: duration.value,
    playing: isPlaying.value,
    playback,
    setTrackEnabled,
    setTrackVolume,
  }))

  const view = computed(() => ({
    command: commandProps.value,
    player: playerProps.value,
    history: jobs.value,
    selectedJobId: selectedJobId.value,
    manualCopyText: manualCopyText.value,
    hasPianoTrack: hasPianoTrack.value,
    notice: notice.value,
  }))

  function start() {
    workspacePrefs.value = loadStoredWorkspace()
    if (commandMode.value === 'multitrack') void loadMultitrackSources()
    if (workspacePrefs.value.selectedEngine === 'demucs' || workspacePrefs.value.selectedEngine === 'audio_separator_6s') {
      selectedEngine.value = workspacePrefs.value.selectedEngine
    }
    void loadJobs().catch(error => { if (!disposed) console.error(error) })
  }

  function dispose() {
    disposed = true
    requests.abort()
    creativeWorkspace.selectJob('')
    persistWorkspaceNow()
    window.clearTimeout(noticeTimer)
    if (persistTimer.value !== null) window.clearTimeout(persistTimer.value)
    stopPolling()
    playback.pause()
    scoreWorkspace.dispose()
    if (mediaRecorder.value) {
      mediaRecorder.value.ondataavailable = null
      mediaRecorder.value.onstop = null
      stopRecording()
    }
    stopRecordingStream()
    clearRecordedHummingUrl()
    state.dispose()
  }

  return {
    getSnapshot: () => view.value,
    subscribe: (listener: () => void) => watch(view, () => listener()),
    setToolInfo(info: MusicToolInfo | null) { toolInfo.value = info },
    start,
    dispose,
    selectJob,
    renameHistoryJob,
    creativeWorkspace,
    scoreWorkspace,
    copyPrompt,
    clearManualCopy() { manualCopyText.value = '' },
  }
}

export const formatMusicJobDate = (timestamp: number | null | undefined) => {
  if (!timestamp) return ''
  return new Date(timestamp * 1000).toLocaleString()
}

export const musicJobStatusText = (status: MusicJob['status']) => {
  if (status === 'completed') return '完成'
  if (status === 'failed') return '失败'
  if (status === 'running') return '运行中'
  return '排队中'
}

