import api from './index'

export interface SealedDocSummary {
  id: string
  slug: string
  title: string
  owner_user_id: number | null
  created_at: number
  updated_at: number
}

export interface SealedDocDetail extends SealedDocSummary {
  content: string
}

export type PickupCodeStatus = 'unused' | 'used' | 'expired' | 'revoked'

export interface PickupCode {
  id: string
  note: string
  created_by: string
  created_at: number
  expires_at: number
  used_at: number | null
  used_ip: string
  revoked_at: number | null
  status: PickupCodeStatus
}

export interface CreatedPickupCode extends PickupCode {
  code: string
  pickup_url: string
}

const docPath = (slug: string) => `/sealed-docs/${encodeURIComponent(slug)}`

export async function listSealedDocs() {
  return (await api.get<{ items: SealedDocSummary[] }>('/sealed-docs')).data.items
}

export async function getSealedDoc(slug: string) {
  return (await api.get<SealedDocDetail>(docPath(slug))).data
}

export async function saveSealedDoc(slug: string, payload: { title: string; content: string }) {
  return (await api.put<SealedDocSummary>(docPath(slug), payload, { timeout: 30_000 })).data
}

export async function deleteSealedDoc(slug: string) {
  await api.delete(docPath(slug))
}

export async function createPickupCode(slug: string, payload: { ttl_minutes: number; note: string }) {
  return (await api.post<CreatedPickupCode>(`${docPath(slug)}/codes`, payload)).data
}

export async function listPickupCodes(slug: string) {
  return (await api.get<{ items: PickupCode[] }>(`${docPath(slug)}/codes`)).data.items
}

export async function revokePickupCode(slug: string, codeId: string) {
  return (await api.post<PickupCode>(`${docPath(slug)}/codes/${encodeURIComponent(codeId)}/revoke`)).data
}
