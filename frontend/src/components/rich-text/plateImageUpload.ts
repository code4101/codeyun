import api from '@/api'

type Poster = (form: FormData) => Promise<{ errno?: number; message?: string; data?: { url?: string } | { url?: string }[] }>
const defaultPoster: Poster = async form => (await api.post('/upload/image', form, { timeout: 120000 })).data

/** Upload one `data:image/...` URL to the shared attachment store (POST /api/upload/image)
 * and return the stored URL (`/static/attachments/<file>`); Plate values keep only that URL. */
export async function uploadDataImage(dataUrl: string, poster: Poster = defaultPoster): Promise<string> {
  const match = /^data:(image\/[\w.+-]+);base64,(.*)$/s.exec(dataUrl)
  if (!match) throw new Error('不是可上传的图片')
  const bytes = Uint8Array.from(atob(match[2]), c => c.charCodeAt(0))
  const ext = match[1].split('/')[1].replace('jpeg', 'jpg').replace(/\+.*/, '')
  const form = new FormData()
  form.append('file', new File([bytes], `image.${ext}`, { type: match[1] }))
  const result = await poster(form)
  const data = Array.isArray(result?.data) ? result.data[0] : result?.data
  if (result?.errno !== 0 || !data?.url) throw new Error(result?.message || '图片上传失败')
  return data.url
}

/** Toast text for a frame-reported upload failure; the value never keeps the image. */
export function imageUploadFailureMessage(reason: unknown): string {
  const text = String(reason ?? '').trim()
  return `图片上传失败：${text || '未知原因'}`
}
