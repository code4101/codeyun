import api from '@/api'

const MAX_ATTACHMENT_UPLOAD_BYTES = 100 * 1024 * 1024
const ATTACHMENT_UPLOAD_TIMEOUT_MS = 120 * 1000

interface UploadedImageData {
  id?: number
  url?: string
  alt?: string
  href?: string
  filename?: string
  content_type?: string
  size?: number
}

interface UploadImageResponse {
  errno?: number
  message?: string
  data?: UploadedImageData | UploadedImageData[]
}

export interface UploadedAttachmentData {
  id?: number
  url?: string
  filename?: string
  original_filename?: string
  name?: string
  content_type?: string
  size?: number
}

interface UploadAttachmentResponse {
  errno?: number
  message?: string
  data?: UploadedAttachmentData
}

const HTML_ESCAPE_MAP: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

const escapeHtml = (value: string) => value.replace(/[&<>"']/g, char => HTML_ESCAPE_MAP[char] || char)

const formatBytes = (bytes: number) => {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let value = bytes
  let unitIndex = 0
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }
  return `${value >= 10 || unitIndex === 0 ? Math.round(value) : value.toFixed(1)} ${units[unitIndex]}`
}

export const uploadEditorImage = async (file: File, signal: AbortSignal) => {
  const formData = new FormData()
  formData.append('file', file)

  const response = await api.post<UploadImageResponse>('/upload/image', formData, { signal })
  const { errno = 1, data, message } = response.data || {}
  if (errno !== 0 || !data) throw new Error(message || '图片上传失败')
  const images = (Array.isArray(data) ? data : [data]).filter(image => image?.url)
  if (!images.length) throw new Error('图片上传成功，但未返回可用地址')
  return images
}

export const uploadAttachmentFile = async (file: File, signal: AbortSignal): Promise<UploadedAttachmentData> => {
  if (file.size > MAX_ATTACHMENT_UPLOAD_BYTES) {
    throw new Error(`${file.name} 超过 ${formatBytes(MAX_ATTACHMENT_UPLOAD_BYTES)}`)
  }

  const formData = new FormData()
  formData.append('file', file)

  const response = await api.post<UploadAttachmentResponse>('/upload/file', formData, {
    timeout: ATTACHMENT_UPLOAD_TIMEOUT_MS, signal
  })
  const { errno = 1, data, message } = response.data || {}

  if (errno !== 0 || !data?.url) {
    throw new Error(message || `${file.name} 上传失败`)
  }

  return {
    ...data,
    name: data.name || data.original_filename || file.name
  }
}

export const buildAttachmentLinkHtml = (attachment: UploadedAttachmentData) => {
  const url = String(attachment.url || '')
  const label = String(attachment.name || attachment.original_filename || attachment.filename || '附件')
  if (!url) return ''
  const resourceId = Number(attachment.id || 0)
  const resourceAttrs = resourceId > 0
    ? ` data-codeyun-resource-type="device_file" data-codeyun-resource-id="${resourceId}"`
    : ''
  return `<p><a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" download="${escapeHtml(label)}" data-codeyun-attachment="true"${resourceAttrs}>${escapeHtml(label)}</a></p>`
}

