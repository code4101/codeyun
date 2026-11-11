import { onScopeDispose, reactive, ref, watch, type Ref } from 'vue'
import api from '@/api'
export type Keyframe = { id: string; time: number; subtitle: string; sentence_start: number | null; note: string; image_url: string }
/** One owner/video catalog shared by the player and transcript. */
export function useVideoKeyframes(videoId: Ref<string>, media: Ref<HTMLVideoElement | undefined>) {
const items = ref<Keyframe[]>([]), busy = ref(false), error = ref('')
const canCapture = ref(false), saved = ref(false)
let feedbackTimer: ReturnType<typeof setTimeout> | undefined
onScopeDispose(() => clearTimeout(feedbackTimer))
watch(() => media.value, (video, _, cleanup) => {
 const update = () => { canCapture.value = Boolean(video && video.readyState >= 2) }
 update(); video?.addEventListener('loadeddata', update); video?.addEventListener('emptied', update)
 cleanup(() => { video?.removeEventListener('loadeddata', update); video?.removeEventListener('emptied', update) })
}, { immediate: true })
let generation = 0
watch(() => videoId.value, async id => {
 const request = ++generation; items.value = []; error.value = ''; saved.value = false; clearTimeout(feedbackTimer)
 try { const { data } = await api.get(`/video-study/${id}/keyframes`); if (request === generation) items.value = data.items }
 catch { if (request === generation) error.value = '关键画面加载失败，请重试' }
}, { immediate: true })
async function save() {
 const video = media.value
 if (busy.value || !video || video.readyState < 2) return
 busy.value = true; error.value = ''; saved.value = false; clearTimeout(feedbackTimer)
 const id = videoId.value, request = generation
 try {
  const time = video.currentTime
  const canvas = document.createElement('canvas')
  const ratio = Math.min(1, 1280 / video.videoWidth)
  canvas.width = Math.round(video.videoWidth * ratio); canvas.height = Math.round(video.videoHeight * ratio)
  canvas.getContext('2d')!.drawImage(video, 0, 0, canvas.width, canvas.height)
  const image = canvas.toDataURL('image/jpeg', .85)
  const { data } = await api.post(`/video-study/${id}/keyframes`, { action: 'create', time, image })
  if (request === generation) { items.value = data.items; saved.value = true; feedbackTimer = setTimeout(() => { saved.value = false }, 1600) }
 } catch (e: any) { if (request === generation) error.value = e.name === 'SecurityError' ? '当前视频来源不允许截图，请切换可用的视频来源' : e.response?.data?.detail || '保存失败，请重试' }
 finally { busy.value = false }
}
async function change(frame: Keyframe, action: 'update' | 'delete') {
 if (busy.value) return
 const request = generation; busy.value = true; error.value = ''
 try {
  const { data } = await api.post(`/video-study/${videoId.value}/keyframes`, { action, frame_id: frame.id, note: frame.note })
  if (request === generation) items.value = data.items
 } catch (e: any) { if (request === generation) error.value = e.response?.data?.detail || '操作失败，请重试' }
 finally { busy.value = false }
}

return reactive({ items, busy, error, canCapture, saved, save, change })
}
export type VideoKeyframes = ReturnType<typeof useVideoKeyframes>
